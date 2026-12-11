"""DarkShorts local dashboard V0.1 — Python standard library only."""
import sqlite3, shutil, re, os, uuid
from urllib.parse import unquote, urlsplit
import json, subprocess, sys, threading, secrets, html, webbrowser
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs
import hashlib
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

def worker(args):
    try:
        with subprocess.Popen([sys.executable,'-u',str(ROOT/'pipeline.py'),*args],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace') as p:
            for line in p.stdout:
                with LOCK: job['log']=(job['log']+line)[-30000:]
            code=p.wait()
        with LOCK: job['status']='completed' if code==0 else 'failed'
    except Exception as e:
        with LOCK: job.update(status='failed',log=str(e))

PAGE='''<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DarkShorts Studio</title><style>
*{box-sizing:border-box}body{margin:0;background:#10131c;color:#e9edf7;font:15px system-ui}main{max-width:1100px;margin:auto;padding:28px}h1{margin:0}small{color:#9aa8c2}section{background:#191f2d;border:1px solid #30394d;border-radius:12px;padding:20px;margin:18px 0}label{display:block;color:#b9c5db;margin:10px 0 5px}select,input,button{font:inherit;padding:10px;border-radius:7px;border:1px solid #43516b;background:#101725;color:white;max-width:100%}select{width:100%}button{background:#6155d9;cursor:pointer;margin-top:16px}button:disabled{opacity:.5} .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}pre{white-space:pre-wrap;overflow:auto;max-height:300px;background:#0c1019;padding:12px}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:9px;border-bottom:1px solid #30394d;overflow-wrap:anywhere} .scroll{overflow:auto}aside{position:fixed;inset:0 auto 0 0;width:220px;background:#171c29;padding:25px 16px}aside a{display:block;color:#cbd5e1;padding:12px;text-decoration:none;border-radius:8px}aside a:hover{background:#302b58}main{margin-left:220px;max-width:1300px}video{width:100%;max-height:460px;background:#090d15;border-radius:8px}.tile{background:#101725;padding:14px;border-radius:10px;overflow-wrap:anywhere}.gallery{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px}progress{width:100%}@media(max-width:760px){aside{position:static;width:auto}aside a{display:inline-block}main{margin:0;padding:12px}}</style><aside><h2>DarkShorts</h2><small>STUDIO / LOCAL</small><a href="#overview">Visão geral</a><a href="#library">Gameplays</a><a href="#production">Nova produção</a><a href="#execution">Execução</a><a href="#historySection">Produções</a><a href="#gallerySection">Galeria e revisão</a></aside><main id="overview"><h1>DarkShorts Studio</h1><small>Painel local · V0.2</small><section><div class="grid"><div><small>Gameplays</small><h2 id="numGames">0</h2></div><div><small>Produções</small><h2 id="numRuns">0</h2></div><div><small>Shorts disponíveis</small><h2 id="numVideos">0</h2></div></div></section><section id="library"><h2>Biblioteca de gameplays</h2><div id="drop" style="border:2px dashed #6155d9;padding:24px;border-radius:12px"><p>Arraste um MP4 ou selecione um arquivo. O original será preservado.</p><input id="uploadFile" type="file" accept=".mp4,video/mp4"><button id="uploadBtn">Importar gameplay</button><progress id="uploadProgress" max="100" value="0"></progress><p id="uploadMsg"></p></div></section><section id="production"><h2>Nova produção</h2><form id="f"><label>Gameplay</label><select name="video" id="video"></select><label>Fonte</label><select name="source" id="source"><option value="new">Nova análise</option></select><div class="grid"><div><label>Modo</label><select name="mode"><option>editorial</option><option>gameplay</option><option>narrado</option></select></div><div><label>Qualidade</label><select name="quality"><option>balanced</option><option>strict</option><option>legacy</option></select></div><div><label>Layout</label><select name="layout"><option>auto</option><option>central</option><option>blur</option><option>hibrido</option></select></div><div><label>Máximo de clipes</label><input name="count" type="number" min="1" max="20" value="2" required></div></div><label><input type="checkbox" name="combat" checked> Incluir combates</label><label><input type="checkbox" name="zoom" checked> Zoom automático</label><button id="start">Iniciar produção</button></form><p id="message"></p></section><section id="execution"><h2>Execução <small id="status"></small></h2><details><summary>Logs técnicos</summary><pre id="log"></pre></details></section><section id="historySection"><h2>Histórico de produções</h2><div class="scroll"><table><thead><tr><th>Execução</th><th>Gameplay</th><th>Status</th><th>Saídas</th></tr></thead><tbody id="history"></tbody></table></div></section><section id="gallerySection"><h2>Galeria e revisão</h2><button id="reloadGallery">Atualizar galeria</button><p id="galleryMsg"></p><div class="gallery" id="gallery"></div></section></main><script>
const token='TOKEN_VALUE';let catalog=[];const $=id=>document.getElementById(id);function options(){const v=catalog.find(x=>x.name===$('video').value);$('source').replaceChildren(new Option('Nova análise','new'));for(const a of v?.analyses||[])$('source').add(new Option(a,a));}async function init(){catalog=await (await fetch('/catalog')).json();$('video').replaceChildren();$('numGames').textContent=catalog.length;for(const v of catalog)$('video').add(new Option(v.name,v.name));options();} $('video').onchange=options;async function refresh(){try{const d=await(await fetch('/state')).json();$('status').textContent=translate(d.job.status);$('numRuns').textContent=d.reports.length;$('log').textContent=d.job.log;$('start').disabled=d.job.status==='running'||!catalog.length;$('history').replaceChildren();for(const r of d.reports){const tr=document.createElement('tr');for(const k of ['run','video','status','outputs']){const td=document.createElement('td');td.textContent=k==='status'?translate(r[k]):r[k];tr.append(td)}$('history').append(tr)}}catch(e){$('message').textContent=String(e)}}$('f').onsubmit=async e=>{e.preventDefault();$('start').disabled=true;try{const r=await fetch('/start',{method:'POST',headers:{'X-Token':token},body:new URLSearchParams(new FormData(e.target))});$('message').textContent=(await r.json()).message;await refresh()}catch(e){$('message').textContent=String(e)}};const translate=s=>({idle:'Aguardando',running:'Em execução',completed:'Concluído',failed:'Falhou',interrupted:'Interrompido',no_clips:'Sem clipes'})[s]||s;
function upload(file){if(!file)return;const x=new XMLHttpRequest();$('uploadBtn').disabled=true;$('uploadMsg').textContent='Importando...';x.open('POST','/upload');x.setRequestHeader('X-Token',token);x.setRequestHeader('X-Filename',encodeURIComponent(file.name));x.upload.onprogress=e=>{if(e.lengthComputable)$('uploadProgress').value=e.loaded/e.total*100};x.onload=async()=>{$('uploadBtn').disabled=false;try{$('uploadMsg').textContent=JSON.parse(x.responseText).message;if(x.status===200){await init();await refresh()}}catch(e){$('uploadMsg').textContent='Falha na importação'}};x.onerror=()=>{$('uploadBtn').disabled=false;$('uploadMsg').textContent='Conexão interrompida'};x.send(file)}
$('uploadBtn').onclick=()=>upload($('uploadFile').files[0]);$('drop').ondragover=e=>e.preventDefault();$('drop').ondrop=e=>{e.preventDefault();if(!$('uploadBtn').disabled)upload(e.dataTransfer.files[0])};
async function gallery(){try{const rows=await(await fetch('/gallery')).json();$('numVideos').textContent=rows.length;$('gallery').replaceChildren();for(const r of rows){const card=document.createElement('div');card.className='tile';const v=document.createElement('video');v.controls=true;v.preload='none';v.src='/media?id='+encodeURIComponent(r.id);card.append(v);for(const t of [r.title,r.run,r.file]){const p=document.createElement('p');p.textContent=t;card.append(p)}const status=document.createElement('p');status.textContent=r.review;card.append(status);for(const decision of ['Aprovado','Rejeitado','Pendente']){const b=document.createElement('button');b.textContent=decision;b.style.marginRight='5px';b.onclick=async()=>{const res=await fetch('/review',{method:'POST',headers:{'X-Token':token},body:new URLSearchParams({id:r.id,decision})});const d=await res.json();if(res.ok)status.textContent=decision;else $('galleryMsg').textContent=d.message};card.append(b)}$('gallery').append(card)}$('galleryMsg').textContent=rows.length?'':'Nenhum vídeo finalizado encontrado.'}catch(e){$('galleryMsg').textContent=String(e)}}$('reloadGallery').onclick=gallery;init().then(refresh);gallery();setInterval(refresh,2000);</script></html>'''
def gallery_rows():
    rows=[]
    with sqlite3.connect(WORK/'reviews.sqlite3') as db:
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
                    rows.append(dict(id=key,path=str(path),file=path.name,title=v.get('title',path.stem),run=p.parent.name,review=reviews.get(key,'Pendente')))
            except (OSError,ValueError,KeyError,TypeError): continue
    return rows

class Handler(BaseHTTPRequestHandler):
    def send(self,data,code=200,kind='application/json'):
        b=(json.dumps(data,ensure_ascii=False) if kind=='application/json' else data).encode();self.send_response(code);self.send_header('Content-Type',kind+'; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def do_GET(self):
        if self.path=='/gallery': self.send([{k:v for k,v in r.items() if k!='path'} for r in gallery_rows()])
        elif urlsplit(self.path).path=='/media': self.media()
        elif self.path=='/': self.send(PAGE.replace('TOKEN_VALUE',TOKEN),kind='text/html')
        elif self.path=='/catalog': self.send([{'name':v.name,'analyses':[p.parent.name for p in sorted((WORK/'analysis'/v.stem).glob('*/analysis_manifest.json'),reverse=True)]} for v in inventory()])
        elif self.path=='/state':
            with LOCK: snapshot=dict(job)
            self.send({'job':snapshot,'reports':reports()})
        else: self.send({},404)
    def do_POST(self):
        if self.headers.get('X-Token')!=TOKEN: return self.send({'message':'Não autorizado'},403)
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
            args+=['--max-clips',str(count)]+([] if 'combat' in d else ['--no-combat'])+([] if 'zoom' in d else ['--static'])
        except (ValueError,KeyError,StopIteration,AssertionError): return self.send({'message':'Configuração inválida'},400)
        with LOCK:
            if job['status']=='running': return self.send({'message':'Já existe uma execução ativa'},409)
            job.update(status='running',log='');threading.Thread(target=worker,args=(args,),daemon=True).start()
        self.send({'message':'Produção iniciada'})
    def review(self):
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<4096: raise ValueError()
            d=parse_qs(self.rfile.read(n).decode()); key=d['id'][0]; decision=d['decision'][0]
            if decision not in ('Aprovado','Rejeitado','Pendente') or not any(r['id']==key for r in gallery_rows()): raise ValueError()
            with sqlite3.connect(WORK/'reviews.sqlite3') as db:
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
    WORK.mkdir(exist_ok=True);server=ThreadingHTTPServer(('127.0.0.1',8765),Handler);url='http://127.0.0.1:8765';print('Painel:',url,flush=True);webbrowser.open(url);server.serve_forever()
