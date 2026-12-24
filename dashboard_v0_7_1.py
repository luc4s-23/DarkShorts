"""DarkShorts local dashboard V0.7.1 — Python standard library only."""
from encoder_engine import EncoderSession, validate_mode, diagnose
import sqlite3, shutil, re, os, uuid, math, time
from datetime import datetime
from contextlib import contextmanager, closing
from urllib.parse import unquote, urlsplit
import json, subprocess, sys, threading, secrets, html, webbrowser
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs
import hashlib, unicodedata
ROOT=Path(__file__).resolve().parent
WORK=ROOT/'workspace'
TOKEN=secrets.token_urlsafe(24)
LOCK=threading.Lock()
job={'status':'idle','log':''}
def inventory():
    return sorted((WORK/'input'/'gameplays').glob('*.mp4'))
def reports():
    rows=[]
    for p in sorted((WORK/'pipeline_runs').glob('*/pipeline_manifest.json'),reverse=True):
        try:
            d=json.loads(p.read_text(encoding='utf-8-sig')); rows.append({'run':p.parent.name,'video':Path(d['video']).name,'status':d['status'],'outputs':len(d.get('final_manifests',[]))})
        except (OSError,ValueError,KeyError): continue
    return rows


# All scheduling/control transitions use LOCK. SQLite is the durable history.
ACTIVE = None
HARDWARE_TEST = False
STOP = threading.Event()
BUSY = ('running', 'cancelling')
RETRYABLE = ('failed', 'interrupted', 'cancelled', 'no_clips')

def now():
    return datetime.now().isoformat(timespec='seconds')

@contextmanager
def database():
    # A sqlite3.Connection context commits/rolls back but does not close.
    # Keep both scopes so file handles are released even on exceptions.
    with closing(sqlite3.connect(WORK/'reviews.sqlite3', timeout=15)) as db:
        with db:
            yield db

@contextmanager
def queue_db():
    with database() as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE IF NOT EXISTS production_queue (id INTEGER PRIMARY KEY AUTOINCREMENT, video TEXT NOT NULL, preset TEXT NOT NULL, args TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, log TEXT NOT NULL DEFAULT '')")
        db.execute("CREATE TABLE IF NOT EXISTS queue_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        # Existing v0.4.1 rows and reviews are retained.
        columns = {r['name'] for r in db.execute("PRAGMA table_info(production_queue)")}
        for name, definition in [('priority','INTEGER NOT NULL DEFAULT 0'), ('started','TEXT'), ('finished','TEXT'), ('retry_of','INTEGER'), ('run_id','TEXT')]:
            if name not in columns:
                db.execute(f'ALTER TABLE production_queue ADD COLUMN {name} {definition}')
        db.execute("INSERT OR IGNORE INTO queue_settings VALUES ('paused','0')")
        db.commit()
        yield db

def paused(db):
    return db.execute("SELECT value FROM queue_settings WHERE key='paused'").fetchone()[0]=='1'

def queue_snapshot():
    with LOCK, queue_db() as db:
        rows = [dict(r) for r in db.execute("""SELECT id,video,preset,status,created,priority,started,finished,retry_of,run_id,args FROM production_queue
            ORDER BY CASE WHEN status IN ('running','cancelling') THEN 0 WHEN status='queued' THEN 1 ELSE 2 END,
            CASE WHEN status='queued' THEN priority END DESC,
            CASE WHEN status='queued' THEN id END ASC,id DESC LIMIT 200""")]
        for row in rows:
            try:
                args=json.loads(row.pop('args'))
                row['encoder']=validate_mode(args[args.index('--encoder')+1]) if '--encoder' in args else 'auto'
            except (ValueError,TypeError,IndexError,KeyError):
                row['encoder']='auto'
        return dict(job), rows, paused(db)

def enqueue(video,preset,args):
    with LOCK, queue_db() as db:
        storage_tables(db)
        db.execute("UPDATE gameplay_inventory SET archived_at=NULL,reason='' WHERE video=?",(video,))
        return db.execute("INSERT INTO production_queue(video,preset,args,status,created) VALUES (?,?,?,'queued',?)",
                          (video,preset,json.dumps(args),now())).lastrowid

def report_path(run_id):
    # Only paths generated for a particular queue task can be modified.
    if not run_id or not re.fullmatch(r'\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_\d{6}__fila_\d+_[a-f0-9]{8}',run_id):
        return None
    return WORK/'pipeline_runs'/run_id/'pipeline_manifest.json'

def finish_report(run_id,status):
    path = report_path(run_id)
    if not path or not path.is_file(): return
    data = read_json(path)
    if data.get('status') in ('running','interrupted'):
        data['status'] = status
        for stage in data.get('stages',[]):
            if stage.get('status')=='running': stage['status']=status
        write_json(path,data)

class ProcessTree:
    """Own a single production's descendants. Windows uses a Job Object; POSIX a session."""
    def __init__(self, args):
        self.proc = None
        self.handle = None
        self.terminated = False
        opts = {}
        if os.name=='nt':
            import ctypes as C
            from ctypes import wintypes as W
            class Basic(C.Structure):
                _fields_=[('PerProcessUserTimeLimit',C.c_longlong),('PerJobUserTimeLimit',C.c_longlong),
                          ('LimitFlags',W.DWORD),('MinimumWorkingSetSize',C.c_size_t),('MaximumWorkingSetSize',C.c_size_t),
                          ('ActiveProcessLimit',W.DWORD),('Affinity',C.c_size_t),('PriorityClass',W.DWORD),('SchedulingClass',W.DWORD)]
            class IO(C.Structure):
                _fields_=[(n,C.c_ulonglong) for n in ('ReadOperationCount','WriteOperationCount','OtherOperationCount','ReadTransferCount','WriteTransferCount','OtherTransferCount')]
            class Extended(C.Structure):
                _fields_=[('BasicLimitInformation',Basic),('IoInfo',IO),('ProcessMemoryLimit',C.c_size_t),('JobMemoryLimit',C.c_size_t),
                          ('PeakProcessMemoryUsed',C.c_size_t),('PeakJobMemoryUsed',C.c_size_t)]
            k=C.WinDLL('kernel32',use_last_error=True)
            k.CreateJobObjectW.argtypes=[C.c_void_p,W.LPCWSTR]; k.CreateJobObjectW.restype=W.HANDLE
            k.SetInformationJobObject.argtypes=[W.HANDLE,C.c_int,C.c_void_p,W.DWORD]; k.SetInformationJobObject.restype=W.BOOL
            k.AssignProcessToJobObject.argtypes=[W.HANDLE,W.HANDLE]; k.AssignProcessToJobObject.restype=W.BOOL
            k.TerminateJobObject.argtypes=[W.HANDLE,W.UINT]; k.TerminateJobObject.restype=W.BOOL
            k.CloseHandle.argtypes=[W.HANDLE]; k.CloseHandle.restype=W.BOOL
            self.kernel=k
            self.handle=k.CreateJobObjectW(None,None)
            if not self.handle: raise C.WinError(C.get_last_error())
            limits=Extended(); limits.BasicLimitInformation.LimitFlags=0x2000 # KILL_ON_JOB_CLOSE
            if not k.SetInformationJobObject(self.handle,9,C.byref(limits),C.sizeof(limits)):
                err=C.WinError(C.get_last_error()); self.close(); raise err
            opts['creationflags']=subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            opts['start_new_session']=True
        try:
            # A gated helper cannot launch the pipeline before assignment to the Job.
            self.proc=subprocess.Popen([sys.executable,'-u',str(Path(__file__).resolve()),'--queue-child',*args],
                cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                text=True,encoding='utf-8',errors='replace',env={**os.environ,'PYTHONIOENCODING':'utf-8'},**opts)
            if os.name=='nt' and not self.kernel.AssignProcessToJobObject(self.handle,int(self.proc._handle)):
                raise C.WinError(C.get_last_error())
            self.proc.stdin.write('start\n'); self.proc.stdin.close()
        except BaseException:
            # If the helper was not assigned, closing its gate also prevents launch.
            if self.proc:
                self.proc.kill()
                self.proc.wait()
                self.proc.stdout.close()
                if not self.proc.stdin.closed: self.proc.stdin.close()
            self.close()
            raise

    def terminate(self):
        if self.terminated: return
        if os.name=='nt':
            if not self.kernel.TerminateJobObject(self.handle,1):
                import ctypes
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            import signal
            try: os.killpg(self.proc.pid,signal.SIGKILL)
            except ProcessLookupError: pass
        self.terminated=True

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle); self.handle=None

def queue_child():
    if sys.stdin.readline().strip()!='start': return 1
    return subprocess.call([sys.executable,'-u',str(ROOT/'pipeline_v1_4.py'),*sys.argv[2:]],cwd=ROOT,stdin=subprocess.DEVNULL)

def queue_control(action, task_id=None):
    with LOCK, queue_db() as db:
        if action in ('pause','resume'):
            db.execute("UPDATE queue_settings SET value=? WHERE key='paused'",('1' if action=='pause' else '0',))
            return 'Fila pausada. Se houver uma produção ativa, ela continua.' if action=='pause' else 'Fila retomada.'
        row=db.execute('SELECT * FROM production_queue WHERE id=?',(task_id,)).fetchone()
        if not row: raise ValueError('Tarefa não encontrada.')
        status=row['status']
        if action=='prioritize' and status=='queued':
            priority=db.execute("SELECT COALESCE(MAX(priority),0)+1 FROM production_queue WHERE status='queued'").fetchone()[0]
            db.execute('UPDATE production_queue SET priority=? WHERE id=?',(priority,task_id))
            return 'Tarefa movida para o início da fila.'
        if action=='retry' and status in RETRYABLE:
            storage_tables(db)
            db.execute("UPDATE gameplay_inventory SET archived_at=NULL,reason='' WHERE video=?",(row['video'],))
            new_id=db.execute("""INSERT INTO production_queue(video,preset,args,status,created,retry_of)
                VALUES (?,?,?,'queued',?,?)""",(row['video'],row['preset'],row['args'],now(),task_id)).lastrowid
            return f'Nova tentativa #{new_id} adicionada à fila.'
        if action=='cancel' and status=='queued':
            db.execute("UPDATE production_queue SET status='cancelled',finished=?,log=? WHERE id=?",
                       (now(),'Cancelada antes da execução.',task_id))
            return 'Tarefa cancelada.'
        if action=='cancel' and status=='running' and ACTIVE and ACTIVE['id']==task_id:
            tree=ACTIVE['tree']
            if tree and tree.proc.poll() is not None:
                raise ValueError('A execução está terminando. Atualize a fila.')
            # Terminate first; if termination fails, report the error and don't falsely mark cancelled.
            if tree: tree.terminate()
            ACTIVE['cancel']=True
            job['status']='cancelling'
            db.execute("UPDATE production_queue SET status='cancelling' WHERE id=?",(task_id,))
            return 'Cancelamento solicitado. Aguardando encerramento dos processos.'
        raise ValueError('Ação indisponível para o estado atual da tarefa.')

def claim_task():
    global ACTIVE
    with LOCK, queue_db() as db:
        if STOP.is_set() or HARDWARE_TEST or job['status'] in BUSY or paused(db): return None
        row=db.execute("SELECT id,args FROM production_queue WHERE status='queued' ORDER BY priority DESC,id LIMIT 1").fetchone()
        if not row: return None
        run_id=datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f')+f"__fila_{row['id']}_{uuid.uuid4().hex[:8]}"
        db.execute("UPDATE production_queue SET status='running',started=?,run_id=? WHERE id=?",(now(),run_id,row['id']))
        ACTIVE={'id':row['id'],'tree':None,'cancel':False,'run_id':run_id}
        job.update(status='running',log='',queue_id=row['id'])
        return row['id'],row['args'],run_id

def worker(raw_args,queue_id,run_id):
    global ACTIVE
    tree=None; code=1; error=None
    try:
        args=json.loads(raw_args)
        with LOCK:
            if not ACTIVE['cancel']:
                tree=ProcessTree([*args,'--queue-run-id',run_id])
                ACTIVE['tree']=tree
        if tree:
            last_saved=time.monotonic()
            for line in tree.proc.stdout:
                with LOCK:
                    job['log']=(job['log']+line)[-30000:]
                    if time.monotonic()-last_saved>=5:
                        with queue_db() as db:
                            db.execute('UPDATE production_queue SET log=? WHERE id=?',(job['log'],queue_id))
                        last_saved=time.monotonic()
            code=tree.proc.wait()
    except Exception as e:
        error=str(e)
    finally:
        with LOCK:
            # Only this worker can release ownership and allow the next task.
            if tree:
                try:
                    if tree.proc.poll() is None: tree.terminate()
                    tree.proc.wait()
                finally:
                    tree.proc.stdout.close(); tree.close()
            status='cancelled' if ACTIVE['cancel'] else ('completed' if code==0 and not error else 'failed')
            path=report_path(run_id)
            try:
                if path and path.is_file():
                    report=read_json(path)
                    if status=='completed' and report.get('status')=='no_clips': status='no_clips'
                    elif status=='completed' and report.get('status')!='completed':
                        status='failed'; error=error or 'Pipeline não registrou conclusão.'
                    if status in ('cancelled','failed'): finish_report(run_id,status)
                elif status=='completed':
                    status='failed'; error='Relatório do pipeline ausente.'
            except Exception as e:
                error=(error+'; ' if error else '')+str(e)
                if status=='completed': status='failed'
            if error: job['log']=(job['log']+'\n'+error)[-30000:]
            if status=='cancelled': job['log']=(job['log']+'\nProdução cancelada. Arquivos existentes preservados.')[-30000:]
            with queue_db() as db:
                db.execute('UPDATE production_queue SET status=?,finished=?,log=? WHERE id=?',(status,now(),job['log'],queue_id))
            job.update(status=status,queue_id=None)
            ACTIVE=None

def queue_loop():
    while not STOP.is_set():
        try:
            item=claim_task()
            if item: worker(item[1],item[0],item[2])
        except Exception as e:
            print('Fila:',e,flush=True)
        STOP.wait(0.5)

