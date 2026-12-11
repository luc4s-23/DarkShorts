"""DarkShorts local dashboard V0.1 — Python standard library only."""
import json, subprocess, sys, threading, secrets, html, webbrowser
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs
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
*{box-sizing:border-box}body{margin:0;background:#10131c;color:#e9edf7;font:15px system-ui}main{max-width:1100px;margin:auto;padding:28px}h1{margin:0}small{color:#9aa8c2}section{background:#191f2d;border:1px solid #30394d;border-radius:12px;padding:20px;margin:18px 0}label{display:block;color:#b9c5db;margin:10px 0 5px}select,input,button{font:inherit;padding:10px;border-radius:7px;border:1px solid #43516b;background:#101725;color:white;max-width:100%}select{width:100%}button{background:#6155d9;cursor:pointer;margin-top:16px}button:disabled{opacity:.5} .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}pre{white-space:pre-wrap;overflow:auto;max-height:300px;background:#0c1019;padding:12px}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:9px;border-bottom:1px solid #30394d;overflow-wrap:anywhere} .scroll{overflow:auto}</style><main><h1>DarkShorts Studio</h1><small>Painel local · V0.1</small><section><h2>Nova produção</h2><form id="f"><label>Gameplay</label><select name="video" id="video"></select><label>Fonte</label><select name="source" id="source"><option value="new">Nova análise</option></select><div class="grid"><div><label>Modo</label><select name="mode"><option>editorial</option><option>gameplay</option><option>narrado</option></select></div><div><label>Qualidade</label><select name="quality"><option>balanced</option><option>strict</option><option>legacy</option></select></div><div><label>Layout</label><select name="layout"><option>auto</option><option>central</option><option>blur</option><option>hibrido</option></select></div><div><label>Máximo de clipes</label><input name="count" type="number" min="1" max="20" value="2" required></div></div><label><input type="checkbox" name="combat" checked> Incluir combates</label><label><input type="checkbox" name="zoom" checked> Zoom automático</label><button id="start">Iniciar produção</button></form><p id="message"></p></section><section><h2>Execução <small id="status"></small></h2><pre id="log"></pre></section><section><h2>Histórico de produções</h2><div class="scroll"><table><thead><tr><th>Execução</th><th>Gameplay</th><th>Status</th><th>Saídas</th></tr></thead><tbody id="history"></tbody></table></div></section></main><script>
const token='TOKEN_VALUE';let catalog=[];const $=id=>document.getElementById(id);function options(){const v=catalog.find(x=>x.name===$('video').value);$('source').replaceChildren(new Option('Nova análise','new'));for(const a of v?.analyses||[])$('source').add(new Option(a,a));}async function init(){catalog=await (await fetch('/catalog')).json();for(const v of catalog)$('video').add(new Option(v.name,v.name));options();} $('video').onchange=options;async function refresh(){try{const d=await(await fetch('/state')).json();$('status').textContent=d.job.status;$('log').textContent=d.job.log;$('start').disabled=d.job.status==='running'||!catalog.length;$('history').replaceChildren();for(const r of d.reports){const tr=document.createElement('tr');for(const k of ['run','video','status','outputs']){const td=document.createElement('td');td.textContent=r[k];tr.append(td)}$('history').append(tr)}}catch(e){$('message').textContent=String(e)}}$('f').onsubmit=async e=>{e.preventDefault();$('start').disabled=true;try{const r=await fetch('/start',{method:'POST',headers:{'X-Token':token},body:new URLSearchParams(new FormData(e.target))});$('message').textContent=(await r.json()).message;await refresh()}catch(e){$('message').textContent=String(e)}};init().then(refresh);setInterval(refresh,2000);</script></html>'''
class Handler(BaseHTTPRequestHandler):
    def send(self,data,code=200,kind='application/json'):
        b=(json.dumps(data,ensure_ascii=False) if kind=='application/json' else data).encode();self.send_response(code);self.send_header('Content-Type',kind+'; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def do_GET(self):
        if self.path=='/': self.send(PAGE.replace('TOKEN_VALUE',TOKEN),kind='text/html')
        elif self.path=='/catalog': self.send([{'name':v.name,'analyses':[p.parent.name for p in sorted((WORK/'analysis'/v.stem).glob('*/analysis_manifest.json'),reverse=True)]} for v in inventory()])
        elif self.path=='/state':
            with LOCK: snapshot=dict(job)
            self.send({'job':snapshot,'reports':reports()})
        else: self.send({},404)
    def do_POST(self):
        if self.path!='/start' or self.headers.get('X-Token')!=TOKEN: return self.send({'message':'Não autorizado'},403)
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
if __name__=='__main__':
    server=ThreadingHTTPServer(('127.0.0.1',8765),Handler);url='http://127.0.0.1:8765';print('Painel:',url,flush=True);webbrowser.open(url);server.serve_forever()
