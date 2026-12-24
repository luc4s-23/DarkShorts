"""DarkShorts local dashboard V0.1 — Python standard library only."""
import sqlite3, shutil, re, os, uuid, math
from datetime import datetime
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


def queue_db():
    db=sqlite3.connect(WORK/'reviews.sqlite3',timeout=15)
    db.execute("CREATE TABLE IF NOT EXISTS production_queue (id INTEGER PRIMARY KEY AUTOINCREMENT, video TEXT NOT NULL, preset TEXT NOT NULL, args TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, log TEXT NOT NULL DEFAULT '')")
    return db

def queue_rows():
    with queue_db() as db:
        return [dict(id=i,video=v,preset=p,status=s,created=c) for i,v,p,s,c in db.execute('SELECT id,video,preset,status,created FROM production_queue ORDER BY id DESC LIMIT 200')]

def queue_loop():
    import time
    while True:
        try:
            item=None
            with LOCK:
                if job['status']!='running':
                    with queue_db() as db:
                        item=db.execute("SELECT id,args FROM production_queue WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
                        if item:
                            db.execute("UPDATE production_queue SET status='running' WHERE id=?",(item[0],))
                    if item: job.update(status='running',log='')
            if item:
                worker(json.loads(item[1]),item[0])
        except Exception as e:
            print('Fila:',e,flush=True)
        time.sleep(1)

def worker(args,queue_id=None):
    try:
        with subprocess.Popen([sys.executable,'-u',str(ROOT/'pipeline_v1_1.py'),*args],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace') as p:
            for line in p.stdout:
                with LOCK: job['log']=(job['log']+line)[-30000:]
            code=p.wait()
        with LOCK:
            status='completed' if code==0 else 'failed'
            if queue_id is not None:
                with queue_db() as db: db.execute('UPDATE production_queue SET status=?,log=? WHERE id=?',(status,job['log'],queue_id))
            job['status']=status
    except Exception as e:
        with LOCK:
            job.update(status='failed',log=str(e))
            if queue_id is not None:
                with queue_db() as db: db.execute('UPDATE production_queue SET status=?,log=? WHERE id=?',('failed',str(e),queue_id))

PAGE='''<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DarkShorts Studio</title><style>
*{box-sizing:border-box}body{margin:0;background:#10131c;color:#e9edf7;font:15px system-ui}main{max-width:1100px;margin:auto;padding:28px}h1{margin:0}small{color:#9aa8c2}section{background:#191f2d;border:1px solid #30394d;border-radius:12px;padding:20px;margin:18px 0}label{display:block;color:#b9c5db;margin:10px 0 5px}select,input,button{font:inherit;padding:10px;border-radius:7px;border:1px solid #43516b;background:#101725;color:white;max-width:100%}select{width:100%}button{background:#6155d9;cursor:pointer;margin-top:16px}button:disabled{opacity:.5} .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}pre{white-space:pre-wrap;overflow:auto;max-height:300px;background:#0c1019;padding:12px}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:9px;border-bottom:1px solid #30394d;overflow-wrap:anywhere} .scroll{overflow:auto}aside{position:fixed;inset:0 auto 0 0;width:220px;background:#171c29;padding:25px 16px}aside a{display:block;color:#cbd5e1;padding:12px;text-decoration:none;border-radius:8px}aside a:hover{background:#302b58}main{margin-left:220px;max-width:1300px}video{width:100%;max-height:460px;background:#090d15;border-radius:8px}.tile{background:#101725;padding:14px;border-radius:10px;overflow-wrap:anywhere}.gallery{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px}progress{width:100%}@media(max-width:760px){aside{position:static;width:auto}aside a{display:inline-block}main{margin:0;padding:12px}}#editor .editor-grid{display:grid;grid-template-columns:minmax(200px,35%) minmax(0,1fr);gap:24px;align-items:start}#editor .preview-column{position:sticky;top:16px;min-width:0}#editVideo{display:block;width:100%;max-width:210px;max-height:320px;margin:8px auto}#visualPreview{display:block;width:100%;max-width:270px;aspect-ratio:9/16;margin:8px auto;background:#101827;border-radius:8px}#editForm input:not([type=color]){width:100%}#editForm input[type=color]{width:65px;height:40px;padding:4px}#editForm{min-width:0}#editForm h3{border-top:1px solid #30394d;padding-top:16px}@media(max-width:1000px){#editor .editor-grid{grid-template-columns:1fr}#editor .preview-column{position:static}}</style><aside><h2>DarkShorts</h2><small>STUDIO / LOCAL</small><a href="#overview">Visão geral</a><a href="#library">Gameplays</a><a href="#production">Nova produção</a><a href="#queueSection">Fila de produção</a><a href="#execution">Execução</a><a href="#historySection">Produções</a><a href="#gallerySection">Galeria e revisão</a></aside><main id="overview"><h1>DarkShorts Studio</h1><small>Painel local · V0.4.1</small><section><div class="grid"><div><small>Gameplays</small><h2 id="numGames">0</h2></div><div><small>Produções</small><h2 id="numRuns">0</h2></div><div><small>Shorts disponíveis</small><h2 id="numVideos">0</h2></div></div></section><section id="library"><h2>Biblioteca de gameplays</h2><div id="drop" style="border:2px dashed #6155d9;padding:24px;border-radius:12px"><p>Arraste um MP4 ou selecione um arquivo. O original será preservado.</p><input id="uploadFile" type="file" accept=".mp4,video/mp4"><button id="uploadBtn">Importar gameplay</button><progress id="uploadProgress" max="100" value="0"></progress><p id="uploadMsg"></p></div></section><section id="production"><h2>Nova produção</h2><form id="f"><label>Gameplay</label><select name="video" id="video"></select><label>Preset visual (substitui o layout selecionado)</label><select name="preset" id="productionPreset"><option value="">Sem preset</option></select><label>Fonte</label><select name="source" id="source"><option value="new">Nova análise</option></select><div class="grid"><div><label>Modo</label><select name="mode"><option>editorial</option><option>gameplay</option><option>narrado</option></select></div><div><label>Qualidade</label><select name="quality"><option>balanced</option><option>strict</option><option>legacy</option></select></div><div><label>Layout</label><select name="layout"><option>auto</option><option>central</option><option>blur</option><option>hibrido</option></select></div><div><label>Máximo de clipes</label><input name="count" type="number" min="1" max="20" value="2" required></div></div><label><input type="checkbox" name="combat" checked> Incluir combates</label><label><input type="checkbox" name="zoom" checked> Zoom automático</label><button id="start">Adicionar à fila</button></form><p id="message"></p></section><section id="queueSection"><h2>Fila de produção</h2><p>Uma produção por vez. A fila continua enquanto o painel estiver aberto.</p><div class="scroll"><table><thead><tr><th>Gameplay</th><th>Preset</th><th>Status</th><th>Registro</th></tr></thead><tbody id="queueRows"></tbody></table></div></section><section id="execution"><h2>Execução <small id="status"></small></h2><details><summary>Logs técnicos</summary><pre id="log"></pre></details></section><section id="historySection"><h2>Histórico de produções</h2><div class="scroll"><table><thead><tr><th>Execução</th><th>Gameplay</th><th>Status</th><th>Saídas</th></tr></thead><tbody id="history"></tbody></table></div></section><section id="gallerySection"><h2>Galeria e revisão</h2><button id="reloadGallery">Atualizar galeria</button><p id="galleryMsg"></p><div class="gallery" id="gallery"></div></section><section id="editor" hidden><h2>Editor de revisão</h2><p id="editName"></p><div class="editor-grid"><div class="preview-column"><small>Prévia visual instantânea (ilustrativa)</small><canvas id="visualPreview" width="1080" height="1920"></canvas><small>Vídeo anterior — reprodução original</small><video id="editVideo" controls preload="metadata"></video></div><form id="editForm"><div class="grid"><div><label>Início (segundos)</label><input name="start" type="number" min="0" step="0.1" value="0" required></div><div><label>Final (segundos)</label><input name="end" type="number" min="0.1" step="0.1" required></div></div><label>Título</label><input name="title" maxlength="120" required><label>Gancho</label><input name="hook" maxlength="100" required><label>Layout</label><select name="layout"><option>hibrido</option><option>central</option><option>blur</option></select><label>Modo</label><select name="mode"><option>editorial</option><option>gameplay</option></select><h3>Identidade visual (modo Editorial)</h3><label>Preset salvo</label><select id="editorPreset"><option value="">Sem preset</option></select><button type="button" id="applyPreset">Aplicar preset</button><button type="button" id="clearPreset">Limpar preset e arquivos</button><label>Nome do preset</label><input id="presetName" maxlength="60"><button type="button" id="savePreset">Salvar / atualizar preset</button><p id="presetMsg"></p><label>Cor de destaque</label><input type="color" name="accent" value="#fbbf24"><label>Cor do texto</label><input type="color" name="text_color" value="#ffffff"><label>Cor das bordas</label><input type="color" name="background" value="#101827"><label>Tamanho máximo do gancho</label><input type="number" name="font_size" min="24" max="76" value="48"><label>Fonte TTF ou OTF</label><input type="file" id="fontAsset" accept=".ttf,.otf"><label>Borda superior (1080 × 300, híbrido)</label><input type="file" id="topAsset" accept=".png,.jpg,.jpeg"><label>Borda inferior (1080 × 300, híbrido)</label><input type="file" id="bottomAsset" accept=".png,.jpg,.jpeg"><p><small>Imagens serão ajustadas ao tamanho da borda. Sem arquivo, usa a cor escolhida.</small></p><button>Renderizar nova versão</button></form></div><p id="editMsg"></p></section></main><script>
const token='TOKEN_VALUE';let catalog=[];const $=id=>document.getElementById(id);function options(){const v=catalog.find(x=>x.name===$('video').value);$('source').replaceChildren(new Option('Nova análise','new'));for(const a of v?.analyses||[])$('source').add(new Option(a,a));}async function init(){catalog=await (await fetch('/catalog')).json();$('video').replaceChildren();$('numGames').textContent=catalog.length;for(const v of catalog)$('video').add(new Option(v.name,v.name));options();} $('video').onchange=options;async function refresh(){try{const d=await(await fetch('/state')).json();$('status').textContent=translate(d.job.status);$('numRuns').textContent=d.reports.length;$('log').textContent=d.job.log;$('start').disabled=!catalog.length;renderQueue(d.queue||[]);$('history').replaceChildren();for(const r of d.reports){const tr=document.createElement('tr');for(const k of ['run','video','status','outputs']){const td=document.createElement('td');td.textContent=k==='status'?translate(r[k]):r[k];tr.append(td)}$('history').append(tr)}}catch(e){$('message').textContent=String(e)}}$('f').onsubmit=async e=>{e.preventDefault();$('start').disabled=true;try{const r=await fetch('/start',{method:'POST',headers:{'X-Token':token},body:new URLSearchParams(new FormData(e.target))});$('message').textContent=(await r.json()).message;await refresh()}catch(e){$('message').textContent=String(e)}};function renderQueue(rows){$('queueRows').replaceChildren();for(const r of rows){const tr=document.createElement('tr');for(const t of [r.video,r.preset||'Sem preset',translate(r.status),r.created]){const td=document.createElement('td');td.textContent=t;tr.append(td)}$('queueRows').append(tr)}}const translate=s=>({queued:'Na fila',idle:'Aguardando',running:'Em execução',completed:'Concluído',failed:'Falhou',interrupted:'Interrompido',no_clips:'Sem clipes'})[s]||s;
function upload(file){if(!file)return;const x=new XMLHttpRequest();$('uploadBtn').disabled=true;$('uploadMsg').textContent='Importando...';x.open('POST','/upload');x.setRequestHeader('X-Token',token);x.setRequestHeader('X-Filename',encodeURIComponent(file.name));x.upload.onprogress=e=>{if(e.lengthComputable)$('uploadProgress').value=e.loaded/e.total*100};x.onload=async()=>{$('uploadBtn').disabled=false;try{$('uploadMsg').textContent=JSON.parse(x.responseText).message;if(x.status===200){await init();await refresh()}}catch(e){$('uploadMsg').textContent='Falha na importação'}};x.onerror=()=>{$('uploadBtn').disabled=false;$('uploadMsg').textContent='Conexão interrompida'};x.send(file)}
$('uploadBtn').onclick=()=>upload($('uploadFile').files[0]);$('drop').ondragover=e=>e.preventDefault();$('drop').ondrop=e=>{e.preventDefault();if(!$('uploadBtn').disabled)upload(e.dataTransfer.files[0])};
async function gallery(){try{const rows=await(await fetch('/gallery')).json();$('numVideos').textContent=rows.length;$('gallery').replaceChildren();for(const r of rows){const card=document.createElement('div');card.className='tile';const v=document.createElement('video');v.controls=true;v.preload='none';v.src='/media?id='+encodeURIComponent(r.id);card.append(v);for(const t of [r.title,r.run,r.file]){const p=document.createElement('p');p.textContent=t;card.append(p)}const status=document.createElement('p');status.textContent=r.review;card.append(status);for(const decision of ['Aprovado','Rejeitado','Pendente']){const b=document.createElement('button');b.textContent=decision;b.style.marginRight='5px';b.onclick=async()=>{const res=await fetch('/review',{method:'POST',headers:{'X-Token':token},body:new URLSearchParams({id:r.id,decision})});const d=await res.json();if(res.ok)status.textContent=decision;else $('galleryMsg').textContent=d.message};card.append(b)}const edit=document.createElement('button');edit.textContent='Reeditar';edit.onclick=()=>openEditor(r);card.append(edit);$('gallery').append(card)}$('galleryMsg').textContent=rows.length?'':'Nenhum vídeo finalizado encontrado.'}catch(e){$('galleryMsg').textContent=String(e)}}let editing=null;async function openEditor(r){try{const res=await fetch('/edit-info?id='+encodeURIComponent(r.id));const d=await res.json();if(!res.ok)throw Error(d.message);editing=r.id;const f=$('editForm');f.reset();savedAssets={};$('editorPreset').value='';f.elements.start.value=0;f.elements.end.value=d.duration;f.elements.title.value=d.title;f.elements.hook.value=d.hook;f.elements.layout.value=d.layout;f.elements.mode.value=d.mode==='gameplay'?'gameplay':'editorial';$('editName').textContent=r.file;$('editVideo').src='/media?id='+encodeURIComponent(r.id);$('editor').hidden=false;resetVisualPreview();$('editor').scrollIntoView();$('editMsg').textContent='Tempos relativos ao recorte original. A prévia visual é ilustrativa; o player mostra a versão anterior.'}catch(e){$('galleryMsg').textContent=String(e)}}$('editForm').onsubmit=async e=>{e.preventDefault();const body=new URLSearchParams(new FormData(e.target));body.set('id',editing);for(const [k,v] of Object.entries(savedAssets))body.set(k,v);try{for(const [id,key] of [['fontAsset','font'],['topAsset','top'],['bottomAsset','bottom']]){const file=$(id).files[0];if(!file)continue;const res=await fetch('/asset',{method:'POST',headers:{'X-Token':token,'X-Filename':encodeURIComponent(file.name)},body:file});const data=await res.json();if(!res.ok)throw Error(data.message);body.set(key,data.asset)}}catch(err){$('editMsg').textContent=String(err);return}const r=await fetch('/reedit',{method:'POST',headers:{'X-Token':token},body});$('editMsg').textContent=(await r.json()).message;refresh()};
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
 function textLines(lines,size,py,ink){ctx.font=size+'px '+previewFont;ctx.textAlign='center';ctx.textBaseline='top';const widths=lines.map(t=>ctx.measureText(t).width), w=Math.max(...widths,0);ctx.fillStyle=bg;ctx.globalAlpha=.85;ctx.fillRect(540-w/2-12,py-12,w+24,lines.length*size*1.15+24);ctx.globalAlpha=1;ctx.fillStyle=ink;lines.forEach((t,i)=>ctx.fillText(t,540,py+i*size*1.15,1056));}
 textLines(['FORTNITE'],52,layout==='hibrido'?65:160,accent);
 let size=Math.max(24,Math.min(76,Number(f.font_size.value)||48)), limit=Math.max(10,Math.min(28,Math.floor(850/size))), lines=[], line='';
 for(const word of f.hook.value.toUpperCase().trim().split(/\\s+/)){if(line&&(line+' '+word).length>limit){lines.push(line);line='';}line+=(line?' ':'')+word;}if(line)lines.push(line);
 if(layout==='hibrido')size=Math.min(size,Math.max(24,Math.floor(105/Math.max(1,lines.length))));if(lines.length)textLines(lines,size,layout==='hibrido'?145:235,color);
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
$('reloadGallery').onclick=gallery;init().then(refresh);gallery();setInterval(refresh,2000);</script></html>'''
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
                    rows.append(dict(id=key,path=str(path),file=path.name,title=v.get('title',path.stem),run=p.parent.name,review=reviews.get(key,'Pendente'),manifest=str(m),clip_id=v['clip_id']))
            except (OSError,ValueError,KeyError,TypeError): continue
    return rows

def read_json(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def write_json(p,d):
    t=p.with_suffix('.tmp'); t.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8'); t.replace(p)
def inside(p):
    p=Path(p).resolve(); p.relative_to((WORK/'analysis').resolve()); return p
def edit_context(key):
    row=next((r for r in gallery_rows() if r['id']==key),None)
    if not row: raise ValueError('Vídeo não encontrado')
    final=read_json(inside(row['manifest'])); creative=read_json(inside(final['creative'])); cm=inside(creative['source_manifest']); clips=read_json(cm)
    plan=next(p for p in creative['plans'] if p['clip_id']==row['clip_id']); clip=next(c for c in clips['clips'] if c['id']==row['clip_id']); source=inside(cm.parent/clip['file'])
    if not source.is_file(): raise ValueError('Recorte original ausente')
    return row,plan,clip,source,final

def revision_worker(row,plan,clip,source,d,a,b):
    stamp=datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__revisao_v0.3.3'); out=source.parent/'revisoes'/stamp; run=WORK/'pipeline_runs'/stamp
    report=dict(version='0.3.3',video=row['file'],status='running',final_manifests=[],parent_video=row['id'],settings=d)
    def execute(args,expected=None):
        found=None
        with subprocess.Popen(args,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',env={**os.environ,'PYTHONIOENCODING':'utf-8'}) as proc:
            for line in proc.stdout:
                with LOCK: job['log']=(job['log']+line)[-30000:]
                if line.startswith('Relatorio:'): found=Path(line.split(':',1)[1].strip()).resolve()
            if proc.wait(): raise RuntimeError('Renderização falhou')
        if expected and (not found or found.name!=expected or not found.is_file()): raise RuntimeError('Relatório ausente: '+expected)
        return found
    try:
        out.mkdir(parents=True); run.mkdir(parents=True); write_json(run/'pipeline_manifest.json',report)
        dest=out/'recorte.mp4'; execute(['ffmpeg','-hide_banner','-loglevel','error','-stats','-nostdin','-ss',str(a),'-i',str(source),'-t',str(b-a),'-map','0:v:0','-map','0:a:0?','-c:v','libx264','-threads','4','-preset','fast','-crf','18','-c:a','aac',str(dest)])
        start=float(clip['start_seconds'])+a; c=dict(clip,file=dest.name,start_seconds=start,end_seconds=start+b-a,duration_seconds=b-a,events=[e for e in clip.get('events',[]) if start<=e['timestamp_seconds']<start+b-a],status='rendered'); cm=out/'clips_manifest.json'; write_json(cm,{'clips':[c]})
        p=dict(plan,title=d['title'],hook=d['hook'],description=d['title']+' — trecho de gameplay de Fortnite.',layout=d['layout'],source_file=dest.name,duration_seconds=b-a,events=[dict(type=e['event_type'],seconds=e['timestamp_seconds']-start) for e in c['events']]); p['visual_style']={k:d[k] for k in ('accent','text_color','background','font_size','font','top','bottom') if k in d}; cr=out/'creative_manifest.json'; write_json(cr,{'source_manifest':str(cm),'plans':[p]})
        edits=execute([sys.executable,'-u',str(ROOT/'auto_editor_v1_1.py'),'--manifest',str(cm),'--layout',d['layout']],'edits_manifest.json')
        final=execute([sys.executable,'-u',str(ROOT/'final_composer_v1_1.py'),'--creative',str(cr),'--edits',str(edits),'--mode',d['mode'],'--layout',d['layout']],'final_manifest.json'); report['final_manifests']=[str(final)]; report['status']='completed'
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
    with sqlite3.connect(WORK/'reviews.sqlite3') as db:
        db.execute('CREATE TABLE IF NOT EXISTS presets (name TEXT PRIMARY KEY, data TEXT NOT NULL)')
        return [dict(name=n,**json.loads(d)) for n,d in db.execute('SELECT name,data FROM presets ORDER BY name')]

class Handler(BaseHTTPRequestHandler):
    def send(self,data,code=200,kind='application/json'):
        b=(json.dumps(data,ensure_ascii=False) if kind=='application/json' else data).encode();self.send_response(code);self.send_header('Content-Type',kind+'; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def do_GET(self):
        if self.path=='/presets': return self.send(presets())
        if urlsplit(self.path).path=='/visual-asset': return self.visual_asset()
        if urlsplit(self.path).path=='/edit-info': return self.edit_info()
        if self.path=='/gallery': self.send([{k:v for k,v in r.items() if k not in ('path','manifest')} for r in gallery_rows()])
        elif urlsplit(self.path).path=='/media': self.media()
        elif self.path=='/': self.send(PAGE.replace('TOKEN_VALUE',TOKEN),kind='text/html')
        elif self.path=='/catalog': self.send([{'name':v.name,'analyses':[p.parent.name for p in sorted((WORK/'analysis'/v.stem).glob('*/analysis_manifest.json'),reverse=True)]} for v in inventory()])
        elif self.path=='/state':
            with LOCK: snapshot=dict(job)
            self.send({'job':snapshot,'reports':reports(),'queue':queue_rows()})
        else: self.send({},404)
    def do_POST(self):
        if self.headers.get('X-Token')!=TOKEN: return self.send({'message':'Não autorizado'},403)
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
            args+=['--max-clips',str(count)]+([] if 'combat' in d else ['--no-combat'])+([] if 'zoom' in d else ['--static'])
        except (ValueError,KeyError,StopIteration,AssertionError): return self.send({'message':'Configuração inválida'},400)
        with queue_db() as db:
            db.execute('INSERT INTO production_queue(video,preset,args,status,created) VALUES (?,?,?,?,?)',(v.name,d.get('preset',[''])[0],json.dumps(args),'queued',datetime.now().isoformat(timespec='seconds')))
        self.send({'message':'Produção adicionada à fila'})
    def preset_save(self):
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<10000: raise ValueError('Pedido inválido')
            d={k:v[0] for k,v in parse_qs(self.rfile.read(n).decode()).items()}; name=d['preset_name'].strip()
            if not 0<len(name)<=60 or d['layout'] not in ('central','blur','hibrido'): raise ValueError('Nome ou layout inválido')
            data=dict(layout=d['layout'],style=validate_style(d))
            presets()
            with sqlite3.connect(WORK/'reviews.sqlite3') as db:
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
            self.send(dict(duration=clip['duration_seconds'],title=plan['title'],hook=plan['hook'],layout=next(v['layout'] for v in final['videos'] if v['clip_id']==row['clip_id']),mode=final['mode']))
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
            a,b=float(d['start']),float(d['end'])
            if not (math.isfinite(a) and math.isfinite(b) and 0<=a<b<=float(clip['duration_seconds']) and b-a>=1): raise ValueError('Intervalo inválido (mínimo 1 segundo)')
            if d['layout'] not in ('central','blur','hibrido') or d['mode'] not in ('editorial','gameplay') or not 0<len(d['title'])<=120 or not 0<len(d['hook'])<=100: raise ValueError('Configuração inválida')
            for k in ('accent','text_color','background'):
                if not re.fullmatch(r'#[0-9a-fA-F]{6}',d[k]): raise ValueError('Cor inválida')
            if not 24<=int(d['font_size'])<=76: raise ValueError('Tamanho inválido')
            for k,exts in [('font',('.ttf','.otf')),('top',('.png','.jpg','.jpeg')),('bottom',('.png','.jpg','.jpeg'))]:
                if k in d:
                    name=d[k]
                    if not re.fullmatch(r'[a-f0-9]{32}\.[a-z]+',name) or Path(name).suffix not in exts or not (WORK/'visual_assets'/name).is_file(): raise ValueError('Asset inválido')
            with LOCK:
                if job['status']=='running': return self.send({'message':'Já existe uma execução ativa'},409)
                job.update(status='running',log=''); threading.Thread(target=revision_worker,args=(row,plan,clip,source,d,a,b),daemon=True).start()
            self.send({'message':'Reedição iniciada. Acompanhe em Execução e atualize a galeria ao concluir.'})
        except Exception as e: self.send({'message':str(e)},400)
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
    WORK.mkdir(exist_ok=True);server=ThreadingHTTPServer(('127.0.0.1',8765),Handler)
    with queue_db() as db: db.execute("UPDATE production_queue SET status='interrupted' WHERE status='running'")
    threading.Thread(target=queue_loop,daemon=True).start()
    url='http://127.0.0.1:8765';print('Painel:',url,flush=True);webbrowser.open(url);server.serve_forever()