def recover_queue():
    with LOCK, queue_db() as db:
        rows=db.execute("SELECT id,run_id FROM production_queue WHERE status IN ('running','cancelling')").fetchall()
        interrupted=False
        for row in rows:
            status='interrupted'
            try:
                path=report_path(row['run_id'])
                if path and path.is_file():
                    recorded=read_json(path).get('status')
                    if recorded in ('completed','no_clips','failed','cancelled'): status=recorded
                    else: finish_report(row['run_id'],'interrupted')
            except Exception as e: print('Relatório interrompido:',e,flush=True)
            if status=='interrupted': interrupted=True
            db.execute("UPDATE production_queue SET status=?,finished=? WHERE id=?",(status,now(),row['id']))
        if interrupted:
            db.execute("UPDATE queue_settings SET value='1' WHERE key='paused'")

PAGE='''<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DarkShorts Studio</title><style>
*{box-sizing:border-box}body{margin:0;background:#10131c;color:#e9edf7;font:15px system-ui}main{max-width:1100px;margin:auto;padding:28px}h1{margin:0}small{color:#9aa8c2}section{background:#191f2d;border:1px solid #30394d;border-radius:12px;padding:20px;margin:18px 0}label{display:block;color:#b9c5db;margin:10px 0 5px}select,input,button{font:inherit;padding:10px;border-radius:7px;border:1px solid #43516b;background:#101725;color:white;max-width:100%}select{width:100%}button{background:#6155d9;cursor:pointer;margin-top:16px}button:disabled{opacity:.5} .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}pre{white-space:pre-wrap;overflow:auto;max-height:300px;background:#0c1019;padding:12px}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:9px;border-bottom:1px solid #30394d;overflow-wrap:anywhere} .scroll{overflow:auto}aside{position:fixed;inset:0 auto 0 0;width:220px;background:#171c29;padding:25px 16px}aside a{display:block;color:#cbd5e1;padding:12px;text-decoration:none;border-radius:8px}aside a:hover{background:#302b58}main{margin-left:220px;max-width:1300px}video{width:100%;max-height:460px;background:#090d15;border-radius:8px}.tile{background:#101725;padding:14px;border-radius:10px;overflow-wrap:anywhere}.gallery{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px}progress{width:100%}@media(max-width:760px){aside{position:static;width:auto}aside a{display:inline-block}main{margin:0;padding:12px}}#editor .editor-grid{display:grid;grid-template-columns:minmax(200px,35%) minmax(0,1fr);gap:24px;align-items:start}#editor .preview-column{position:sticky;top:16px;min-width:0}#editVideo{display:block;width:100%;max-width:210px;max-height:320px;margin:8px auto}#visualPreview{display:block;width:100%;max-width:270px;aspect-ratio:9/16;margin:8px auto;background:#101827;border-radius:8px}#editForm input:not([type=color]):not([type=checkbox]){width:100%}#editForm input[type=checkbox]{width:auto;vertical-align:middle;margin:0 7px 0 0}#editForm input[type=color]{width:65px;height:40px;padding:4px}#editForm{min-width:0}#editForm h3{border-top:1px solid #30394d;padding-top:16px}@media(max-width:1000px){#editor .editor-grid{grid-template-columns:1fr}#editor .preview-column{position:static}}.queue-controls{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px}.queue-controls button,.queue-actions button{margin:0;padding:7px 10px;font-size:13px}.queue-actions{display:flex;flex-wrap:wrap;gap:6px;min-width:170px}.queue-actions .danger{background:#7a303c}.queue-tag{display:inline-block;padding:4px 8px;border-radius:6px;background:#28354b;white-space:nowrap}.queue-tag[data-status="completed"]{background:#194d39;color:#bbf7d0}.queue-tag[data-status="failed"],.queue-tag[data-status="cancelled"]{background:#502936;color:#fecdd3}.queue-tag[data-status="running"],.queue-tag[data-status="cancelling"]{background:#433a83;color:#ede9fe}.queue-log{max-height:245px} .export-toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0}.export-toolbar button,.export-head button,.export-entry button{margin:0}.export-toolbar select{width:auto;min-width:160px}.export-status{font-size:13px;color:#bee9dc}.export-check[hidden]{display:none}.export-check{margin:10px 0}.export-package{background:#111827;border:1px solid #344055;padding:14px;border-radius:10px;margin:14px 0}.export-head{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.export-head>div{flex:1;min-width:210px}.export-head small,.export-entry small{display:block;margin:6px 0;overflow-wrap:anywhere}.export-entry{border-top:1px solid #334155;padding:12px 0;display:grid;gap:8px}.download-link{display:inline-block;text-decoration:none;color:#e0e8ff;border:1px solid #586a90;background:#25344b;border-radius:7px;padding:7px 10px;font-size:13px}.platform-checks{display:flex;gap:12px;flex-wrap:wrap}.platform-checks label{margin:0;white-space:nowrap;font-size:14px}.platform-checks input{padding:0}.tile>strong{display:block;margin-bottom:10px}.tile>small{display:block;margin-top:8px} .storage-toolbar{display:flex;align-items:center;flex-wrap:wrap;gap:12px;margin:12px 0}.storage-toolbar button,.storage-toolbar label{margin:0}.storage-toolbar select{width:auto}.storage-table td{font-size:13px}.storage-summary{padding:12px;background:#111827;border-radius:8px} </style><aside><h2>DarkShorts</h2><small>STUDIO / LOCAL</small><a href="#overview">Visão geral</a><a href="#library">Gameplays</a><a href="#production">Nova produção</a><a href="#queueSection">Fila de produção</a><a href="#execution">Execução</a><a href="#historySection">Produções</a><a href="#gallerySection">Galeria e revisão</a><a href="#exportSection">Exportações</a><a href="#storageSection">Armazenamento</a><a href="#hardwareSection">Desempenho</a></aside><main id="overview"><h1>DarkShorts Studio</h1><small>Painel local · V0.7.1</small><section><div class="grid"><div><small>Gameplays</small><h2 id="numGames">0</h2></div><div><small>Produções</small><h2 id="numRuns">0</h2></div><div><small>Shorts disponíveis</small><h2 id="numVideos">0</h2></div></div></section><section id="library"><h2>Biblioteca de gameplays</h2><div id="drop" style="border:2px dashed #6155d9;padding:24px;border-radius:12px"><p>Arraste um MP4 ou selecione um arquivo. O original será preservado.</p><input id="uploadFile" type="file" accept=".mp4,video/mp4"><button id="uploadBtn">Importar gameplay</button><progress id="uploadProgress" max="100" value="0"></progress><p id="uploadMsg"></p></div></section><section id="production"><h2>Nova produção</h2><form id="f"><label>Gameplay</label><select name="video" id="video"></select><label>Preset visual (substitui o layout selecionado)</label><select name="preset" id="productionPreset"><option value="">Sem preset</option></select><label>Fonte</label><select name="source" id="source"><option value="new">Nova análise</option></select><div class="grid"><div><label>Modo</label><select name="mode"><option>editorial</option><option>gameplay</option><option>narrado</option></select></div><div><label>Qualidade</label><select name="quality"><option>balanced</option><option>strict</option><option>legacy</option></select></div><div><label>Layout</label><select name="layout"><option>auto</option><option>central</option><option>blur</option><option>hibrido</option></select></div><div><label>Máximo de clipes</label><input name="count" type="number" min="1" max="20" value="2" required></div></div><label>Codificação de vídeo</label><select name="encoder"><option value="auto">Automático (GPU se disponível)</option><option value="nvidia">NVIDIA NVENC</option><option value="amd">AMD AMF</option><option value="intel">Intel Quick Sync</option><option value="cpu">CPU (libx264)</option></select><small>Se a GPU falhar, a renderização tenta novamente pela CPU.</small><label><input type="checkbox" name="combat" checked> Incluir combates</label><label><input type="checkbox" name="zoom" checked> Zoom automático</label><button id="start">Adicionar à fila</button></form><p id="message"></p></section><section id="queueSection"><h2>Fila de produção</h2><p>Uma produção por vez. Pausar a fila não interrompe a produção atual.</p><div class="queue-controls"><button id="queuePause">Pausar fila</button><span id="queueState"></span></div><p id="queueMsg" role="status"></p><div class="scroll"><table><thead><tr><th>Tarefa / gameplay</th><th>Preset</th><th>Status</th><th>Registro</th><th>Ações</th></tr></thead><tbody id="queueRows"></tbody></table></div><details id="queueLogBox" hidden><summary id="queueLogTitle">Log da tarefa</summary><pre class="queue-log" id="queueLog"></pre></details></section><section id="execution"><h2>Execução <small id="status"></small></h2><details><summary>Logs técnicos</summary><pre id="log"></pre></details></section><section id="historySection"><h2>Histórico de produções</h2><div class="scroll"><table><thead><tr><th>Execução</th><th>Gameplay</th><th>Status</th><th>Saídas</th></tr></thead><tbody id="history"></tbody></table></div></section><section id="gallerySection"><h2>Galeria e revisão</h2><div class="export-toolbar"><label for="galleryFilter">Filtrar:</label><select id="galleryFilter"><option value="all">Todos</option><option>Aprovado</option><option>Pendente</option><option>Rejeitado</option><option value="available">Aprovados não exportados</option><option value="exported">Exportados</option><option value="published">Postagem registrada</option></select><button id="reloadGallery">Atualizar galeria</button></div><div class="export-toolbar"><button id="selectApproved">Selecionar aprovados (até 100)</button><button id="clearSelection">Limpar seleção</button><button id="exportSelected" disabled>Exportar selecionados (0)</button></div><small id="exportStats"></small><p id="galleryMsg" role="status"></p><div class="gallery" id="gallery"></div></section><section id="exportSection"><h2>Exportações</h2><small id="exportFolder"></small><p>Baixe os vídeos e textos ou abra a pasta do lote. Marque as redes somente depois de publicar manualmente.</p><button id="reloadExports">Atualizar exportações</button><p id="exportMsg" role="status"></p><div id="exportHistory"></div></section><section id="storageSection"><h2>Biblioteca e armazenamento</h2><p class="storage-summary" id="storageSummary"></p><p>Gameplays com todos os Shorts revisados e aprovados exportados são arquivadas automaticamente. Restaurar fixa a gravação na lista ativa. Arquivar não apaga o vídeo.</p><div class="storage-toolbar"><label for="storageFilter">Exibir:</label><select id="storageFilter"><option value="all">Todas</option><option value="active">Ativas</option><option value="archived">Arquivadas</option></select><button id="reloadStorage">Atualizar</button></div><div class="scroll"><table class="storage-table"><thead><tr><th>Gameplay</th><th>Tamanho</th><th>Biblioteca</th><th>Revisão</th><th>Situação</th><th>Limpeza</th><th>Ações</th></tr></thead><tbody id="storageRows"></tbody></table></div><h3>Limpeza segura</h3><p id="cleanupSummary"></p><label><input id="autoCleanup" type="checkbox"> Limpeza automática enquanto o painel estiver aberto</label><p><small>Remove somente quadros/contact sheets e edições verticais intermediárias de projetos arquivados e publicados. Preserva gameplays originais, clipes, Shorts finais, manifestos e exportações.</small></p><button id="cleanupNow" disabled>Limpar elegíveis agora</button><p id="storageMsg" role="status"></p><details><summary>Histórico de limpeza</summary><ul id="cleanupHistory"></ul></details></section><section id="hardwareSection"><h2>Desempenho e hardware</h2><p>O teste codifica amostras H.264 em 1920 × 1080 e 1080 × 1920. GPU compatível não significa que o OCR ou todos os filtros serão acelerados. Os tempos das amostras incluem inicialização e não medem a velocidade da produção.</p><button id="hardwareTest">Testar encoders disponíveis</button><p id="hardwareStatus" role="status"></p><div class="scroll"><table><thead><tr><th>Encoder</th><th>Resultado</th><th>Detalhes</th></tr></thead><tbody id="hardwareRows"></tbody></table></div><small>Selecione Automático, NVIDIA, AMD, Intel ou CPU em cada produção/reedição. Testar não altera configurações nem vídeos.</small></section><section id="editor" hidden><h2>Editor de revisão</h2><p id="editName"></p><div class="editor-grid"><div class="preview-column"><small>Prévia visual instantânea (ilustrativa)</small><canvas id="visualPreview" width="1080" height="1920"></canvas><small>Vídeo anterior — reprodução original</small><video id="editVideo" controls preload="metadata"></video></div><form id="editForm"><fieldset style="border:1px solid #30394d;border-radius:8px;padding:12px;margin:0 0 14px"><legend>Tempo do vídeo</legend><label for="keepTrim"><input id="keepTrim" type="checkbox" checked> Manter a duração original (sem cortar)</label><p id="trimLimit" style="margin:8px 0;color:#9aa8c2"></p><div class="grid"><div><label for="trimStart">Início (segundos)</label><input id="trimStart" name="start" type="number" step="any" value="0" disabled></div><div><label for="trimEnd">Final (segundos)</label><input id="trimEnd" name="end" type="number" step="any" disabled></div></div><button type="button" id="trimFullEnd" disabled style="margin-top:8px">Usar final do vídeo</button><p id="trimStatus" role="status" style="margin:10px 0 0"></p></fieldset><label>Título</label><input name="title" maxlength="120" required><label>Gancho</label><input name="hook" maxlength="100" required><label>Layout</label><select name="layout"><option>hibrido</option><option>central</option><option>blur</option></select><label>Modo</label><select name="mode"><option>editorial</option><option>gameplay</option></select><label>Codificação de vídeo</label><select name="encoder"><option value="auto">Automático (GPU se disponível)</option><option value="nvidia">NVIDIA NVENC</option><option value="amd">AMD AMF</option><option value="intel">Intel Quick Sync</option><option value="cpu">CPU (libx264)</option></select><h3>Identidade visual (modo Editorial)</h3><label>Preset salvo</label><select id="editorPreset"><option value="">Sem preset</option></select><button type="button" id="applyPreset">Aplicar preset</button><button type="button" id="clearPreset">Limpar preset e arquivos</button><label>Nome do preset</label><input id="presetName" maxlength="60"><button type="button" id="savePreset">Salvar / atualizar preset</button><p id="presetMsg"></p><label>Cor de destaque</label><input type="color" name="accent" value="#fbbf24"><label>Cor do texto</label><input type="color" name="text_color" value="#ffffff"><label>Cor das bordas</label><input type="color" name="background" value="#101827"><label>Tamanho máximo do gancho</label><input type="number" name="font_size" min="24" max="76" value="48"><label>Fonte TTF ou OTF</label><input type="file" id="fontAsset" accept=".ttf,.otf"><label>Borda superior (1080 × 300, híbrido)</label><input type="file" id="topAsset" accept=".png,.jpg,.jpeg"><label>Borda inferior (1080 × 300, híbrido)</label><input type="file" id="bottomAsset" accept=".png,.jpg,.jpeg"><p><small>Imagens serão ajustadas ao tamanho da borda. Sem arquivo, usa a cor escolhida.</small></p><button type="submit">Renderizar nova versão</button></form></div><p id="editMsg"></p></section></main><script>
const token='TOKEN_VALUE';let catalog=[];const $=id=>document.getElementById(id);function options(){const v=catalog.find(x=>x.name===$('video').value);$('source').replaceChildren(new Option('Nova análise','new'));for(const a of v?.analyses||[])$('source').add(new Option(a,a));}async function init(){catalog=await (await fetch('/catalog')).json();$('video').replaceChildren();$('numGames').textContent=catalog.length;for(const v of catalog)$('video').add(new Option(v.name,v.name));options();} $('video').onchange=options;async function refresh(){try{const d=await(await fetch('/state')).json();$('status').textContent=translate(d.job.status);$('numRuns').textContent=d.reports.length;$('log').textContent=d.job.log;$('start').disabled=!catalog.length;renderQueue(d.queue||[],!!d.queue_paused);$('history').replaceChildren();for(const r of d.reports){const tr=document.createElement('tr');for(const k of ['run','video','status','outputs']){const td=document.createElement('td');td.textContent=k==='status'?translate(r[k]):r[k];tr.append(td)}$('history').append(tr)}}catch(e){$('message').textContent=String(e)}}$('f').onsubmit=async e=>{e.preventDefault();$('start').disabled=true;try{const r=await fetch('/start',{method:'POST',headers:{'X-Token':token},body:new URLSearchParams(new FormData(e.target))});$('message').textContent=(await r.json()).message;await refresh()}catch(e){$('message').textContent=String(e)}};let queuePaused=false, queueBusy=false, lastQueueKey='';
async function queueAction(action,id){
 if(queueBusy)return;
 if(action==='cancel'&&!confirm('Cancelar esta tarefa? Os arquivos já criados serão preservados.'))return;
 queueBusy=true;try{
   const body=new URLSearchParams({action});if(id!=null)body.set('id',id);
   const r=await fetch('/queue-action',{method:'POST',headers:{'X-Token':token},body});
   const d=await r.json();$('queueMsg').textContent=d.message;await refresh();
 }catch(e){$('queueMsg').textContent=String(e)}finally{queueBusy=false;}
}
$('queuePause').onclick=()=>queueAction(queuePaused?'resume':'pause');
async function queueLog(id){
 try{const r=await fetch('/queue-log?id='+encodeURIComponent(id));const d=await r.json();if(!r.ok)throw Error(d.message);
 $('queueLogBox').hidden=false;$('queueLogBox').open=true;$('queueLogTitle').textContent='Log da tarefa #'+id;$('queueLog').textContent=d.log||'Ainda não há log.';
 }catch(e){$('queueMsg').textContent=String(e)}
}
function renderQueue(rows,isPaused){
 queuePaused=isPaused;$('queueState').textContent=isPaused?'Pausada — não inicia novas produções':'Ativa — '+rows.filter(r=>r.status==='queued').length+' aguardando';
 $('queuePause').textContent=isPaused?'Retomar fila':'Pausar fila';
 const key=JSON.stringify(rows);if(key===lastQueueKey)return;lastQueueKey=key;
 $('queueRows').replaceChildren();let position=0;
 for(const r of rows){
  const tr=document.createElement('tr');
  const first=document.createElement('td');const name=document.createElement('strong');name.textContent='#'+r.id+' · '+r.video;first.append(name);
  if(r.retry_of){const t=document.createElement('div');t.textContent='Nova tentativa de #'+r.retry_of;first.append(t)}
  if(r.status==='queued'){const t=document.createElement('small');t.textContent='Posição '+(++position);first.append(t)}tr.append(first);
  const pr=document.createElement('td');pr.textContent=r.preset||'Sem preset';const enc=document.createElement('small');enc.style.display='block';enc.textContent='Encoder: '+(({auto:'Automático',nvidia:'NVIDIA',amd:'AMD',intel:'Intel',cpu:'CPU'})[r.encoder]||'Automático');pr.append(enc);tr.append(pr);
  const status=document.createElement('td'),tag=document.createElement('span');tag.className='queue-tag';tag.dataset.status=r.status;tag.textContent=translate(r.status);status.append(tag);tr.append(status);
  const date=document.createElement('td');for(const [label,value] of [['Criada',r.created],['Início',r.started],['Fim',r.finished]])if(value){const t=document.createElement('div');t.textContent=label+': '+value.replace('T',' ');date.append(t)}tr.append(date);
  const actions=document.createElement('td'), group=document.createElement('div');group.className='queue-actions';
  function action(label,fn,danger=false){const b=document.createElement('button');b.textContent=label;b.onclick=fn;if(danger)b.className='danger';group.append(b)}
  if(r.status==='queued'){action('Priorizar',()=>queueAction('prioritize',r.id));action('Cancelar',()=>queueAction('cancel',r.id),true);}
  if(r.status==='running')action('Cancelar',()=>queueAction('cancel',r.id),true);
  if(['failed','interrupted','cancelled','no_clips'].includes(r.status))action('Tentar novamente',()=>queueAction('retry',r.id));
  action('Ver log',()=>queueLog(r.id));actions.append(group);tr.append(actions);$('queueRows').append(tr);
 }
}
const translate=s=>({queued:'Na fila',idle:'Aguardando',running:'Em execução',cancelling:'Cancelando',cancelled:'Cancelada',completed:'Concluído',failed:'Falhou',interrupted:'Interrompido',no_clips:'Sem clipes'})[s]||s;
function upload(file){if(!file)return;const x=new XMLHttpRequest();$('uploadBtn').disabled=true;$('uploadMsg').textContent='Importando...';x.open('POST','/upload');x.setRequestHeader('X-Token',token);x.setRequestHeader('X-Filename',encodeURIComponent(file.name));x.upload.onprogress=e=>{if(e.lengthComputable)$('uploadProgress').value=e.loaded/e.total*100};x.onload=async()=>{$('uploadBtn').disabled=false;try{$('uploadMsg').textContent=JSON.parse(x.responseText).message;if(x.status===200){await init();await refresh()}}catch(e){$('uploadMsg').textContent='Falha na importação'}};x.onerror=()=>{$('uploadBtn').disabled=false;$('uploadMsg').textContent='Conexão interrompida'};x.send(file)}
$('uploadBtn').onclick=()=>upload($('uploadFile').files[0]);$('drop').ondragover=e=>e.preventDefault();$('drop').ondrop=e=>{e.preventDefault();if(!$('uploadBtn').disabled)upload(e.dataTransfer.files[0])};
let galleryData=[], selectedExports=new Set(), exporting=false;
const eligible=r=>r.review==='Aprovado'&&!r.exported;
function updateExportControls(){
 const ids=new Set(galleryData.filter(eligible).map(r=>r.id));
 for(const id of selectedExports)if(!ids.has(id))selectedExports.delete(id);
 $('exportSelected').disabled=exporting||selectedExports.size===0||selectedExports.size>100;
 $('exportSelected').textContent='Exportar selecionados ('+selectedExports.size+')';
 $('selectApproved').disabled=exporting||ids.size===0;
 $('clearSelection').disabled=exporting||selectedExports.size===0;
 $('exportStats').textContent=ids.size+' aprovado(s) disponível(is) para exportar · '+selectedExports.size+' selecionado(s)';
}
$('selectApproved').onclick=()=>{selectedExports=new Set(galleryData.filter(eligible).slice(0,100).map(r=>r.id));renderGallery()};
$('clearSelection').onclick=()=>{selectedExports.clear();renderGallery()};
$('galleryFilter').onchange=()=>renderGallery();
$('exportSelected').onclick=()=>sendExport([...selectedExports]);
async function postJson(path,data){
 const res=await fetch(path,{method:'POST',headers:{'X-Token':token,'Content-Type':'application/json'},body:JSON.stringify(data)});
 const d=await res.json();if(!res.ok)throw Error(d.message||'Operação não concluída');return d;
}
async function sendExport(ids){
 if(exporting||!ids.length)return;
 exporting=true;updateExportControls();$('galleryMsg').textContent='Copiando vídeos e preparando textos...';
 try{
   const result=await postJson('/export',{ids});selectedExports.clear();
   await gallery();await loadExports();await loadStorage();
   $('galleryMsg').textContent=result.message+' Confira em Exportações.';
   $('exportMsg').textContent=result.message;
   $('exportSection').scrollIntoView({behavior:'smooth'});
 }catch(e){$('galleryMsg').textContent=String(e)}
 finally{exporting=false;updateExportControls()}
}
function galleryFilter(r){
 const f=$('galleryFilter').value;
 return f==='all'||(f==='available'&&eligible(r))||(f==='exported'&&r.exported)||(f==='published'&&Object.keys(r.publications||{}).length>0)||r.review===f;
}
function renderGallery(){
 $('gallery').replaceChildren();updateExportControls();
 const rows=galleryData.filter(galleryFilter);
 for(const r of rows){
  const card=document.createElement('div');card.className='tile';
  const title=document.createElement('strong');title.textContent=r.title;card.append(title);
  const v=document.createElement('video');v.controls=true;v.preload='none';v.src='/media?id='+encodeURIComponent(r.id);card.append(v);
  const details=document.createElement('small');details.textContent=r.file+' · '+r.run;card.append(details);
  const status=document.createElement('p');status.className='export-status';card.append(status);
  const choices=document.createElement('div');choices.className='queue-actions';card.append(choices);
  let select=document.createElement('label');select.className='export-check';let check=document.createElement('input');check.type='checkbox';
  check.onchange=()=>{if(check.checked){if(selectedExports.size>=100){check.checked=false;$('galleryMsg').textContent='Limite de 100 vídeos por lote.';return}selectedExports.add(r.id)}else selectedExports.delete(r.id);updateExportControls()};
  select.append(check,document.createTextNode(' Selecionar para exportação'));card.append(select);
  const one=document.createElement('button');one.textContent='Exportar este Short';one.onclick=()=>sendExport([r.id]);card.append(one);
  function syncCard(){
   const available=eligible(r);select.hidden=!available;one.hidden=!available;check.disabled=!available;
   if(!available)selectedExports.delete(r.id);check.checked=selectedExports.has(r.id);
   status.textContent=r.review+(r.exported?' · Exportado':'')+(Object.keys(r.publications||{}).length?' · Postagem registrada':'');
   for(const b of choices.querySelectorAll('[data-decision]'))b.disabled=b.dataset.decision===r.review;
  }
  for(const decision of ['Aprovado','Rejeitado','Pendente']){
   const b=document.createElement('button');b.textContent=decision;b.dataset.decision=decision;
   b.onclick=async()=>{try{
    const res=await fetch('/review',{method:'POST',headers:{'X-Token':token},body:new URLSearchParams({id:r.id,decision})});
    const d=await res.json();if(!res.ok)throw Error(d.message);r.review=decision;syncCard();updateExportControls();
    if(!galleryFilter(r))renderGallery();loadStorage();
   }catch(e){$('galleryMsg').textContent=String(e)}};
   choices.append(b);
  }
  const edit=document.createElement('button');edit.textContent='Reeditar';edit.onclick=()=>openEditor(r);choices.append(edit);
  syncCard();$('gallery').append(card);
 }
 if(!rows.length){const p=document.createElement('p');p.textContent='Nenhum Short corresponde ao filtro.';$('gallery').append(p)}
}
async function gallery(){
 try{const res=await fetch('/gallery');if(!res.ok)throw Error('Não foi possível atualizar a galeria');
 galleryData=await res.json();$('numVideos').textContent=galleryData.length;renderGallery();$('galleryMsg').textContent='';
 }catch(e){$('galleryMsg').textContent=String(e)}
}
function downloadLink(label,pkg,id,kind){
 const a=document.createElement('a');a.className='download-link';a.textContent=label;
 a.href='/export-download?'+new URLSearchParams({package:pkg,id,kind});a.download='';return a;
}
async function loadExports(){
 try{
   const r=await fetch('/exports');if(!r.ok)throw Error('Não foi possível carregar as exportações');
   const data=await r.json();$('exportFolder').textContent=data.folder;$('exportHistory').replaceChildren();
   if(!data.packages.length){$('exportHistory').textContent='Nenhum lote exportado ainda.';return}
   for(const pkg of data.packages){
    const box=document.createElement('article');box.className='export-package';
    const head=document.createElement('div');head.className='export-head';
    const label=document.createElement('div');const title=document.createElement('strong');title.textContent=pkg.created_at.replace('T',' ')+' · '+pkg.count+' Short(s)';
    const detail=document.createElement('small');detail.textContent=pkg.package+' · '+(pkg.size_bytes/1048576).toFixed(1)+' MiB disponíveis';label.append(title,detail);head.append(label);
    const open=document.createElement('button');open.textContent='Abrir pasta';open.onclick=async()=>{try{$('exportMsg').textContent=(await postJson('/open-export',{package:pkg.package})).message}catch(e){$('exportMsg').textContent=String(e)}};
    head.append(open,downloadLink('Manifesto',pkg.package,'','manifest'));box.append(head);
    for(const item of pkg.items){
     const entry=document.createElement('div');entry.className='export-entry';
     const name=document.createElement('strong');name.textContent=item.title;entry.append(name);
     const actions=document.createElement('div');actions.className='queue-actions';
     if(item.video_available)actions.append(downloadLink('Baixar MP4',pkg.package,item.video_id,'video'));
     if(item.text_available)actions.append(downloadLink('Baixar texto',pkg.package,item.video_id,'text'));
     const caption=[item.title,item.description,(item.hashtags||[]).join(' ')].filter(Boolean).join('\\n\\n');
     const copy=document.createElement('button');copy.textContent='Copiar legenda';copy.onclick=async()=>{try{await navigator.clipboard.writeText(caption);$('exportMsg').textContent='Legenda copiada.'}catch(e){$('exportMsg').textContent='Não foi possível copiar. Baixe o texto.'}};
     actions.append(copy);entry.append(actions);
     if(!item.available){const warn=document.createElement('small');warn.textContent='Algum arquivo foi removido ou está incompleto. O histórico foi preservado.';entry.append(warn)}
     const note=document.createElement('small');note.textContent='Publicado manualmente em:';entry.append(note);
     const platforms=document.createElement('div');platforms.className='platform-checks';
     for(const platform of data.platforms){
      const lab=document.createElement('label');const cb=document.createElement('input');cb.type='checkbox';cb.checked=!!item.publications[platform];
      lab.append(cb,document.createTextNode(' '+platform));if(cb.checked)lab.title='Registrado em '+item.publications[platform].replace('T',' ');
      cb.onchange=async()=>{const desired=cb.checked;cb.disabled=true;try{
       await postJson('/publication',{id:item.video_id,platform,published:desired});
       $('exportMsg').textContent=desired?'Publicação registrada.':'Registro removido.';
       await loadExports();await gallery();await loadStorage();
      }catch(e){cb.checked=!desired;$('exportMsg').textContent=String(e)}finally{cb.disabled=false}};
      platforms.append(lab);
     }
     entry.append(platforms);box.append(entry);
    }
    $('exportHistory').append(box);
   }
 }catch(e){$('exportMsg').textContent=String(e)}
}
$('reloadExports').onclick=loadExports;
let storageLoading=false;
function bytesHuman(n){const u=['B','KiB','MiB','GiB','TiB'];let x=Number(n)||0,i=0;while(x>=1024&&i<u.length-1){x/=1024;i++}return x.toFixed(i?1:0)+' '+u[i]}
async function loadStorage(){
 if(storageLoading)return;
 storageLoading=true;
 try{
  const r=await fetch('/storage');if(!r.ok)throw Error('Não foi possível consultar armazenamento');
  const d=await r.json();$('autoCleanup').checked=d.auto_cleanup;
  const archived=d.projects.filter(p=>p.archived);
  const eligible=d.projects.reduce((s,p)=>s+p.cleanup_bytes,0);
  $('storageSummary').textContent=d.projects.length+' gravação(ões) · '+archived.length+' arquivada(s) · '+bytesHuman(d.free_bytes)+' livres de '+bytesHuman(d.total_bytes);
  $('cleanupSummary').textContent=bytesHuman(eligible)+' em arquivos elegíveis para limpeza. Retenção de '+d.retention_days+' dias após a última produção ou postagem registrada.';
  $('cleanupNow').disabled=!eligible;
  const target=$('storageRows');target.replaceChildren();
  const filter=$('storageFilter').value;
  for(const p of d.projects.filter(p=>filter==='all'||(filter==='archived'?p.archived:!p.archived))){
    const tr=document.createElement('tr');
    for(const value of [p.name,bytesHuman(p.size_bytes),p.archived?'Arquivada':p.pinned?'Ativa (fixada)':'Ativa',p.approved+'/'+p.shorts+' aprovados',p.reason,p.cleanup_bytes?bytesHuman(p.cleanup_bytes):p.cleanup_reason]){
      const td=document.createElement('td');td.textContent=value;tr.append(td);
    }
    const td=document.createElement('td'),actions=document.createElement('div');actions.className='queue-actions';
    function action(label,act){
      const b=document.createElement('button');b.textContent=label;b.onclick=async()=>{try{
       const data=await postJson('/archive',{video:p.name,action:act});$('storageMsg').textContent=data.message;await loadStorage();
      }catch(e){$('storageMsg').textContent=String(e)}};actions.append(b);
    }
    if(p.archived)action('Restaurar','restore');
    else{if(!p.queued)action('Arquivar','archive');if(p.pinned)action('Voltar ao automático','automatic')}
    td.append(actions);tr.append(td);target.append(tr);
  }
  $('cleanupHistory').replaceChildren();
  for(const h of d.history){
   const li=document.createElement('li');li.textContent=h.created.replace('T',' ')+' · '+h.video+' · '+h.files+' arquivo(s) · '+bytesHuman(h.bytes)+(h.errors!=='[]'?' · houve arquivos bloqueados':'');$('cleanupHistory').append(li);
  }
  // Keep the current selection if it is still active, otherwise choose an active one.
  const current=$('video').value,source=$('source').value;
  const fresh=await(await fetch('/catalog')).json();
  if(JSON.stringify(fresh)!==JSON.stringify(catalog)){
   catalog=fresh;$('video').replaceChildren();for(const v of catalog)$('video').add(new Option(v.name,v.name));
   if(catalog.some(v=>v.name===current))$('video').value=current;
   options();if($('video').value===current&&[...$('source').options].some(o=>o.value===source))$('source').value=source;
   $('numGames').textContent=catalog.length;
  }
 }catch(e){$('storageMsg').textContent=String(e)}
 finally{storageLoading=false;}
}
$('reloadStorage').onclick=loadStorage;
$('storageFilter').onchange=loadStorage;
$('autoCleanup').onchange=async e=>{
 const enabled=e.target.checked;
 if(enabled&&!confirm('Ativar limpeza automática de quadros de revisão e edições intermediárias elegíveis após 11 dias? Originais, clipes, Shorts finais e exportações serão preservados.')){e.target.checked=false;return}
 try{$('storageMsg').textContent=(await postJson('/storage-setting',{enabled})).message;await loadStorage()}catch(err){e.target.checked=!enabled;$('storageMsg').textContent=String(err)}
};
$('cleanupNow').onclick=async()=>{
 if(!confirm('Remover permanentemente apenas os arquivos intermediários elegíveis identificados na prévia? Os originais e finais serão mantidos.'))return;
 $('cleanupNow').disabled=true;
 try{const r=await postJson('/cleanup',{confirm:true});$('storageMsg').textContent=r.message+' '+bytesHuman(r.bytes)+' liberados.'+(r.errors.length?' Alguns arquivos não puderam ser removidos.':'');await loadStorage()}
 catch(e){$('storageMsg').textContent=String(e);await loadStorage()}
};
let editing=null, clipDuration=0, editSubmitting=false, editorRequest=0;
const trimFmt=n=>Number(n.toFixed(3)).toLocaleString('pt-BR',{maximumFractionDigits:3});
function durationInterval(){
 if(!Number.isFinite(clipDuration)||clipDuration<=0)return {error:'Duração do recorte indisponível.'};
 if($('keepTrim').checked)return {start:0,end:clipDuration,keep:true};
 const start=$('trimStart').valueAsNumber;let end=$('trimEnd').valueAsNumber;
 if(!Number.isFinite(start)||!Number.isFinite(end))return {error:'Informe o início e o final em segundos.'};
 if(start<0||start>=clipDuration)return {error:'O início deve ficar entre 0 e '+trimFmt(clipDuration)+' s (antes do final).'};
 let snapped=false;
 if(end>clipDuration){
  const rounded=[1,10,100,1000].some(scale=>Math.abs(end-Math.floor(clipDuration*scale+0.5+1e-9)/scale)<1e-8);
  if(end-clipDuration<=0.5+1e-8&&rounded){end=clipDuration;snapped=true;}
  else return {error:'O final ultrapassa a duração de '+trimFmt(clipDuration)+' s. Use “Usar final do vídeo”.'};
 }
 if(end<=start)return {error:'O final deve ser maior que o início.'};
 if(end-start<1-1e-8)return {error:'Deixe pelo menos 1 segundo entre início e final.'};
 return {start,end,keep:false,snapped};
}
function updateTrim(){
 const keep=$('keepTrim').checked;
 $('trimStart').disabled=keep;$('trimEnd').disabled=keep;$('trimFullEnd').disabled=keep;
 if(keep){$('trimStart').value='0';$('trimEnd').value=String(clipDuration);}
 const interval=durationInterval(),status=$('trimStatus');
 status.style.color=interval.error?'#fca5a5':'#a7f3d0';
 status.textContent=interval.error||(interval.keep?'Duração preservada: '+trimFmt(clipDuration)+' s.':'Nova duração: '+trimFmt(interval.end-interval.start)+' s.'+(interval.snapped?' O final arredondado será ajustado ao último instante disponível.':''));
 return interval;
}
$('keepTrim').onchange=updateTrim;
$('trimStart').oninput=updateTrim;$('trimEnd').oninput=updateTrim;
$('trimFullEnd').onclick=()=>{$('trimEnd').value=String(clipDuration);updateTrim()};
async function openEditor(r){
 if(editSubmitting)return;
 const request=++editorRequest;
 try{
  const res=await fetch('/edit-info?id='+encodeURIComponent(r.id));const d=await res.json();if(request!==editorRequest)return;if(!res.ok)throw Error(d.message);
  editing=r.id;clipDuration=Number(d.duration);
  if(!Number.isFinite(clipDuration)||clipDuration<=0)throw Error('Duração do recorte indisponível.');
  const f=$('editForm');f.reset();savedAssets={};$('editorPreset').value='';$('keepTrim').checked=true;
  $('trimLimit').textContent='Recorte disponível: 0 a '+trimFmt(clipDuration)+' s. Desmarque a opção acima somente se quiser cortar.';
  updateTrim();
  f.elements.title.value=d.title;f.elements.hook.value=d.hook;f.elements.layout.value=d.layout;f.elements.mode.value=d.mode==='gameplay'?'gameplay':'editorial';
  $('editName').textContent=r.file;$('editVideo').src='/media?id='+encodeURIComponent(r.id);$('editor').hidden=false;resetVisualPreview();$('editor').scrollIntoView();$('editMsg').textContent='A prévia visual é ilustrativa; o player mostra a versão anterior.';
 }catch(e){if(request===editorRequest)$('galleryMsg').textContent=String(e)}
}
$('editForm').onsubmit=async e=>{
 e.preventDefault();if(editSubmitting||!editing)return;
 const interval=updateTrim();if(interval.error){$('trimStatus').scrollIntoView({block:'nearest'});$('editMsg').textContent=interval.error;return;}
 const body=new URLSearchParams(new FormData(e.target));
 body.set('id',editing);body.set('trim_mode',interval.keep?'keep':'custom');body.set('start',String(interval.start));body.set('end',String(interval.end));
 if(interval.snapped)$('trimEnd').value=String(interval.end);
 for(const [k,v] of Object.entries(savedAssets))body.set(k,v);
 const btn=e.target.querySelector('button[type="submit"]');editSubmitting=true;btn.disabled=true;
 const oldLabel=btn.textContent;btn.textContent='Enviando...';$('editMsg').textContent='Preparando reedição...';
 try{
  for(const [id,key] of [['fontAsset','font'],['topAsset','top'],['bottomAsset','bottom']]){const file=$(id).files[0];if(!file)continue;const res=await fetch('/asset',{method:'POST',headers:{'X-Token':token,'X-Filename':encodeURIComponent(file.name)},body:file});const data=await res.json();if(!res.ok)throw Error(data.message);body.set(key,data.asset)}
  const r=await fetch('/reedit',{method:'POST',headers:{'X-Token':token},body});const data=await r.json();if(!r.ok)throw Error(data.message);$('editMsg').textContent=data.message+(interval.snapped?' Final ajustado à duração real.':'');refresh();
 }catch(err){$('editMsg').textContent=String(err)}
 finally{editSubmitting=false;btn.disabled=false;btn.textContent=oldLabel}
};
const previewCanvas=$('visualPreview'), ctx=previewCanvas.getContext('2d');
let previewImages={}, previewFont='Arial', previewEpoch=0;
function drawVisualPreview(){
 const f=$('editForm').elements, layout=f.layout.value, editorial=f.mode.value==='editorial';
 const bg=f.background.value, accent=f.accent.value, color=f.text_color.value;
 ctx.fillStyle=layout==='hibrido'&&editorial?bg:'#101827';ctx.fillRect(0,0,1080,1920);
 const y=layout==='hibrido'?300:layout==='blur'?656:0, h=layout==='hibrido'?1320:layout==='blur'?608:1920;
 ctx.fillStyle='#344653';ctx.fillRect(0,y,1080,h);
 ctx.fillStyle='#b5c4d4';ctx.font='42px Arial';ctx.textAlign='center';ctx.textBaseline='top';ctx.fillText('ÁREA DA GAMEPLAY',540,y+h/2-22);
 if(!editorial)return;
 if(layout==='hibrido'){for(const [key,py] of [['topAsset',0],['bottomAsset',1620]])if(previewImages[key])ctx.drawImage(previewImages[key],0,py,1080,300);}
 function textLines(lines,size,py,ink,gap=8){ctx.font=size+'px '+previewFont;ctx.textAlign='center';ctx.textBaseline='top';const widths=lines.map(t=>ctx.measureText(t).width), w=Math.max(...widths,0);ctx.fillStyle=bg;ctx.globalAlpha=.85;ctx.fillRect(540-w/2-10,py-10,w+20,lines.length*(size+gap)-gap+20);ctx.globalAlpha=1;ctx.fillStyle=ink;lines.forEach((t,i)=>ctx.fillText(t,540,py+i*(size+gap),900));}
 const hook=f.hook.value.toUpperCase().trim();
 function linesFor(size){ctx.font=size+'px '+previewFont;let lines=[], line='';for(let word of hook.split(/\\s+/)){while(ctx.measureText(word).width>900&&word.length>1){if(line){lines.push(line);line=''}let j=1;while(j<word.length&&ctx.measureText(word.slice(0,j+1)).width<=900)j++;lines.push(word.slice(0,j));word=word.slice(j)}if(line&&ctx.measureText(line+' '+word).width>900){lines.push(line);line=word}else line+=(line?' ':'')+word}if(line)lines.push(line);return lines}
 let size=Math.max(24,Math.min(76,Number(f.font_size.value)||48)),lines=linesFor(size);
 if(layout==='hibrido'){
  ctx.save();ctx.beginPath();ctx.rect(0,0,1080,300);ctx.clip();
  textLines(['FORTNITE'],52,34,accent);
  let top=112;while(size>16&&lines.length*(size+8)-8>300-top-34){size--;lines=linesFor(size)}
  if(lines.length)textLines(lines,size,top,color);ctx.restore();
 }else{textLines(['FORTNITE'],52,160,accent);if(lines.length)textLines(lines,size,235,color)}

}
function resetVisualPreview(){previewEpoch++;previewImages={};previewFont='Arial';drawVisualPreview();}
$('editForm').addEventListener('input',drawVisualPreview);
for(const key of ['topAsset','bottomAsset'])$(key).addEventListener('change',()=>{delete previewImages[key];drawVisualPreview();const file=$(key).files[0], epoch=previewEpoch;if(!file)return;const url=URL.createObjectURL(file), img=new Image();img.onload=()=>{URL.revokeObjectURL(url);if(epoch===previewEpoch&&$(key).files[0]===file){previewImages[key]=img;drawVisualPreview();}};img.onerror=()=>URL.revokeObjectURL(url);img.src=url;});
$('fontAsset').addEventListener('change',async()=>{previewFont='Arial';drawVisualPreview();const file=$('fontAsset').files[0], epoch=previewEpoch;if(!file)return;try{const name='PreviewFont'+Date.now(), face=new FontFace(name,await file.arrayBuffer());await face.load();if(epoch===previewEpoch&&$('fontAsset').files[0]===file){document.fonts.add(face);previewFont=name;drawVisualPreview();}}catch(e){$('editMsg').textContent='Não foi possível visualizar a fonte no navegador.';}});
let savedAssets={}, presetRows=[];
async function loadPresets(){presetRows=await(await fetch('/presets')).json();for(const id of ['productionPreset','editorPreset']){const el=$(id), old=el.value;el.replaceChildren(new Option('Sem preset',''));for(const p of presetRows)el.add(new Option(p.name,p.name));el.value=old;}}
$('applyPreset').onclick=async()=>{const p=presetRows.find(x=>x.name===$('editorPreset').value);if(!p)return;const f=$('editForm').elements;resetVisualPreview();savedAssets={};f.layout.value=p.layout;$('presetName').value=p.name;for(const k of ['accent','text_color','background','font_size'])f[k].value=p.style[k];for(const [id,k] of [['fontAsset','font'],['topAsset','top'],['bottomAsset','bottom']]){$(id).value='';if(!p.style[k])continue;savedAssets[k]=p.style[k];const url='/visual-asset?name='+encodeURIComponent(p.style[k]),epoch=previewEpoch;if(k==='font'){try{const name='PresetFont'+Date.now(),face=new FontFace(name,'url('+url+')');await face.load();if(epoch===previewEpoch){document.fonts.add(face);previewFont=name;drawVisualPreview();}}catch(e){$('presetMsg').textContent=String(e)}}else{const img=new Image();img.onload=()=>{if(epoch===previewEpoch){previewImages[id]=img;drawVisualPreview();}};img.src=url;}}drawVisualPreview();};
$('clearPreset').onclick=()=>{savedAssets={};$('editorPreset').value='';$('presetName').value='';for(const id of ['fontAsset','topAsset','bottomAsset'])$(id).value='';resetVisualPreview();};
$('savePreset').onclick=async()=>{try{const name=$('presetName').value.trim();if(!name)throw Error('Informe um nome');if(presetRows.some(p=>p.name===name)&&!confirm('Atualizar preset existente?'))return;const body=new URLSearchParams(new FormData($('editForm')));body.set('preset_name',name);for(const [k,v] of Object.entries(savedAssets))body.set(k,v);for(const [id,k] of [['fontAsset','font'],['topAsset','top'],['bottomAsset','bottom']]){const file=$(id).files[0];if(!file)continue;const res=await fetch('/asset',{method:'POST',headers:{'X-Token':token,'X-Filename':encodeURIComponent(file.name)},body:file});const d=await res.json();if(!res.ok)throw Error(d.message);body.set(k,d.asset);savedAssets[k]=d.asset;$(id).value='';}const res=await fetch('/preset-save',{method:'POST',headers:{'X-Token':token},body});const d=await res.json();if(!res.ok)throw Error(d.message);$('presetMsg').textContent=d.message;await loadPresets();$('editorPreset').value=name;}catch(e){$('presetMsg').textContent=String(e)}};
loadPresets().catch(e=>$('presetMsg').textContent=String(e));
$('hardwareTest').onclick=async()=>{
 const btn=$('hardwareTest');btn.disabled=true;$('hardwareStatus').textContent='Testando codificação real. Aguarde...';$('hardwareRows').replaceChildren();
 try{
  const data=await postJson('/hardware-test',{});
  $('hardwareStatus').textContent='Seleção automática: '+(data.recommended||'Nenhum encoder disponível')+' · '+(data.logical_cpus||'?')+' processadores lógicos';
  for(const row of data.encoders){const tr=document.createElement('tr');const detail=row.available?row.tests.map(t=>t.resolution+' — '+t.seconds+' s').join(' | '):row.reason;for(const val of [row.label+' ('+row.encoder+')',row.available?'Disponível':row.listed?'Teste falhou':'Não incluído',detail]){const cell=document.createElement('td');cell.textContent=val;tr.append(cell)}$('hardwareRows').append(tr)}
 }catch(e){$('hardwareStatus').textContent=String(e)}finally{btn.disabled=false}
};
$('reloadGallery').onclick=gallery;init().then(refresh);gallery();loadExports();loadStorage();setInterval(refresh,2000);setInterval(loadStorage,15000);</script></html>'''
def gallery_rows():
    rows=[]
    with database() as db:
        db.execute('CREATE TABLE IF NOT EXISTS reviews (id TEXT PRIMARY KEY, decision TEXT NOT NULL)')
        reviews=dict(db.execute('SELECT id,decision FROM reviews'))
    for p in sorted((WORK/'pipeline_runs').glob('*/pipeline_manifest.json'),reverse=True):
        try: report=json.loads(p.read_text(encoding='utf-8-sig'))
        except (OSError,ValueError): continue
        for f in report.get('final_manifests',[]):
            try:
                m=Path(f).resolve(); m.relative_to((WORK/'analysis').resolve())
                data=json.loads(m.read_text(encoding='utf-8-sig'))
                for v in data['videos']:
                    path=(m.parent/v['file']).resolve(); path.relative_to(m.parent)
                    if v['status']!='rendered' or path.suffix.lower()!='.mp4' or not path.is_file(): continue
                    key=hashlib.sha256(str(path).encode()).hexdigest()
                    rows.append(dict(id=key,path=str(path),file=path.name,title=v.get('title',path.stem),run=p.parent.name,review=reviews.get(key,'Pendente'),manifest=str(m),clip_id=v['clip_id']))
            except (OSError,ValueError,KeyError,TypeError): continue
    return rows

