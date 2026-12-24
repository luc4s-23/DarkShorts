"""DarkShorts Studio V1.5.1 — local dashboard."""
from .composer import hook_duration, plan_hook_duration
from .encoder import EncoderSession, validate_mode, diagnose
import sqlite3, shutil, re, os, uuid, math, time, zipfile, tempfile
from . import maintenance, shorts_library as library
from datetime import datetime
from contextlib import contextmanager, closing
from urllib.parse import unquote, urlsplit
import json, subprocess, sys, threading, secrets, html, webbrowser
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs
import hashlib, unicodedata
from .paths import project_root
ROOT=project_root(__file__)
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
            self.proc=subprocess.Popen([sys.executable,'-u','-m','darkshorts_studio','--queue-child',*args],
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
    return subprocess.call([sys.executable,'-u','-m','darkshorts_studio.pipeline',*sys.argv[2:]],cwd=ROOT,stdin=subprocess.DEVNULL)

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

WEB = Path(__file__).resolve().parent / 'web'
PAGE = (WEB/'index.html').read_text(encoding='utf-8').replace(
    '__DS_STYLES__', (WEB/'styles.css').read_text(encoding='utf-8')).replace(
    '__DS_SCRIPT__', (WEB/'app.js').read_text(encoding='utf-8'))
def gallery_rows(include_deleted=False):
    rows=[]
    with database() as db:
        db.execute('CREATE TABLE IF NOT EXISTS reviews (id TEXT PRIMARY KEY, decision TEXT NOT NULL)')
        reviews=dict(db.execute('SELECT id,decision FROM reviews'))
        deleted=library.deletion_records(db)
    for p in sorted((WORK/'pipeline_runs').glob('*/pipeline_manifest.json'),reverse=True):
        try: report=json.loads(p.read_text(encoding='utf-8-sig'))
        except (OSError,ValueError): continue
        for f in report.get('final_manifests',[]):
            try:
                m=Path(f).resolve(); m.relative_to((WORK/'analysis').resolve())
                data=json.loads(m.read_text(encoding='utf-8-sig'))
                for v in data['videos']:
                    path=(m.parent/v['file']).resolve(); path.relative_to(m.parent)
                    if v['status']!='rendered' or path.suffix.lower()!='.mp4': continue
                    key=library.video_id(path)
                    removed=library.was_removed(path,deleted) if key in deleted else False
                    if not path.is_file() and not (include_deleted and removed):continue
                    row=dict(id=key,path=str(path),file=path.name,title=v.get('title',path.stem),run=p.parent.name,review=reviews.get(key,'Pendente'),manifest=str(m),clip_id=v['clip_id'])
                    if include_deleted:row.update(deleted=removed,deleted_at=deleted[key]['deleted_at'] if removed else None)
                    rows.append(row)
            except (OSError,ValueError,KeyError,TypeError): continue
    return rows

def read_json(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def write_json(p,d):
    t=p.with_suffix('.tmp'); t.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8'); t.replace(p)
def inside(p):
    p=Path(p).resolve(); p.relative_to((WORK/'analysis').resolve()); return p
# Exports are independent, immutable copies of approved final videos.
EXPORT_LOCK=threading.Lock()
ZIP_LOCK=threading.Lock()
MAINTENANCE_LOCK=threading.Lock()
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

def gallery_with_exports(include_deleted=False):
    status=export_status()
    drafts=publication_drafts()
    return [dict(row,publication_draft=row['id'] in drafts,**status.get(row['id'],{'exported':False,'publications':{}})) for row in (gallery_rows(include_deleted=True) if include_deleted else gallery_rows())]

def delete_short(key,confirm=False):
    if confirm is not True or not isinstance(key,str) or not re.fullmatch(VIDEO_ID_RE,key):
        raise ValueError('Confirmação e identificador válidos são necessários')
    if not EXPORT_LOCK.acquire(blocking=False):raise ValueError('Aguarde a exportação ou limpeza em andamento.')
    try:
        with LOCK,library.THUMB_LOCK:
            if HARDWARE_TEST or job['status'] in BUSY:
                raise ValueError('Aguarde a produção/revisão ativa terminar.')
            row=next((r for r in gallery_rows() if r['id']==key),None)
            if not row:raise ValueError('Short não encontrado ou já excluído.')
            path=library.verified_final(WORK,row)
            size=path.stat().st_size
            # Commit the deletion intent before unlinking. In an interruption,
            # existing files still appear normally; only an absent, matching
            # path is considered intentionally removed.
            with database() as db:
                library.create_deletion_table(db)
                db.execute("INSERT OR REPLACE INTO short_deletions VALUES (?,?,?,?,?,?,?)",
                           (key,str(path),row['run'],row['title'],row['review'],now(),size))
            try:path.unlink()
            except OSError as e:
                with database() as db:db.execute("DELETE FROM short_deletions WHERE video_id=?",(key,))
                raise ValueError('Não foi possível excluir. Feche o player e tente novamente: '+str(e)) from e
            library.remove_thumbnails(WORK,key)
            return {'message':'Short final excluído. Histórico, originais e exportações preservados.','bytes':size}
    finally:
        EXPORT_LOCK.release()

def deleted_short_history():
    records=library.read_deletions(WORK)
    # Never expose full machine paths. Use metadata, even if reports are absent.
    return [{k:r[k] for k in ('id','run','title','review','deleted_at','size_bytes')}
            | {'file':Path(r['path']).name} for r in sorted(records.values(),key=lambda r:r['deleted_at'],reverse=True)
            if library.was_removed(r['path'],records)]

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

def publication_draft_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS publication_drafts (
        video_id TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at TEXT NOT NULL
    )""")

def publication_drafts():
    with database() as db:
        publication_draft_table(db)
        return {key: json.loads(data) for key,data in db.execute('SELECT video_id,data FROM publication_drafts')}

def validate_publication_text(data):
    if not isinstance(data,dict): raise ValueError('Texto inválido')
    title=data.get('title'); description=data.get('description'); hashtags=data.get('hashtags')
    if not isinstance(title,str) or not title.strip() or len(title.strip())>120 or any(ord(c)<32 for c in title):
        raise ValueError('Título obrigatório, com até 120 caracteres em uma linha.')
    if not isinstance(description,str) or len(description)>2000 or any(ord(c)<32 and c not in '\n\r\t' for c in description):
        raise ValueError('Descrição inválida ou maior que 2.000 caracteres.')
    if not isinstance(hashtags,str) or len(hashtags)>1700:
        raise ValueError('Hashtags inválidas.')
    tags=[]
    for word in hashtags.split():
        word=word.lstrip('#')
        if not re.fullmatch(r'[\w]{1,64}',word):
            raise ValueError('Use hashtags separadas por espaços, apenas letras, números ou _.')
        tag='#'+word
        if tag.casefold() not in {t.casefold() for t in tags}:tags.append(tag)
    if len(tags)>25:raise ValueError('Use até 25 hashtags.')
    return {'title':title.strip(),'description':description.strip(),'hashtags':tags}

def publication_text_for_row(row,drafts=None):
    meta=export_metadata(row)
    if drafts is None: drafts=publication_drafts()
    if row['id'] in drafts: meta.update(drafts[row['id']])
    return meta

def publication_text_context(key):
    if not isinstance(key,str) or not re.fullmatch(VIDEO_ID_RE,key):
        raise ValueError('Short inválido')
    row=next((r for r in gallery_rows() if r['id']==key),None)
    if not row:raise ValueError('Short não encontrado')
    return row

def get_publication_text(key):
    row=publication_text_context(key)
    defaults=export_metadata(row)
    drafts=publication_drafts()
    meta=publication_text_for_row(row,drafts)
    return {'title':meta['title'],'description':meta['description'],'hashtags':meta['hashtags'],
            'custom':key in drafts,'locked':bool(export_status().get(key,{}).get('exported')),
            'defaults':defaults}

def save_publication_text(key,data,reset=False):
    if not EXPORT_LOCK.acquire(blocking=False):raise ValueError('Aguarde a exportação em andamento.')
    try:
        publication_text_context(key)
        if export_status().get(key,{}).get('exported'):
            raise ValueError('Este Short já foi exportado. O texto do lote permanece preservado.')
        meta=None if reset else validate_publication_text(data)
        with database() as db:
            publication_draft_table(db)
            if reset:db.execute('DELETE FROM publication_drafts WHERE video_id=?',(key,))
            else:db.execute("""INSERT INTO publication_drafts(video_id,data,updated_at) VALUES (?,?,?)
                ON CONFLICT(video_id) DO UPDATE SET data=excluded.data,updated_at=excluded.updated_at""",
                (key,json.dumps(meta,ensure_ascii=False),now()))
    finally:
        EXPORT_LOCK.release()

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
        drafts=publication_drafts()
        for n,(key,row,source,size) in enumerate(selected,1):
            meta=publication_text_for_row(row,drafts)
            stem=f'{n:03d}_{export_slug(meta["title"])}_{key[:8]}'
            dest=stage/(stem+'.mp4');side=stage/(stem+'.txt')
            shutil.copy2(source,dest)
            if dest.stat().st_size!=size or source.stat().st_size!=size:
                raise ValueError('O tamanho do vídeo mudou durante a exportação')
            side.write_text(f"TÍTULO\n{meta['title']}\n\nDESCRIÇÃO\n{meta['description']}\n\nHASHTAGS\n{' '.join(meta['hashtags'])}\n\nGANCHO\n{meta['hook']}\n",encoding='utf-8-sig')
            items.append(dict(video_id=key,source_run=row['run'],source_file=row['file'],clip_id=row['clip_id'],
                video_file=dest.name,text_file=side.name,size_bytes=size,**meta))
        manifest=dict(version='1.4',package=package,created_at=now(),items=items)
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

def export_zip_files(package):
    """Preflight all manifest-declared files. Never recurse through arbitrary paths."""
    folder=verified_export_folder(package)
    manifest=safe_export_path(folder,'export_manifest.json')
    data=read_json(manifest)
    if data.get('package')!=package or not isinstance(data.get('items'),list) or not 1<=len(data['items'])<=100:
        raise ValueError('Manifesto de lote inválido')
    files=[manifest]
    keys=set()
    names={manifest.name.casefold()}
    for item in data['items']:
        key=item['video_id']
        if not isinstance(key,str) or not re.fullmatch(VIDEO_ID_RE,key) or key in keys:raise ValueError('Short inválido no manifesto')
        keys.add(key)
        for leaf,suffix in [('video_file','.mp4'),('text_file','.txt')]:
            name=item[leaf]
            if not isinstance(name,str) or not re.fullmatch(r'[a-zA-Z0-9_.-]+',name) or name.casefold() in names:raise ValueError('Nome duplicado ou inválido no lote')
            p=safe_export_path(folder,name)
            if p.name!=name or p.suffix.lower()!=suffix or not p.is_file() or (folder/name).is_symlink():raise ValueError('Lote incompleto: arquivo indisponível')
            if suffix=='.mp4' and (item['size_bytes']<=0 or p.stat().st_size!=item['size_bytes']):raise ValueError('Lote incompleto: vídeo ausente ou alterado')
            names.add(name.casefold());files.append(p)
    if (folder/'export_manifest.json').is_symlink():raise ValueError('Manifesto inválido')
    return files

def write_export_zip(fileobj,files):
    # ZIP_STORED avoids expensive, unhelpful recompression of MP4s.
    # Zip64 and data descriptors support large archives and non-seekable HTTP.
    with zipfile.ZipFile(fileobj,'w',compression=zipfile.ZIP_STORED,allowZip64=True) as archive:
        for path in files:
            archive.write(path,arcname=path.name)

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
    gallery=gallery_with_exports(include_deleted=True)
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
    approved=[r for r in outputs.values() if r['review']=='Aprovado' and (not r.get('deleted') or r.get('exported'))]
    unresolved=sum(not r.get('deleted') and r['review'] not in ('Aprovado','Rejeitado') for r in outputs.values())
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
                        record=outputs.get(library.video_id(path))
                        if not record or (not path.is_file() and not record.get('deleted')):incomplete=True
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
    return dict(name=video.name,shorts=len(outputs),deleted=sum(bool(r.get('deleted')) for r in outputs.values()),approved=len(approved),pending=unresolved,complete=complete,queued=queued,reason=reason,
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

def revision_events(clip,duration):
    """Return clip-local times, not absolute gameplay timestamps."""
    events=[]
    try: start=float(clip.get('start_seconds',0))
    except (ValueError,TypeError): return events
    labels={'knock':'Atordoamento','elimination':'Eliminação','shield_break':'Escudo quebrado'}
    for e in clip.get('events',[]) or []:
        try:
            kind=e['event_type']
            t=float(e['timestamp_seconds'])-start
            if kind in labels and math.isfinite(t) and 0<=t<duration:
                events.append({'type':kind,'label':labels[kind],'seconds':round(t,6)})
        except (KeyError,TypeError,ValueError): continue
    return sorted(events,key=lambda row:row['seconds'])

def revision_style(plan):
    """Restore compatible visual choices without requiring a preset."""
    style={'accent':'#fbbf24','text_color':'#ffffff','background':'#101827','font_size':48}
    old=plan.get('visual_style') or {}
    for k in ('accent','text_color','background'):
        if isinstance(old.get(k),str) and re.fullmatch(r'#[0-9a-fA-F]{6}',old[k]): style[k]=old[k]
    try:
        size=int(old.get('font_size',48))
        if 24<=size<=76: style['font_size']=size
    except (ValueError,TypeError): pass
    for k,exts in [('font',('.ttf','.otf')),('top',('.png','.jpg','.jpeg')),('bottom',('.png','.jpg','.jpeg'))]:
        name=old.get(k)
        if isinstance(name,str) and re.fullmatch(r'[a-f0-9]{32}\.[a-z]+',name) and Path(name).suffix in exts and (WORK/'visual_assets'/name).is_file(): style[k]=name
    return style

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
    stamp=datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__revisao_v1.3'); out=source.parent/'revisoes'/stamp; run=WORK/'pipeline_runs'/stamp
    started=time.perf_counter()
    report=dict(started_at=maintenance.clock(),version='1.3',studio_version='1.5.1',encoder_preference=d.get('encoder','auto'),video=row['file'],status='running',final_manifests=[],parent_video=row['id'],settings=d)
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
        p=dict(plan,title=d['title'],hook=d['hook'],description=d['title']+' — trecho de gameplay de Fortnite.',layout=d['layout'],source_file=dest.name,duration_seconds=b-a,events=[dict(type=e['event_type'],seconds=e['timestamp_seconds']-start) for e in c['events']]); p['visual_style']={k:d[k] for k in ('accent','text_color','background','font_size','font','top','bottom') if k in d}; p['branding']={**plan.get('branding',{}),'hook_duration_seconds':d.get('hook_duration_seconds',3),'hook_start':0,'hook_end':min(b-a,d.get('hook_duration_seconds',3))}; cr=out/'creative_manifest.json'; write_json(cr,{'source_manifest':str(cm),'plans':[p]})
        edits=execute([sys.executable,'-u','-m','darkshorts_studio.editor','--encoder',d.get('encoder','auto'),'--manifest',str(cm),'--layout',d['layout']],'edits_manifest.json')
        final=execute([sys.executable,'-u','-m','darkshorts_studio.composer','--encoder',d.get('encoder','auto'),'--creative',str(cr),'--edits',str(edits),'--mode',d['mode'],'--layout',d['layout']],'final_manifest.json'); report['final_manifests']=[str(final)]; report['status']='completed'
    except Exception as e:
        report.update(status='failed',error=str(e))
        with LOCK: job['log']+='\n'+str(e)
    finally:
        report.update(finished_at=maintenance.clock(),elapsed_seconds=maintenance.elapsed(started))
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
        if urlsplit(self.path).path=='/edit-source': return self.edit_source()
        if self.path=='/gallery': self.send([{k:v for k,v in r.items() if k not in ('path','manifest')} for r in gallery_with_exports()])
        elif self.path=='/deleted-shorts': self.send(deleted_short_history())
        elif urlsplit(self.path).path=='/thumbnail': self.thumbnail()
        elif self.path=='/exports': self.send({'packages':export_history(),'platforms':PLATFORMS,'folder':str(WORK/'exports')})
        elif urlsplit(self.path).path=='/export-download': self.export_download()
        elif urlsplit(self.path).path=='/export-zip': self.export_zip()
        elif urlsplit(self.path).path=='/publication-text':
            try: self.send(get_publication_text(parse_qs(urlsplit(self.path).query)['id'][0]))
            except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as e: self.send({'message':str(e)},404)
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
        if self.path=='/maintenance-backup':
            # Normal HTML form downloads use a token in the POST body; no token in the URL.
            if self.headers.get('X-Token')!=TOKEN:
                try:
                    n=int(self.headers.get('Content-Length','0'))
                    if not 0<n<4096:raise ValueError('Pedido inválido')
                    supplied=parse_qs(self.rfile.read(n).decode('utf-8'))['token'][0]
                    if not secrets.compare_digest(supplied,TOKEN):raise ValueError('Token inválido')
                except (OSError,ValueError,KeyError,TypeError):
                    return self.send({'message':'Não autorizado'},403)
            return self.maintenance_backup()
        if self.headers.get('X-Token')!=TOKEN: return self.send({'message':'Não autorizado'},403)
        if self.path in ('/export','/publication','/publication-text','/open-export','/archive','/storage-setting','/cleanup','/delete-short'):
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<20000: raise ValueError('Pedido inválido')
                data=json.loads(self.rfile.read(n).decode('utf-8'))
                if not isinstance(data,dict): raise ValueError('Pedido inválido')
                if self.path=='/delete-short':
                    return self.send(delete_short(data.get('id'),data.get('confirm')))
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
                if self.path=='/publication-text':
                    reset=data.get('reset',False)
                    if type(reset) is not bool:raise ValueError('Pedido inválido')
                    save_publication_text(data.get('id'),data,reset)
                    return self.send({'message':'Texto original restaurado.' if reset else 'Texto de publicação salvo.'})
                if self.path=='/publication':
                    set_publication(data.get('id'),data.get('platform'),data.get('published'))
                    return self.send({'message':'Registro de publicação atualizado.'})
                folder=verified_export_folder(data.get('package'))
                if os.name!='nt': raise ValueError('Abra a pasta pelo gerenciador de arquivos do sistema.')
                os.startfile(str(folder))
                return self.send({'message':'Pasta aberta.'})
            except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as e:
                return self.send({'message':str(e)},409)
        if self.path=='/maintenance-health':
            if not MAINTENANCE_LOCK.acquire(blocking=False):return self.send({'message':'Manutenção em andamento.'},409)
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<4096:raise ValueError('Pedido inválido')
                self.rfile.read(n)
                return self.send(maintenance.health(WORK))
            except (OSError,ValueError,TypeError,sqlite3.Error) as e:
                return self.send({'message':str(e)},400)
            finally:MAINTENANCE_LOCK.release()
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
            duration=revision_duration(source,clip)
            self.send(dict(duration=duration,title=plan['title'],hook=plan['hook'],layout=next(v['layout'] for v in final['videos'] if v['clip_id']==row['clip_id']),mode=final['mode'],events=revision_events(clip,duration),visual_style=revision_style(plan),hook_duration_seconds=plan_hook_duration(plan)))
        except Exception as e: self.send({'message':str(e)},400)
    def edit_source(self):
        try:
            key=parse_qs(urlsplit(self.path).query)['id'][0]
            _,_,_,source,_=edit_context(key)
            source=inside(source)
            if source.suffix.lower()!='.mp4' or not source.is_file(): raise ValueError('Recorte indisponível')
        except (OSError,ValueError,KeyError,TypeError,StopIteration):
            return self.send({'message':'Recorte original indisponível'},404)
        return self.serve_mp4(source)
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
            d['hook_duration_seconds']=hook_duration(d.get('hook_duration_seconds',plan_hook_duration(plan)))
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
                if not Path(row['path']).is_file():return self.send({'message':'Short não está mais disponível'},409)
                job.update(status='running',log=''); threading.Thread(target=revision_worker,args=(row,plan,clip,source,d,a,b),daemon=True).start()
            self.send({'message':'Reedição iniciada. Acompanhe em Execução e atualize a galeria ao concluir.'})
        except Exception as e: self.send({'message':str(e)},400)
    def review(self):
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<4096: raise ValueError()
            d=parse_qs(self.rfile.read(n).decode()); key=d['id'][0]; decision=d['decision'][0]
            if decision not in ('Aprovado','Rejeitado','Pendente') or not any(r['id']==key for r in gallery_rows()): raise ValueError()
            with LOCK:
                if not any(r['id']==key for r in gallery_rows()):raise ValueError()
                with database() as db:db.execute('INSERT OR REPLACE INTO reviews VALUES (?,?)',(key,decision))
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
    def maintenance_backup(self):
        if not MAINTENANCE_LOCK.acquire(blocking=False):
            return self.send({'message':'Aguarde a manutenção em andamento.'},409)
        try:
            with tempfile.TemporaryDirectory(prefix='darkshorts-settings-') as td:
                filename=datetime.now().strftime('darkshorts_config_%Y-%m-%d_%H-%M-%S')+'.zip'
                dest=Path(td)/filename
                try:maintenance.make_settings_backup(WORK,dest)
                except (OSError,ValueError,TypeError,sqlite3.Error,zipfile.BadZipFile) as e:
                    return self.send({'message':'Backup não criado: '+str(e)},400)
                with dest.open('rb') as f:
                    self.send_response(200)
                    self.send_header('Content-Type','application/zip')
                    self.send_header('Content-Length',str(dest.stat().st_size))
                    self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
                    self.send_header('Cache-Control','no-store')
                    self.end_headers()
                    try:shutil.copyfileobj(f,self.wfile,1024**2)
                    except (OSError,ConnectionError):pass
        finally:
            MAINTENANCE_LOCK.release()
    def export_zip(self):
        if not ZIP_LOCK.acquire(blocking=False):return self.send({'message':'Aguarde o download atual.'},409)
        try:
            try:
                package=parse_qs(urlsplit(self.path).query)['package'][0]
                files=export_zip_files(package)
            except (OSError,ValueError,KeyError,TypeError):
                return self.send({'message':'Lote indisponível ou incompleto para download em ZIP.'},404)
            self.send_response(200)
            self.send_header('Content-Type','application/zip')
            self.send_header('Content-Disposition',f'attachment; filename="{package}.zip"')
            self.send_header('Cache-Control','no-store')
            self.send_header('Connection','close')
            self.end_headers()
            self.close_connection=True
            try:
                write_export_zip(self.wfile,files)
            except (OSError,ValueError,RuntimeError,zipfile.BadZipFile) as exc:
                # A disconnect or external file removal may interrupt a stream.
                # No permanent ZIP or partial local archive is created.
                self.log_error('ZIP interrupted: %s',exc)
        finally:
            ZIP_LOCK.release()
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
    def thumbnail(self):
        key=parse_qs(urlsplit(self.path).query).get('id',[''])[0]
        try:
            row=next((r for r in gallery_rows() if r['id']==key),None)
            if not row:raise ValueError('Short indisponível')
            path=library.thumbnail(WORK,row)
            data=path.read_bytes()
        except (OSError,ValueError,subprocess.SubprocessError):
            return self.send({'message':'Miniatura indisponível'},404)
        self.send_response(200);self.send_header('Content-Type','image/jpeg')
        self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-cache')
        self.end_headers()
        try:self.wfile.write(data)
        except (OSError,ConnectionError):pass
    def media(self):
        key=parse_qs(urlsplit(self.path).query).get('id',[''])[0]
        row=next((r for r in gallery_rows() if r['id']==key),None)
        if not row: return self.send({},404)
        return self.serve_mp4(row['path'])
    def serve_mp4(self,path):
        try:
            f=open(path,'rb')
        except OSError: return self.send({'message':'Vídeo indisponível'},404)
        try:
            with f:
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
def main():
    if sys.argv[1:2]==['--queue-child']:
        return queue_child()
    import argparse
    parser=argparse.ArgumentParser(description='DarkShorts Studio V1.5.1')
    parser.add_argument('--doctor',action='store_true',help='Verificar dependências sem iniciar o painel')
    parser.add_argument('--no-browser',action='store_true',help='Não abrir o navegador automaticamente')
    args=parser.parse_args()
    if args.doctor:
        from .doctor import main as doctor
        return doctor()
    WORK.mkdir(exist_ok=True)
    try:
        server=ThreadingHTTPServer(('127.0.0.1',8765),Handler)
    except OSError as e:
        print('Não foi possível abrir a porta 8765. O painel já está aberto ou a porta está ocupada:',e,flush=True)
        return 1
    recover_queue()
    scheduler=threading.Thread(target=queue_loop,daemon=True)
    scheduler.start()
    threading.Thread(target=storage_loop,daemon=True).start()
    url='http://127.0.0.1:8765';print('Painel:',url,flush=True)
    try:
        if not args.no_browser: webbrowser.open(url)
        server.serve_forever()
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

    return 0

if __name__=='__main__':
    raise SystemExit(main())