def read_json(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def write_json(p,d):
    t=p.with_suffix('.tmp'); t.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8'); t.replace(p)
def inside(p):
    p=Path(p).resolve(); p.relative_to((WORK/'analysis').resolve()); return p
# Exports are independent, immutable copies of approved final videos.
EXPORT_LOCK=threading.Lock()
PLATFORMS=('YouTube','TikTok','Instagram','Facebook')
PACKAGE_RE=r'\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_\d{6}__shorts_[a-f0-9]{8}'
VIDEO_ID_RE=r'[a-f0-9]{64}'

def publication_rows():
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS publications (
            video_id TEXT NOT NULL, platform TEXT NOT NULL, published_at TEXT NOT NULL,
            PRIMARY KEY(video_id,platform))""")
        rows={}
        for key,platform,stamp in db.execute('SELECT video_id,platform,published_at FROM publications ORDER BY platform'):
            rows.setdefault(key,{})[platform]=stamp
        return rows

def safe_export_path(folder,name):
    # No user-supplied relative paths or filenames are interpreted as paths.
    if not isinstance(name,str) or not name or name in ('.','..') or '/' in name or '\\' in name or ':' in name:
        raise ValueError('Nome de exportação inválido')
    folder=folder.resolve()
    p=(folder/name).resolve()
    if p.parent!=folder: raise ValueError('Arquivo fora da pasta de exportação')
    return p

def verified_export_folder(package):
    if not isinstance(package,str) or not re.fullmatch(PACKAGE_RE,package):
        raise ValueError('Lote inválido')
    folder=safe_export_path(WORK/'exports',package)
    if not folder.is_dir(): raise ValueError('Lote não encontrado')
    return folder

def export_history():
    posts=publication_rows()
    packages=[]
    root=WORK/'exports'
    for candidate in sorted(root.glob('*'),reverse=True):
        try:
            folder=verified_export_folder(candidate.name)
            manifest=safe_export_path(folder,'export_manifest.json')
            data=read_json(manifest)
            if data.get('package')!=folder.name: continue
            items=[]
            for item in data['items']:
                key=item['video_id']
                if not re.fullmatch(VIDEO_ID_RE,key): continue
                mp4=safe_export_path(folder,item['video_file'])
                txt=safe_export_path(folder,item['text_file'])
                video_ok=mp4.suffix.lower()=='.mp4' and mp4.is_file() and mp4.stat().st_size==item['size_bytes'] and item['size_bytes']>0
                text_ok=txt.suffix.lower()=='.txt' and txt.is_file()
                items.append(dict(item,video_available=video_ok,text_available=text_ok,available=video_ok and text_ok,
                    publications=posts.get(key,{})))
            packages.append(dict(package=folder.name,created_at=data['created_at'],items=items,
                count=len(items),size_bytes=sum(int(i['size_bytes']) for i in items if i['video_available'])))
        except (OSError,ValueError,TypeError,KeyError): continue
    return packages

def export_status(history=None):
    statuses={}
    posts=publication_rows()
    for key,platforms in posts.items():
        statuses[key]={'exported':False,'publications':platforms}
    for pkg in (export_history() if history is None else history):
        for item in pkg['items']:
            stat=statuses.setdefault(item['video_id'],{'exported':False,'publications':item['publications']})
            if item['available'] and not stat['exported']:
                stat.update(exported=True,package=pkg['package'])
    return statuses

def gallery_with_exports():
    status=export_status()
    return [dict(row,**status.get(row['id'],{'exported':False,'publications':{}})) for row in gallery_rows()]

def export_slug(text):
    text=unicodedata.normalize('NFKD',str(text)).encode('ascii','ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+','-',text).strip('-')[:54].rstrip('-') or 'short'

def export_metadata(row):
    # Prefer the existing creative plan (including revisions), never fabricate claims.
    title=str(row['title'])
    plan={}
    try:
        final=read_json(inside(row['manifest']))
        creative=read_json(inside(final['creative']))
        plan=next((p for p in creative['plans'] if p.get('clip_id')==row['clip_id']),{})
    except (OSError,ValueError,KeyError,TypeError): pass
    title=str(plan.get('title') or title)
    tags=plan.get('hashtags') or []
    if isinstance(tags,str): tags=tags.split()
    if not isinstance(tags,list): tags=[]
    tags=[str(t).strip() for t in tags if str(t).strip()]
    tags=['#'+t.lstrip('#') for t in tags if t.lstrip('#')]
    return {'title':title,'description':str(plan.get('description') or ''),
            'hook':str(plan.get('hook') or ''),'hashtags':list(dict.fromkeys(tags))}

def export_batch(ids):
    if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(not isinstance(i,str) or not re.fullmatch(VIDEO_ID_RE,i) for i in ids):
        raise ValueError('Selecione de 1 a 100 Shorts válidos')
    ids=list(dict.fromkeys(ids))
    if not EXPORT_LOCK.acquire(blocking=False): raise ValueError('Já existe uma exportação em andamento')
    stage=None
    try:
        rows={r['id']:r for r in gallery_rows()}
        previous=export_status()
        selected=[]
        for key in ids:
            row=rows.get(key)
            if not row or row['review']!='Aprovado':
                raise ValueError('Somente Shorts existentes e aprovados podem ser exportados. Atualize a galeria.')
            if previous.get(key,{}).get('exported'): raise ValueError('Um dos Shorts já foi exportado. Atualize a galeria.')
            source=inside(row['path'])
            if not source.is_file() or source.suffix.lower()!='.mp4' or source.stat().st_size<=0:
                raise ValueError('Vídeo de origem ausente ou vazio')
            selected.append((key,row,source,source.stat().st_size))
        root=WORK/'exports';root.mkdir(parents=True,exist_ok=True)
        if shutil.disk_usage(root).free<sum(s[3] for s in selected)+1024**2:
            raise ValueError('Espaço livre insuficiente para exportar')
        package=datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f')+'__shorts_'+uuid.uuid4().hex[:8]
        target=safe_export_path(root,package)
        stage=root/('.partial-'+uuid.uuid4().hex);stage.mkdir()
        items=[]
        for n,(key,row,source,size) in enumerate(selected,1):
            meta=export_metadata(row)
            stem=f'{n:03d}_{export_slug(meta["title"])}_{key[:8]}'
            dest=stage/(stem+'.mp4');side=stage/(stem+'.txt')
            shutil.copy2(source,dest)
            if dest.stat().st_size!=size or source.stat().st_size!=size:
                raise ValueError('O tamanho do vídeo mudou durante a exportação')
            side.write_text(f"TÍTULO\n{meta['title']}\n\nDESCRIÇÃO\n{meta['description']}\n\nHASHTAGS\n{' '.join(meta['hashtags'])}\n\nGANCHO\n{meta['hook']}\n",encoding='utf-8-sig')
            items.append(dict(video_id=key,source_run=row['run'],source_file=row['file'],clip_id=row['clip_id'],
                video_file=dest.name,text_file=side.name,size_bytes=size,**meta))
        manifest=dict(version='0.5',package=package,created_at=now(),items=items)
        write_json(stage/'export_manifest.json',manifest)
        # Serialize the final approval check with review updates. Do not block
        # queue processing during the file copies.
        with LOCK, database() as db:
            for key in ids:
                result=db.execute('SELECT decision FROM reviews WHERE id=?',(key,)).fetchone()
                if not result or result[0]!='Aprovado':
                    raise ValueError('Uma aprovação mudou durante a exportação; operação cancelada')
            if target.exists(): raise ValueError('Lote já existe')
            stage.rename(target)
        return manifest
    finally:
        if stage is not None and stage.exists(): shutil.rmtree(stage,ignore_errors=True)
        EXPORT_LOCK.release()

def set_publication(key,platform,published):
    if not isinstance(key,str) or not re.fullmatch(VIDEO_ID_RE,key) or platform not in PLATFORMS or type(published) is not bool:
        raise ValueError('Registro de publicação inválido')
    if not any(item['video_id']==key for pkg in export_history() for item in pkg['items']):
        raise ValueError('Short não encontrado no histórico de exportações')
    with LOCK,database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS publications (
            video_id TEXT NOT NULL, platform TEXT NOT NULL, published_at TEXT NOT NULL,
            PRIMARY KEY(video_id,platform))""")
        if published:
            db.execute('INSERT OR IGNORE INTO publications VALUES (?,?,?)',(key,platform,now()))
        else: db.execute('DELETE FROM publications WHERE video_id=? AND platform=?',(key,platform))

def export_download_path(package,key,kind):
    folder=verified_export_folder(package)
    data=read_json(safe_export_path(folder,'export_manifest.json'))
    if data.get('package')!=package: raise ValueError('Manifesto inválido')
    if kind=='manifest': return safe_export_path(folder,'export_manifest.json')
    if kind not in ('video','text') or not isinstance(key,str) or not re.fullmatch(VIDEO_ID_RE,key): raise ValueError('Download inválido')
    item=next((i for i in data['items'] if i['video_id']==key),None)
    if not item: raise ValueError('Short não encontrado')
    p=safe_export_path(folder,item['video_file' if kind=='video' else 'text_file'])
    if p.suffix.lower()!=('.mp4' if kind=='video' else '.txt') or not p.is_file(): raise ValueError('Arquivo indisponível')
    if kind=='video' and (p.stat().st_size!=item['size_bytes'] or item['size_bytes']<=0): raise ValueError('Arquivo incompleto')
    return p


# Archive is logical: no source is moved or deleted. Cleanup removes only
# reproducible review images and vertical edits, after a conservative hold.
CLEANUP_DAYS=11
CLEANUP_INTERVAL=300
def storage_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS gameplay_inventory (
        video TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
        archived_at TEXT, pinned INTEGER NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT '')""")
    db.execute("CREATE TABLE IF NOT EXISTS storage_settings (key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    db.execute("INSERT OR IGNORE INTO storage_settings VALUES ('auto_cleanup','0')")
    db.execute("""CREATE TABLE IF NOT EXISTS cleanup_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT NOT NULL, video TEXT NOT NULL,
        files INTEGER NOT NULL, bytes INTEGER NOT NULL, errors TEXT NOT NULL)""")

def sync_inventory(db):
    storage_tables(db)
    files={}
    for p in inventory():
        try:
            if p.is_symlink() or not p.is_file(): continue
            st=p.stat()
            files[p.name]=p
            db.execute("""INSERT INTO gameplay_inventory(video,size,mtime_ns) VALUES (?,?,?)
                ON CONFLICT(video) DO UPDATE SET size=excluded.size,mtime_ns=excluded.mtime_ns,
                archived_at=CASE WHEN size!=excluded.size OR mtime_ns!=excluded.mtime_ns THEN NULL ELSE archived_at END,
                pinned=CASE WHEN size!=excluded.size OR mtime_ns!=excluded.mtime_ns THEN 0 ELSE pinned END,
                reason=CASE WHEN size!=excluded.size OR mtime_ns!=excluded.mtime_ns THEN '' ELSE reason END""",
                (p.name,st.st_size,st.st_mtime_ns))
        except OSError: continue
    return files

def active_catalog():
    # Do not move archives back to disk; simply filter the selector.
    with LOCK,database() as db:
        files=sync_inventory(db)
        active={r[0] for r in db.execute('SELECT video FROM gameplay_inventory WHERE archived_at IS NULL')}
    return [{'name':p.name,'analyses':[m.parent.name for m in sorted((WORK/'analysis'/p.stem).glob('*/analysis_manifest.json'),reverse=True)]}
            for name,p in files.items() if name in active]

def collect_project_context():
    gallery=gallery_with_exports()
    rows={}
    id_run={}
    for r in gallery:
        rows.setdefault(r['run'],[]).append(r);id_run[r['id']]=r['run']
    runs={}
    for p in (WORK/'pipeline_runs').glob('*/pipeline_manifest.json'):
        try:
            d=read_json(p)
            if not isinstance(d,dict):continue
            runs[p.parent.name]=(p,d)
        except (OSError,ValueError,TypeError):continue
    return rows,id_run,runs

def project_runs(video,context):
    rows,id_run,runs=context
    # First match direct productions; follow revision parent IDs recursively.
    owned={k for k,(p,d) in runs.items() if not d.get('parent_video') and isinstance(d.get('video'),str) and Path(d['video']).name.casefold()==video.name.casefold()}
    while True:
        more={k for k,(p,d) in runs.items() if id_run.get(d.get('parent_video')) in owned}
        if more<=owned:break
        owned|=more
    return [(k,*runs[k]) for k in sorted(owned)]

def generated_cleanup_files(video,owned,context):
    """Allowlist exact manifest-declared cache files only. No recursive deletes."""
    base=(WORK/'analysis'/video.stem).resolve()
    root=(WORK/'analysis').resolve()
    if base.parent!=root or not base.is_dir() or (WORK/'analysis'/video.stem).is_symlink():return []
    paths={}
    def under(p):
        p=Path(p)
        if p.is_symlink():raise ValueError('Link não permitido')
        p=p.resolve();p.relative_to(base);return p
    def collect(p,kind):
        try:
            p=under(p)
            if not p.is_file():return
            if kind=='image' and not re.fullmatch(r'(frame_\d+|contact_sheet)\.jpg',p.name,re.I):return
            if kind=='edit' and (p.suffix.lower()!='.mp4' or 'edicoes' not in p.relative_to(base).parts or 'finalizados' in p.relative_to(base).parts):return
            paths[p]=p.stat().st_size
        except (OSError,ValueError,TypeError):pass
    for key,report_path_,report in owned:
        # Only runs with recorded input association and completed stages are
        # considered. Revision paths must be inside the same analysis tree.
        try:
            if report.get('analysis_manifest'):
                manifest=under(report['analysis_manifest'])
                if manifest.name=='analysis_manifest.json':
                    d=read_json(manifest)
                    if Path(d['video']).resolve()==video.resolve():
                        for f in d.get('frames',[]):collect(manifest.parent/f,'image')
                        for c in d.get('candidates',[]):
                            for f in c.get('frames',[]):collect(manifest.parent/(f['file'] if isinstance(f,dict) else f),'image')
                            if c.get('contact_sheet'):collect(manifest.parent/c['contact_sheet'],'image')
                        collect(manifest.parent/'contact_sheet.jpg','image')
        except (OSError,ValueError,KeyError,TypeError):pass
        for f in report.get('final_manifests',[]):
            try:
                final=under(f)
                d=read_json(final)
                # Edits listed by an actual final manifest; keep original clip
                # and final videos for future revisions and gallery playback.
                edits=under(d['edits'])
                if edits.name!='edits_manifest.json':continue
                e=read_json(edits)
                for edit in e['edits']:
                    if edit.get('status')=='rendered':
                        p=under(edits.parent/edit['file'])
                        if p.parent==edits.parent.resolve():collect(p,'edit')
            except (OSError,ValueError,KeyError,TypeError):pass
    # Never target a registered final even if an edit manifest is malformed.
    final_paths={Path(r['path']).resolve() for rs in context[0].values() for r in rs}
    return [(p,n) for p,n in sorted(paths.items()) if p not in final_paths]

def project_state(video,context,pending_names):
    rows,id_run,runs=context
    owned=project_runs(video,context)
    outputs={r['id']:r for k,_,_ in owned for r in rows.get(k,[])}
    approved=[r for r in outputs.values() if r['review']=='Aprovado']
    unresolved=sum(r['review'] not in ('Aprovado','Rejeitado') for r in outputs.values())
    incomplete=False; exact=True; activity=[]
    for key,p,d in owned:
        try:activity.append(p.stat().st_mtime)
        except OSError:incomplete=True
        if not d.get('parent_video'):
            try:
                if Path(d['video']).resolve()!=video.resolve():exact=False
            except (ValueError,OSError,TypeError):exact=False
        if d.get('status')=='running':incomplete=True
        # A missing final file or malformed output cannot count as reviewed.
        if d.get('status')=='completed' and not d.get('final_manifests'):incomplete=True
        for f in d.get('final_manifests',[]):
            try:
                m=inside(f);data=read_json(m)
                for result in data['videos']:
                    if result.get('status')=='rendered':
                        path=(m.parent/result['file']).resolve()
                        if not path.is_file() or hashlib.sha256(str(path).encode()).hexdigest() not in outputs:incomplete=True
            except (OSError,ValueError,KeyError,TypeError):incomplete=True
    queued=video.name.casefold() in pending_names
    complete=bool(approved and any(d.get('status')=='completed' for _,_,d in owned) and not unresolved and not incomplete and all(r.get('exported') for r in approved) and not queued)
    if queued:reason='Produção pendente ou ativa'
    elif incomplete:reason='Produção incompleta ou arquivo ausente'
    elif not owned:reason='Ainda não analisada'
    elif not approved:reason='Nenhum Short aprovado'
    elif unresolved:reason=f'{unresolved} Short(s) aguardando revisão'
    elif not all(r.get('exported') for r in approved):reason='Shorts aprovados aguardando exportação'
    elif not complete:reason='Aguardando conclusão da produção'
    else:reason='Revisada e exportada'
    all_posted=bool(approved) and all(r.get('publications') for r in approved)
    for r in approved:
        for stamp in r.get('publications',{}).values():
            try: activity.append(datetime.fromisoformat(stamp).timestamp())
            except (ValueError,TypeError,OSError):all_posted=False
    last=max(activity,default=video.stat().st_mtime)
    age_days=max(0,(time.time()-last)/86400)
    clean=complete and exact and all_posted and age_days>=CLEANUP_DAYS
    cleanup_reason=('Elegível' if clean else reason if not complete else 'Caminho de origem antigo ou diferente' if not exact else 'Aguardando registro de publicação' if not all_posted else f'Prazo: {CLEANUP_DAYS} dias após a última produção ou postagem')
    return dict(name=video.name,shorts=len(outputs),approved=len(approved),pending=unresolved,complete=complete,queued=queued,reason=reason,
                clean=clean,cleanup_reason=cleanup_reason,age_days=round(age_days,1)),owned

def storage_snapshot(auto_archive=True,include_files=False):
    # Collect all rows before the write transaction, preventing nested DB locks.
    context=collect_project_context()
    with LOCK,queue_db() as db:
        files=sync_inventory(db)
        records={r['video']:dict(r) for r in db.execute('SELECT * FROM gameplay_inventory')}
        pending={r[0].casefold() for r in db.execute("SELECT video FROM production_queue WHERE status IN ('queued','running','cancelling')")}
        result=[]
        for name,p in files.items():
            try:state,owned=project_state(p,context,pending)
            except (OSError,ValueError,TypeError,KeyError):continue
            record=records[name]
            if auto_archive and job['status'] not in BUSY and state['complete'] and not record['pinned'] and not record['archived_at']:
                record['archived_at']=now();record['reason']='Automático: revisada e exportada'
                db.execute('UPDATE gameplay_inventory SET archived_at=?,reason=? WHERE video=?',(record['archived_at'],record['reason'],name))
            # A reverted approval or deleted export reopens automatic archives.
            elif record['archived_at'] and record['reason'].startswith('Automático') and not state['complete']:
                record['archived_at']=None;record['reason']=''
                db.execute("UPDATE gameplay_inventory SET archived_at=NULL,reason='' WHERE video=?",(name,))
            state.update(archived=bool(record['archived_at']),archived_at=record['archived_at'],pinned=bool(record['pinned']),archive_reason=record['reason'],size_bytes=record['size'])
            targets=generated_cleanup_files(p,owned,context) if state['clean'] and state['archived'] else []
            state['cleanup_files']=len(targets);state['cleanup_bytes']=sum(n for _,n in targets)
            if include_files:state['targets']=targets
            result.append(state)
        setting=db.execute("SELECT value FROM storage_settings WHERE key='auto_cleanup'").fetchone()[0]=='1'
        history=[dict(r) for r in db.execute('SELECT * FROM cleanup_history ORDER BY id DESC LIMIT 50')]
    disk=shutil.disk_usage(WORK)
    return {'projects':result,'auto_cleanup':setting,'retention_days':CLEANUP_DAYS,'history':history,'free_bytes':disk.free,'total_bytes':disk.total}

def change_archive(name,action):
    with LOCK,queue_db() as db:
        files=sync_inventory(db)
        if not isinstance(name,str) or name not in files:raise ValueError('Gameplay não encontrada')
        busy=db.execute("SELECT 1 FROM production_queue WHERE video=? AND status IN ('queued','running','cancelling')",(name,)).fetchone()
        if action=='archive':
            if busy or job['status'] in BUSY:raise ValueError('Aguarde a produção ativa ou pendente')
            db.execute("UPDATE gameplay_inventory SET archived_at=?,pinned=0,reason='Manual' WHERE video=?",(now(),name))
        elif action=='restore':
            db.execute("UPDATE gameplay_inventory SET archived_at=NULL,pinned=1,reason='' WHERE video=?",(name,))
        elif action=='automatic':
            db.execute("UPDATE gameplay_inventory SET pinned=0,reason='',archived_at=NULL WHERE video=?",(name,))
        else:raise ValueError('Ação inválida')

def set_auto_cleanup(enabled):
    if type(enabled) is not bool:raise ValueError('Configuração inválida')
    with LOCK,database() as db:
        storage_tables(db);db.execute("UPDATE storage_settings SET value=? WHERE key='auto_cleanup'",('1' if enabled else '0',))

def cleanup_eligible(automatic=False):
    if not EXPORT_LOCK.acquire(blocking=False):raise ValueError('Aguarde a exportação')
    try:
        # Snapshot calculates manifest-declared paths, but revalidate approvals,
        # publication and queue synchronously before each deletion pass.
        snapshot=storage_snapshot(include_files=True)
        if automatic and not snapshot['auto_cleanup']:return {'files':0,'bytes':0,'errors':[]}
        total=0;count=0;errors=[]
        # Keep scheduling and manual reediting blocked during unlink operations.
        with LOCK:
            if job['status'] in BUSY:raise ValueError('Aguarde a produção ativa')
            context=collect_project_context()
            with queue_db() as db:
                storage_tables(db)
                if automatic and db.execute("SELECT value FROM storage_settings WHERE key='auto_cleanup'").fetchone()[0]!='1':return {'files':0,'bytes':0,'errors':[]}
                pending={r[0].casefold() for r in db.execute("SELECT video FROM production_queue WHERE status IN ('queued','running','cancelling')")}
                files=sync_inventory(db)
                for row in snapshot['projects']:
                    name=row['name']
                    if not row['targets'] or name not in files:continue
                    archived=db.execute('SELECT archived_at FROM gameplay_inventory WHERE video=?',(name,)).fetchone()
                    if not archived or not archived[0]:continue
                    st,owned=project_state(files[name],context,pending)
                    if not st['clean']:continue
                    targets=generated_cleanup_files(files[name],owned,context)
                    old_targets=dict(row['targets']);n=0;freed=0;local_errors=[]
                    for path,size in targets:
                        if old_targets.get(path)!=size:continue
                        try:
                            if not path.is_file() or path.is_symlink() or path.stat().st_size!=size:continue
                            path.unlink();n+=1;freed+=size
                        except OSError as e:local_errors.append(f'{path.name}: {e}')
                    db.execute('INSERT INTO cleanup_history(created,video,files,bytes,errors) VALUES (?,?,?,?,?)',(now(),name,n,freed,json.dumps(local_errors,ensure_ascii=False)))
                    count+=n;total+=freed;errors.extend(local_errors)
        return {'files':count,'bytes':total,'errors':errors}
    finally:EXPORT_LOCK.release()

def storage_loop():
    while not STOP.is_set():
        try:
            snapshot=storage_snapshot()
            if snapshot['auto_cleanup'] and any(p['cleanup_files'] for p in snapshot['projects']):
                cleanup_eligible(automatic=True)
        except Exception as e:print('Armazenamento:',e,flush=True)
        STOP.wait(CLEANUP_INTERVAL)

def edit_context(key):
    row=next((r for r in gallery_rows() if r['id']==key),None)
    if not row: raise ValueError('Vídeo não encontrado')
    final=read_json(inside(row['manifest'])); creative=read_json(inside(final['creative'])); cm=inside(creative['source_manifest']); clips=read_json(cm)
    plan=next(p for p in creative['plans'] if p['clip_id']==row['clip_id']); clip=next(c for c in clips['clips'] if c['id']==row['clip_id']); source=inside(cm.parent/clip['file'])
    if not source.is_file(): raise ValueError('Recorte original ausente')
    return row,plan,clip,source,final

def revision_duration(source,clip):
    """Use the video track duration rather than a rounded analysis timestamp."""
    try:
        result=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=duration:format=duration','-of','json',str(source)],capture_output=True,text=True,timeout=20,check=True)
        info=json.loads(result.stdout)
        if not info.get('streams'): raise ValueError('Recorte sem faixa de vídeo.')
        candidates=[info['streams'][0].get('duration'),info.get('format',{}).get('duration'),clip.get('duration_seconds')]
        for value in candidates:
            try:
                duration=float(value)
                if math.isfinite(duration) and duration>0: return duration
            except (TypeError,ValueError): continue
    except (OSError,subprocess.SubprocessError,ValueError,KeyError) as exc:
        raise ValueError('Não foi possível medir a duração do recorte original: '+str(exc)) from exc
    raise ValueError('Duração do recorte original indisponível.')

def seconds_label(value):
    return f'{value:.3f}'.rstrip('0').rstrip('.').replace('.',',')

def revision_interval(data,duration):
    if not math.isfinite(duration) or duration<=0: raise ValueError('Duração do recorte indisponível.')
    mode=data.get('trim_mode','custom')
    if mode=='keep': return 0.0,duration
    if mode!='custom': raise ValueError('Modo de recorte inválido.')
    try: a,b=float(data['start']),float(data['end'])
    except (TypeError,ValueError,KeyError) as exc: raise ValueError('Informe o início e o final em segundos.') from exc
    if not (math.isfinite(a) and math.isfinite(b)): raise ValueError('Informe tempos válidos em segundos.')
    if a<0 or a>=duration: raise ValueError(f'O início deve ficar entre 0 e {seconds_label(duration)} s (antes do final).')
    if b>duration:
        # An end displayed by a player (20 s) or rounded to a decimal
        # (19.9 s) may slightly exceed the exact media duration.
        rounded=any(abs(b-math.floor(duration*scale+0.5+1e-9)/scale)<1e-8 for scale in (1,10,100,1000))
        if b-duration<=0.5+1e-8 and rounded: b=duration
        else: raise ValueError(f'O final ultrapassa a duração de {seconds_label(duration)} s. Use “Usar final do vídeo”.')
    if b<=a: raise ValueError('O final deve ser maior que o início.')
    if b-a<1-1e-8: raise ValueError('Deixe pelo menos 1 segundo entre início e final.')
    return a,b

def revision_worker(row,plan,clip,source,d,a,b):
    stamp=datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__revisao_v0.7.1'); out=source.parent/'revisoes'/stamp; run=WORK/'pipeline_runs'/stamp
    report=dict(version='0.7.1',encoder_preference=d.get('encoder','auto'),video=row['file'],status='running',final_manifests=[],parent_video=row['id'],settings=d)
    def execute(args,expected=None):
        found=None
        with subprocess.Popen(args,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',env={**os.environ,'PYTHONIOENCODING':'utf-8'}) as proc:
            for line in proc.stdout:
                with LOCK: job['log']=(job['log']+line)[-30000:]
                if line.startswith('Relatorio:'): found=Path(line.split(':',1)[1].strip()).resolve()
            code=proc.wait()
            if code: raise subprocess.CalledProcessError(code,args)
        if expected and (not found or found.name!=expected or not found.is_file()): raise RuntimeError('Relatório ausente: '+expected)
        return found
    try:
        out.mkdir(parents=True); run.mkdir(parents=True); write_json(run/'pipeline_manifest.json',report)
        def render_log(message):
            with LOCK: job['log']=(job['log']+message+'\n')[-30000:]
        dest=out/'recorte.mp4'; temp=out/'recorte.partial.mp4'
        if d.get('trim_mode')=='keep':
            render_log('Recorte preservado: copiando o vídeo de origem sem recodificar.')
            try:
                shutil.copyfile(source,temp)
                temp.replace(dest)
            except BaseException:
                temp.unlink(missing_ok=True)
                raise
            encoding={'selected':'copy','requested':d.get('encoder','auto'),'fallback':False}
        else:
            enc=EncoderSession(d.get('encoder','auto'),log=render_log)
            encoding=enc.render(['ffmpeg','-hide_banner','-loglevel','error','-stats','-nostdin','-ss',str(a),'-i',str(source),'-t',str(b-a),'-map','0:v:0','-map','0:a:0?','-c:a','aac','-movflags','+faststart',str(temp)],quality=18,runner=lambda cmd,cwd=None:execute(cmd))
            temp.replace(dest)
        start=float(clip['start_seconds'])+a; c=dict(clip,encoding=encoding,file=dest.name,start_seconds=start,end_seconds=start+b-a,duration_seconds=b-a,events=[e for e in clip.get('events',[]) if start<=e['timestamp_seconds']<start+b-a],status='rendered'); cm=out/'clips_manifest.json'; write_json(cm,{'clips':[c]})
        p=dict(plan,title=d['title'],hook=d['hook'],description=d['title']+' — trecho de gameplay de Fortnite.',layout=d['layout'],source_file=dest.name,duration_seconds=b-a,events=[dict(type=e['event_type'],seconds=e['timestamp_seconds']-start) for e in c['events']]); p['visual_style']={k:d[k] for k in ('accent','text_color','background','font_size','font','top','bottom') if k in d}; cr=out/'creative_manifest.json'; write_json(cr,{'source_manifest':str(cm),'plans':[p]})
        edits=execute([sys.executable,'-u',str(ROOT/'auto_editor_v1_2.py'),'--encoder',d.get('encoder','auto'),'--manifest',str(cm),'--layout',d['layout']],'edits_manifest.json')
        final=execute([sys.executable,'-u',str(ROOT/'final_composer_v1_3.py'),'--encoder',d.get('encoder','auto'),'--creative',str(cr),'--edits',str(edits),'--mode',d['mode'],'--layout',d['layout']],'final_manifest.json'); report['final_manifests']=[str(final)]; report['status']='completed'
    except Exception as e:
        report.update(status='failed',error=str(e))
        with LOCK: job['log']+='\n'+str(e)
    finally:
        if run.is_dir(): write_json(run/'pipeline_manifest.json',report)
        with LOCK: job['status']=report['status']

def validate_style(d):
    style={k:d[k] for k in ('accent','text_color','background','font_size')}
    for k in ('accent','text_color','background'):
        if not re.fullmatch(r'#[0-9a-fA-F]{6}',style[k]): raise ValueError('Cor inválida')
    style['font_size']=int(style['font_size'])
    if not 24<=style['font_size']<=76: raise ValueError('Tamanho inválido')
    for k,exts in [('font',('.ttf','.otf')),('top',('.png','.jpg','.jpeg')),('bottom',('.png','.jpg','.jpeg'))]:
        if d.get(k):
            name=d[k]
            if not re.fullmatch(r'[a-f0-9]{32}\.[a-z]+',name) or Path(name).suffix not in exts or not (WORK/'visual_assets'/name).is_file(): raise ValueError('Asset inválido')
            style[k]=name
    return style

def presets():
    with database() as db:
        db.execute('CREATE TABLE IF NOT EXISTS presets (name TEXT PRIMARY KEY, data TEXT NOT NULL)')
        return [dict(name=n,**json.loads(d)) for n,d in db.execute('SELECT name,data FROM presets ORDER BY name')]

class Handler(BaseHTTPRequestHandler):
    def send(self,data,code=200,kind='application/json'):
        b=(json.dumps(data,ensure_ascii=False) if kind=='application/json' else data).encode();self.send_response(code);self.send_header('Content-Type',kind+'; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def do_GET(self):
        if self.path=='/presets': return self.send(presets())
        if urlsplit(self.path).path=='/visual-asset': return self.visual_asset()
        if urlsplit(self.path).path=='/edit-info': return self.edit_info()
        if self.path=='/gallery': self.send([{k:v for k,v in r.items() if k not in ('path','manifest')} for r in gallery_with_exports()])
        elif self.path=='/exports': self.send({'packages':export_history(),'platforms':PLATFORMS,'folder':str(WORK/'exports')})
        elif urlsplit(self.path).path=='/export-download': self.export_download()
        elif urlsplit(self.path).path=='/media': self.media()
        elif self.path=='/': self.send(PAGE.replace('TOKEN_VALUE',TOKEN),kind='text/html')
        elif self.path=='/catalog': self.send(active_catalog())
        elif self.path=='/storage': self.send(storage_snapshot())
        elif self.path=='/state':
            snapshot,rows,is_paused=queue_snapshot()
            self.send({'job':snapshot,'reports':reports(),'queue':rows,'queue_paused':is_paused})
        elif urlsplit(self.path).path=='/queue-log':
            try:
                task_id=int(parse_qs(urlsplit(self.path).query)['id'][0])
                with LOCK, queue_db() as db:
                    row=db.execute('SELECT log FROM production_queue WHERE id=?',(task_id,)).fetchone()
                    log=job['log'] if ACTIVE and ACTIVE['id']==task_id else row['log'] if row else None
                if log is None: return self.send({'message':'Tarefa não encontrada'},404)
                return self.send({'log':log})
            except (KeyError,ValueError): return self.send({'message':'Identificador inválido'},400)
        else: self.send({},404)
    def do_POST(self):
        if self.headers.get('X-Token')!=TOKEN: return self.send({'message':'Não autorizado'},403)
        if self.path in ('/export','/publication','/open-export','/archive','/storage-setting','/cleanup'):
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<20000: raise ValueError('Pedido inválido')
                data=json.loads(self.rfile.read(n).decode('utf-8'))
                if not isinstance(data,dict): raise ValueError('Pedido inválido')
                if self.path=='/archive':
                    change_archive(data.get('video'),data.get('action'))
                    return self.send({'message':'Biblioteca atualizada.'})
                if self.path=='/storage-setting':
                    set_auto_cleanup(data.get('enabled'))
                    return self.send({'message':'Configuração salva.'})
                if self.path=='/cleanup':
                    if data.get('confirm') is not True:raise ValueError('Confirmação necessária')
                    result=cleanup_eligible()
                    return self.send(dict(result,message=f"{result['files']} arquivo(s) removido(s)."))
                if self.path=='/export':
                    result=export_batch(data.get('ids'))
                    return self.send({'message':f"{len(result['items'])} Short(s) exportado(s).",'package':result['package']})
                if self.path=='/publication':
                    set_publication(data.get('id'),data.get('platform'),data.get('published'))
                    return self.send({'message':'Registro de publicação atualizado.'})
                folder=verified_export_folder(data.get('package'))
                if os.name!='nt': raise ValueError('Abra a pasta pelo gerenciador de arquivos do sistema.')
                os.startfile(str(folder))
                return self.send({'message':'Pasta aberta.'})
            except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as e:
                return self.send({'message':str(e)},409)
        if self.path=='/hardware-test':
            return self.hardware_test()
        if self.path=='/queue-action':
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<4096: raise ValueError('Pedido inválido')
                d=parse_qs(self.rfile.read(n).decode())
                action=d['action'][0]; task_id=int(d['id'][0]) if 'id' in d else None
                if action not in ('pause','resume','prioritize','cancel','retry'): raise ValueError('Ação inválida')
                return self.send({'message':queue_control(action,task_id)})
            except (KeyError,ValueError,OSError,sqlite3.Error) as e:
                return self.send({'message':str(e)},409)
        if self.path=='/preset-save': return self.preset_save()
        if self.path=='/asset': return self.asset()
        if self.path=='/reedit': return self.reedit()
        if self.path=='/upload': return self.upload()
        if self.path=='/review': return self.review()
        if self.path!='/start': return self.send({},404)
        try:
            n=int(self.headers.get('Content-Length','0')); assert 0<n<10000
            d=parse_qs(self.rfile.read(n).decode()); get=lambda k:d[k][0]
            v=next(v for v in inventory() if v.name==get('video')); source=get('source'); count=int(get('count')); assert 1<=count<=20
            args=['--video',str(v)]
            if source!='new':
                p=next(p for p in (WORK/'analysis'/v.stem).glob('*/analysis_manifest.json') if p.parent.name==source); args=['--manifest',str(p)]
            for k,allowed in [('mode',('editorial','gameplay','narrado')),('quality',('balanced','strict','legacy')),('layout',('auto','central','blur','hibrido'))]:
                value=get(k); assert value in allowed; args.extend(['--'+k,value])
            if d.get('preset'):
                preset=next(x for x in presets() if x['name']==get('preset')); style=validate_style(preset['style']); args+=['--visual-style',json.dumps(style),'--layout',preset['layout']]
            args+=['--encoder',validate_mode(d.get('encoder',['auto'])[0])]
            args+=['--max-clips',str(count)]+([] if 'combat' in d else ['--no-combat'])+([] if 'zoom' in d else ['--static'])
        except (ValueError,KeyError,StopIteration,AssertionError): return self.send({'message':'Configuração inválida'},400)
        task_id=enqueue(v.name,d.get('preset',[''])[0],args)
        self.send({'message':f'Produção #{task_id} adicionada à fila'})
    def hardware_test(self):
        global HARDWARE_TEST
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<4096: raise ValueError('Pedido inválido')
            self.rfile.read(n)
            with LOCK:
                if HARDWARE_TEST or job['status'] in BUSY:
                    return self.send({'message':'Aguarde a operação ativa terminar.'},409)
                HARDWARE_TEST=True
            try:
                result=diagnose()
                return self.send(result)
            finally:
                with LOCK: HARDWARE_TEST=False
        except (ValueError,OSError,subprocess.SubprocessError) as e:
            return self.send({'message':str(e)},400)
    def preset_save(self):
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<10000: raise ValueError('Pedido inválido')
            d={k:v[0] for k,v in parse_qs(self.rfile.read(n).decode()).items()}; name=d['preset_name'].strip()
            if not 0<len(name)<=60 or d['layout'] not in ('central','blur','hibrido'): raise ValueError('Nome ou layout inválido')
            data=dict(layout=d['layout'],style=validate_style(d))
            presets()
            with database() as db:
                db.execute('INSERT OR REPLACE INTO presets VALUES (?,?)',(name,json.dumps(data)))
            self.send({'message':'Preset salvo'})
        except Exception as e: self.send({'message':str(e)},400)
    def visual_asset(self):
        try:
            name=parse_qs(urlsplit(self.path).query)['name'][0]
            if not re.fullmatch(r'[a-f0-9]{32}\.(png|jpg|jpeg|ttf|otf)',name): raise ValueError()
            path=WORK/'visual_assets'/name; data=path.read_bytes()
            kind={'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.ttf':'font/ttf','.otf':'font/otf'}[path.suffix]
            self.send_response(200); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
        except (ValueError,KeyError,OSError): self.send({},404)
    def edit_info(self):
        try:
            key=parse_qs(urlsplit(self.path).query)['id'][0]
            row,plan,clip,source,final=edit_context(key)
            self.send(dict(duration=revision_duration(source,clip),title=plan['title'],hook=plan['hook'],layout=next(v['layout'] for v in final['videos'] if v['clip_id']==row['clip_id']),mode=final['mode']))
        except Exception as e: self.send({'message':str(e)},400)
    def asset(self):
        dest=None
        try:
            ext=Path(unquote(self.headers.get('X-Filename',''))).suffix.lower(); n=int(self.headers.get('Content-Length','0'))
            if ext not in ('.ttf','.otf','.png','.jpg','.jpeg') or not 0<n<=20*1024**2: raise ValueError('Arquivo inválido ou maior que 20 MiB')
            folder=WORK/'visual_assets'; folder.mkdir(parents=True,exist_ok=True); dest=folder/(uuid.uuid4().hex+ext)
            data=self.rfile.read(n)
            if len(data)!=n: raise ValueError('Upload incompleto')
            dest.write_bytes(data)
            if ext in ('.ttf','.otf'):
                if data[:4] not in (b'\x00\x01\x00\x00',b'OTTO'): raise ValueError('Fonte inválida')
            else:
                subprocess.run(['ffmpeg','-v','error','-i',str(dest),'-frames:v','1','-f','null','-'],check=True,timeout=30)
            self.send({'asset':dest.name})
        except Exception as e:
            if dest: dest.unlink(missing_ok=True)
            self.send({'message':str(e)},400)
    def reedit(self):
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<10000: raise ValueError('Pedido inválido')
            d={k:v[0] for k,v in parse_qs(self.rfile.read(n).decode()).items()}
            row,plan,clip,source,final=edit_context(d['id'])
            d['encoder']=validate_mode(d.get('encoder','auto'))
            duration=revision_duration(source,clip)
            a,b=revision_interval(d,duration)
            d['trim_mode']='keep' if a==0 and b==duration else 'custom'
            d['start']=a;d['end']=b;d['source_duration']=duration
            if d['layout'] not in ('central','blur','hibrido') or d['mode'] not in ('editorial','gameplay') or not 0<len(d['title'])<=120 or not 0<len(d['hook'])<=100: raise ValueError('Configuração inválida')
            for k in ('accent','text_color','background'):
                if not re.fullmatch(r'#[0-9a-fA-F]{6}',d[k]): raise ValueError('Cor inválida')
            if not 24<=int(d['font_size'])<=76: raise ValueError('Tamanho inválido')
            for k,exts in [('font',('.ttf','.otf')),('top',('.png','.jpg','.jpeg')),('bottom',('.png','.jpg','.jpeg'))]:
                if k in d:
                    name=d[k]
                    if not re.fullmatch(r'[a-f0-9]{32}\.[a-z]+',name) or Path(name).suffix not in exts or not (WORK/'visual_assets'/name).is_file(): raise ValueError('Asset inválido')
            with LOCK:
                if HARDWARE_TEST or job['status'] in BUSY: return self.send({'message':'Já existe uma operação ativa'},409)
                job.update(status='running',log=''); threading.Thread(target=revision_worker,args=(row,plan,clip,source,d,a,b),daemon=True).start()
            self.send({'message':'Reedição iniciada. Acompanhe em Execução e atualize a galeria ao concluir.'})
        except Exception as e: self.send({'message':str(e)},400)
    def review(self):
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<4096: raise ValueError()
            d=parse_qs(self.rfile.read(n).decode()); key=d['id'][0]; decision=d['decision'][0]
            if decision not in ('Aprovado','Rejeitado','Pendente') or not any(r['id']==key for r in gallery_rows()): raise ValueError()
            with LOCK, database() as db:
                db.execute('INSERT OR REPLACE INTO reviews VALUES (?,?)',(key,decision))
            self.send({'message':'Avaliação salva'})
        except (ValueError,KeyError,OSError,sqlite3.Error): self.send({'message':'Avaliação inválida'},400)
    def upload(self):
        temp=None
        try:
            name=unquote(self.headers.get('X-Filename','')); n=int(self.headers.get('Content-Length','0'))
            if not name or re.search(r'[\\/:*?"<>|\x00-\x1f]',name) or not name.lower().endswith('.mp4') or not 0<n<=100*1024**3: raise ValueError('Arquivo MP4 inválido ou maior que 100 GiB')
            folder=WORK/'input'/'gameplays'; folder.mkdir(parents=True,exist_ok=True)
            if shutil.disk_usage(folder).free<n+1024**3: raise ValueError('Espaço livre insuficiente')
            temp=folder/('.upload-'+uuid.uuid4().hex+'.part'); self.connection.settimeout(120)
            with temp.open('xb') as f:
                remaining=n
                while remaining:
                    chunk=self.rfile.read(min(1024**2,remaining))
                    if not chunk: raise ValueError('Upload incompleto')
                    f.write(chunk); remaining-=len(chunk)
            probe=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=codec_type','-of','json',str(temp)],capture_output=True,text=True,timeout=60,check=True)
            if not json.loads(probe.stdout).get('streams'): raise ValueError('Vídeo inválido')
            with LOCK:
                dest=folder/name
                if dest.exists(): dest=folder/(Path(name).stem+'__'+uuid.uuid4().hex[:8]+'.mp4')
                temp.rename(dest)
            self.send({'message':'Importado: '+dest.name})
        except (ValueError,OSError,subprocess.SubprocessError) as e: self.send({'message':str(e)},400)
        finally:
            if temp: temp.unlink(missing_ok=True)
    def export_download(self):
        try:
            q=parse_qs(urlsplit(self.path).query)
            p=export_download_path(q['package'][0],q.get('id',[''])[0],q['kind'][0])
            with p.open('rb') as f:
                size=os.fstat(f.fileno()).st_size
                # Filenames are generated as ASCII; don't accept header-control characters.
                if not re.fullmatch(r'[a-zA-Z0-9_.-]+',p.name): raise ValueError('Nome inválido')
                mime={'.mp4':'video/mp4','.txt':'text/plain; charset=utf-8','.json':'application/json'}[p.suffix.lower()]
                self.send_response(200)
                self.send_header('Content-Type',mime); self.send_header('Content-Length',str(size))
                self.send_header('Content-Disposition',f'attachment; filename="{p.name}"')
                self.end_headers()
                try: shutil.copyfileobj(f,self.wfile,1024**2)
                except (OSError,ConnectionError): pass
        except (OSError,ValueError,KeyError,TypeError): return self.send({'message':'Arquivo de exportação indisponível'},404)
    def media(self):
        key=parse_qs(urlsplit(self.path).query).get('id',[''])[0]
        row=next((r for r in gallery_rows() if r['id']==key),None)
        if not row: return self.send({},404)
        try:
            with open(row['path'],'rb') as f:
                size=os.fstat(f.fileno()).st_size; start=0; end=size-1; header=self.headers.get('Range'); code=200
                if header:
                    match=re.fullmatch(r'bytes=(\d*)-(\d*)',header)
                    if not match or not any(match.groups()): self.send_response(416); self.send_header('Content-Range',f'bytes */{size}'); self.end_headers(); return
                    a,b=match.groups(); start=int(a) if a else max(0,size-int(b)); end=min(size-1,int(b)) if a and b else size-1; code=206
                    if start>end or start>=size: self.send_response(416); self.send_header('Content-Range',f'bytes */{size}'); self.end_headers(); return
                self.send_response(code); self.send_header('Content-Type','video/mp4'); self.send_header('Accept-Ranges','bytes'); self.send_header('Content-Length',str(end-start+1))
                if code==206: self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
                self.end_headers(); f.seek(start); remaining=end-start+1
                while remaining:
                    chunk=f.read(min(1024**2,remaining))
                    if not chunk: break
                    self.wfile.write(chunk); remaining-=len(chunk)
        except (OSError,ConnectionError): return
if __name__=='__main__':
    if sys.argv[1:2]==['--queue-child']:
        raise SystemExit(queue_child())
    WORK.mkdir(exist_ok=True)
    if not (ROOT/'pipeline_v1_4.py').is_file():
        raise SystemExit('Copie pipeline_v1_4.py para a pasta principal do projeto.')
    server=ThreadingHTTPServer(('127.0.0.1',8765),Handler)
    recover_queue()
    scheduler=threading.Thread(target=queue_loop,daemon=True)
    scheduler.start()
    threading.Thread(target=storage_loop,daemon=True).start()
    url='http://127.0.0.1:8765';print('Painel:',url,flush=True)
    try:
        webbrowser.open(url);server.serve_forever()
    except KeyboardInterrupt:
        print('Encerrando painel...',flush=True)
    finally:
        STOP.set()
        with LOCK:
            task_id=ACTIVE['id'] if ACTIVE else None
        if task_id is not None:
            try: queue_control('cancel',task_id)
            except (ValueError,OSError) as e: print('Encerramento:',e,flush=True)
        scheduler.join(timeout=15)
        server.server_close()
