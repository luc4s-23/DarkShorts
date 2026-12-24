
const token='TOKEN_VALUE';let catalog=[];const $=id=>document.getElementById(id);function options(){const v=catalog.find(x=>x.name===$('video').value);$('source').replaceChildren(new Option('Nova análise','new'));for(const a of v?.analyses||[])$('source').add(new Option(a,a));}async function init(){catalog=await (await fetch('/catalog')).json();$('video').replaceChildren();$('numGames').textContent=catalog.length;for(const v of catalog)$('video').add(new Option(v.name,v.name));options();} $('video').onchange=options;let lastHistoryKey='';async function refresh(){try{const d=await(await fetch('/state')).json();$('status').textContent=translate(d.job.status);$('numRuns').textContent=d.reports.length;$('log').textContent=d.job.log;$('start').disabled=!catalog.length;renderQueue(d.queue||[],!!d.queue_paused);const historyKey=JSON.stringify(d.reports);if(historyKey===lastHistoryKey)return;lastHistoryKey=historyKey;$('history').replaceChildren();for(const r of d.reports){const tr=document.createElement('tr');for(const k of ['run','video','status','outputs']){const td=document.createElement('td');td.textContent=k==='status'?translate(r[k]):r[k];tr.append(td)}$('history').append(tr)}}catch(e){$('message').textContent=String(e)}}$('f').onsubmit=async e=>{e.preventDefault();$('start').disabled=true;try{const r=await fetch('/start',{method:'POST',headers:{'X-Token':token},body:new URLSearchParams(new FormData(e.target))});$('message').textContent=(await r.json()).message;await refresh()}catch(e){$('message').textContent=String(e)}};let queuePaused=false, queueBusy=false, lastQueueKey='';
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
let galleryPage=0,posterObserver=null,deleteBusy=false;
const GALLERY_PAGE_SIZE=12;
function observePoster(v,r){
 const url='/thumbnail?id='+encodeURIComponent(r.id);
 if(!posterObserver){v.poster=url;return}
 v.dataset.poster=url;posterObserver.observe(v);
}
function preparePosters(){
 if(posterObserver)posterObserver.disconnect();
 posterObserver=typeof IntersectionObserver==='undefined'?null:new IntersectionObserver(entries=>{
  for(const {target,isIntersecting} of entries)if(isIntersecting){target.poster=target.dataset.poster;posterObserver.unobserve(target)}
 },{root:null,rootMargin:'180px'});
}
async function deleteShort(r,button,video){
 if(deleteBusy||exporting)return;
 if(!confirm('Excluir definitivamente apenas este MP4 final?\n\n'+r.file+'\n\nO histórico, a gameplay original, os recortes, as outras versões e as cópias já exportadas permanecem. Não há lixeira.'))return;
 deleteBusy=true;button.disabled=true;
 // Release the browser handle before unlink on Windows.
 video.pause();video.removeAttribute('src');video.load();
 if(editing===r.id){++editorRequest;stopSelection();sourceVideo.removeAttribute('src');sourceVideo.load();$('editVideo').pause();$('editVideo').removeAttribute('src');$('editVideo').load();$('editor').hidden=true;editing=null;}
 try{
  const result=await postJson('/delete-short',{id:r.id,confirm:true});
  selectedExports.delete(r.id);
  await gallery();await loadStorage();
  $('galleryMsg').textContent=result.message;
 }catch(e){video.src='/media?id='+encodeURIComponent(r.id);$('galleryMsg').textContent=String(e)}
 finally{deleteBusy=false;button.disabled=false}
}
async function loadDeleted(){
 try{const res=await fetch('/deleted-shorts');if(!res.ok)throw Error('Histórico indisponível');
 const records=await res.json();$('deletedCount').textContent='('+records.length+')';$('deletedRows').replaceChildren();
 for(const r of records){const tr=document.createElement('tr');for(const val of [r.title+' · '+r.file,r.run,r.review,r.deleted_at.replace('T',' '),bytesHuman(r.size_bytes)])healthCell(tr,val);$('deletedRows').append(tr)}
 $('deletedMsg').textContent=records.length?'Os arquivos finais foram removidos manualmente. Os registros continuam no banco.':'Nenhum Short excluído manualmente.';
 }catch(e){$('deletedMsg').textContent=String(e)}
}

const eligible=r=>r.review==='Aprovado'&&!r.exported;
function updateExportControls(){
 const ids=new Set(galleryData.filter(eligible).map(r=>r.id));
 for(const id of selectedExports)if(!ids.has(id))selectedExports.delete(id);
 $('exportSelected').disabled=exporting||selectedExports.size===0||selectedExports.size>100;
 $('exportAndDownload').disabled=$('exportSelected').disabled;
 $('exportSelected').textContent='Exportar selecionados ('+selectedExports.size+')';
 $('selectApproved').disabled=exporting||ids.size===0;
 $('clearSelection').disabled=exporting||selectedExports.size===0;
 $('exportStats').textContent=ids.size+' aprovado(s) disponível(is) para exportar · '+selectedExports.size+' selecionado(s)';
}
$('selectApproved').onclick=()=>{selectedExports=new Set(galleryData.filter(eligible).slice(0,100).map(r=>r.id));renderGallery()};
$('clearSelection').onclick=()=>{selectedExports.clear();renderGallery()};
$('galleryFilter').onchange=()=>{galleryPage=0;renderGallery(true)};
$('galleryPrev').onclick=()=>{galleryPage--;renderGallery(true)};
$('galleryNext').onclick=()=>{galleryPage++;renderGallery(true)};
$('exportSelected').onclick=()=>sendExport([...selectedExports]);
$('exportAndDownload').onclick=()=>sendExport([...selectedExports],true);
async function postJson(path,data){
 const res=await fetch(path,{method:'POST',headers:{'X-Token':token,'Content-Type':'application/json'},body:JSON.stringify(data)});
 const d=await res.json();if(!res.ok)throw Error(d.message||'Operação não concluída');return d;
}
async function sendExport(ids,download=false){
 if(exporting||!ids.length)return;
 exporting=true;updateExportControls();$('galleryMsg').textContent='Copiando vídeos e preparando textos...';
 try{
   const result=await postJson('/export',{ids});selectedExports.clear();
   $('publicationNetwork').value='';$('publicationFilter').value='all';$('publicationSearch').value='';
   await gallery();await loadExports();await loadStorage();
   $('galleryMsg').textContent=result.message+' Confira em Exportações.';
   $('exportMsg').textContent=result.message;
   $('exportSection').scrollIntoView({behavior:'smooth'});
   if(download){
     // A same-origin, attachment response starts one browser download. The
     // visible ZIP link is always available if the browser blocks auto-start.
     const link=zipLink(result.package);document.body.append(link);link.click();link.remove();
     $('exportMsg').textContent=result.message+' Se o download não iniciar, use Baixar lote em ZIP.';
   }
 }catch(e){$('galleryMsg').textContent=String(e)}
 finally{exporting=false;updateExportControls()}
}
function galleryFilter(r){
 const f=$('galleryFilter').value;
 return f==='all'||(f==='available'&&eligible(r))||(f==='exported'&&r.exported)||(f==='published'&&Object.keys(r.publications||{}).length>0)||r.review===f;
}
function renderGallery(resetScroll=false){
 preparePosters();$('gallery').replaceChildren();updateExportControls();
 const filtered=galleryData.filter(galleryFilter),pages=Math.max(1,Math.ceil(filtered.length/GALLERY_PAGE_SIZE));
 galleryPage=Math.max(0,Math.min(galleryPage,pages-1));
 const rows=filtered.slice(galleryPage*GALLERY_PAGE_SIZE,(galleryPage+1)*GALLERY_PAGE_SIZE);
 $('galleryPrev').disabled=galleryPage===0;$('galleryNext').disabled=galleryPage+1>=pages;
 $('galleryPage').textContent='Página '+(galleryPage+1)+' de '+pages+' · '+filtered.length+' Shorts';
 if(resetScroll)$('galleryScroll').scrollTop=0;
 for(const r of rows){
  const card=document.createElement('div');card.className='tile';
  const title=document.createElement('strong');title.textContent=r.title;card.append(title);
  const v=document.createElement('video');v.controls=true;v.playsInline=true;v.preload='none';v.src='/media?id='+encodeURIComponent(r.id);card.append(v);observePoster(v,r);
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
   status.textContent=r.review+(r.exported?' · Exportado':'')+(r.publication_draft?' · Texto personalizado':'')+(Object.keys(r.publications||{}).length?' · Postagem registrada':'');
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
  if(!r.exported){const textEdit=document.createElement('button');textEdit.textContent='Texto de publicação';textEdit.onclick=()=>openPublication(r);choices.append(textEdit);}
  const del=document.createElement('button');del.textContent='Excluir Short';del.className='danger';del.onclick=()=>deleteShort(r,del,v);choices.append(del);
  syncCard();$('gallery').append(card);
 }
 if(!rows.length){const p=document.createElement('p');p.textContent='Nenhum Short corresponde ao filtro.';$('gallery').append(p)}
}
async function gallery(){
 try{const res=await fetch('/gallery');if(!res.ok)throw Error('Não foi possível atualizar a galeria');
 galleryData=await res.json();$('numVideos').textContent=galleryData.length;renderGallery();$('galleryMsg').textContent='';await loadDeleted();
 }catch(e){$('galleryMsg').textContent=String(e)}
}
function downloadLink(label,pkg,id,kind){
 const a=document.createElement('a');a.className='download-link';a.textContent=label;
 a.href='/export-download?'+new URLSearchParams({package:pkg,id,kind});a.download='';return a;
}
let publicationEditing=null,publicationBusy=false,publicationRequest=0;
const publicationDialog=$('publicationDialog');
function updatePublicationFields(disabled){
 for(const id of ['publicationTitle','publicationDescription','publicationTags','savePublication','resetPublication'])$(id).disabled=disabled;
 $('closePublication').disabled=publicationBusy;
}
function publicationCount(){
 const tags=$('publicationTags').value.trim();
 $('publicationCount').textContent=$('publicationDescription').value.length+'/2000 caracteres · '+(tags?tags.split(/\s+/).length:0)+' hashtags (máximo 25)';
}
for(const id of ['publicationDescription','publicationTags'])$(id).oninput=publicationCount;
async function openPublication(r){
 if(publicationBusy)return;
 const request=++publicationRequest;publicationEditing=r.id;
 $('publicationForm').reset();$('publicationOrigin').textContent=r.title;
 $('publicationMsg').textContent='Carregando texto…';updatePublicationFields(true);
 if(!publicationDialog.open)publicationDialog.showModal();
 try{
  const res=await fetch('/publication-text?id='+encodeURIComponent(r.id));const d=await res.json();
  if(request!==publicationRequest)return;
  if(!res.ok)throw Error(d.message);
  $('publicationTitle').value=d.title;$('publicationDescription').value=d.description;$('publicationTags').value=d.hashtags.join(' ');publicationCount();
  updatePublicationFields(!!d.locked);
  $('publicationMsg').textContent=d.locked?'Este Short já foi exportado. O lote não será alterado.':d.custom?'Texto personalizado salvo neste Short.':'Texto automático. Personalize antes de exportar.';
 }catch(e){if(request===publicationRequest)$('publicationMsg').textContent=String(e)}
}
$('closePublication').onclick=()=>{if(!publicationBusy)publicationDialog.close()};
publicationDialog.oncancel=e=>{if(publicationBusy)e.preventDefault()};
publicationDialog.onclose=()=>{publicationRequest++;publicationEditing=null};
async function submitPublication(reset){
 if(publicationBusy||!publicationEditing)return;
 if(reset&&!confirm('Restaurar o título, a descrição e as hashtags automáticos?'))return;
 const key=publicationEditing;
 publicationBusy=true;updatePublicationFields(true);$('publicationMsg').textContent='Salvando…';
 try{
  const result=await postJson('/publication-text',{id:key,reset,title:$('publicationTitle').value,description:$('publicationDescription').value,hashtags:$('publicationTags').value});
  publicationBusy=false;
  if(reset){const r=galleryData.find(x=>x.id===key);if(r)await openPublication(r)}
  else{publicationDialog.close();$('galleryMsg').textContent=result.message}
  await gallery();if(!reset)$('galleryMsg').textContent=result.message;
 }catch(e){$('publicationMsg').textContent=String(e);updatePublicationFields(false)}
 finally{publicationBusy=false;$('closePublication').disabled=false}
}
$('publicationForm').onsubmit=e=>{e.preventDefault();submitPublication(false)};
$('resetPublication').onclick=()=>submitPublication(true);
function zipLink(packageName){
 const a=document.createElement('a');a.className='download-link zip-link';a.textContent='Baixar lote em ZIP';
 a.href='/export-zip?'+new URLSearchParams({package:packageName});a.download='';return a;
}
let exportView={packages:[],platforms:[]};
function hasPublication(item,network){
 const posts=item.publications||{};
 return network?!!posts[network]:Object.keys(posts).length>0;
}
function matchesPublication(item,network,status,query){
 if(status==='posted'&&!hasPublication(item,network))return false;
 if(status==='pending'&&hasPublication(item,network))return false;
 if(status==='missing'&&item.available)return false;
 const searchable=[item.title,item.description,...(item.hashtags||[])].join(' ').toLocaleLowerCase('pt-BR');
 return !query||searchable.includes(query);
}
function renderExports(){
 const data=exportView,network=$('publicationNetwork').value,status=$('publicationFilter').value,query=$('publicationSearch').value.trim().toLocaleLowerCase('pt-BR');
 $('exportHistory').replaceChildren();
 const all=data.packages.flatMap(p=>p.items),posted=all.filter(i=>hasPublication(i,network)).length;
 const shown=all.filter(i=>matchesPublication(i,network,status,query)).length;
 $('publicationSummary').textContent=shown+' de '+all.length+' itens · '+posted+' com registro'+(network?' em '+network:' em ao menos uma rede')+' · '+(all.length-posted)+' sem registro'+(network?' nessa rede':'');
 if(!data.packages.length){$('exportHistory').textContent='Nenhum lote exportado ainda.';return}
 if(!shown){$('exportHistory').textContent='Nenhum Short corresponde ao filtro.';return}
 for(const pkg of data.packages){
    const visible=pkg.items.filter(i=>matchesPublication(i,network,status,query));
    if(!visible.length)continue;
    const box=document.createElement('article');box.className='export-package';
    const head=document.createElement('div');head.className='export-head';
    const label=document.createElement('div');const title=document.createElement('strong');title.textContent=pkg.created_at.replace('T',' ')+' · '+visible.length+' de '+pkg.count+' Short(s)';
    const detail=document.createElement('small');detail.textContent=pkg.package+' · '+(pkg.size_bytes/1048576).toFixed(1)+' MiB disponíveis';label.append(title,detail);head.append(label);
    const open=document.createElement('button');open.textContent='Abrir pasta';open.onclick=async()=>{try{$('exportMsg').textContent=(await postJson('/open-export',{package:pkg.package})).message}catch(e){$('exportMsg').textContent=String(e)}};
    head.append(open,downloadLink('Manifesto',pkg.package,'','manifest'));
    if(pkg.items.length&&pkg.items.every(i=>i.available)){const zip=zipLink(pkg.package);zip.title='Inclui todos os vídeos, textos e manifesto do lote, mesmo os ocultos pelo filtro';head.append(zip)}
    else{const zip=document.createElement('button');zip.textContent='ZIP indisponível';zip.disabled=true;zip.title='Há arquivos incompletos no lote';head.append(zip)}
    box.append(head);
    for(const item of visible){
     const entry=document.createElement('div');entry.className='export-entry';
     const name=document.createElement('strong');name.textContent=item.title;entry.append(name);
     const actions=document.createElement('div');actions.className='queue-actions';
     if(item.video_available)actions.append(downloadLink('Baixar MP4',pkg.package,item.video_id,'video'));
     if(item.text_available)actions.append(downloadLink('Baixar texto',pkg.package,item.video_id,'text'));
     const caption=[item.title,item.description,(item.hashtags||[]).join(' ')].filter(Boolean).join('\n\n');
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
}
async function loadExports(){
 try{
  const r=await fetch('/exports');if(!r.ok)throw Error('Não foi possível carregar as exportações');
  exportView=await r.json();$('exportFolder').textContent=exportView.folder;renderExports();
 }catch(e){$('exportMsg').textContent=String(e)}
}
$('reloadExports').onclick=loadExports;
$('publicationNetwork').onchange=renderExports;
$('publicationFilter').onchange=renderExports;
$('publicationSearch').oninput=renderExports;
let storageLoading=false,lastStorageRowsKey=null;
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
  const target=$('storageRows');
  const filter=$('storageFilter').value;
  const view=d.projects.filter(p=>filter==='all'||(filter==='archived'?p.archived:!p.archived)),rowsKey=JSON.stringify(view);
  if(rowsKey!==lastStorageRowsKey){lastStorageRowsKey=rowsKey;target.replaceChildren();
  for(const p of view){
    const tr=document.createElement('tr');
    for(const value of [p.name,bytesHuman(p.size_bytes),p.archived?'Arquivada':p.pinned?'Ativa (fixada)':'Ativa',p.approved+'/'+p.shorts+' aprovados'+(p.deleted?' · '+p.deleted+' excluído(s)':''),p.reason,p.cleanup_bytes?bytesHuman(p.cleanup_bytes):p.cleanup_reason]){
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
const sourceVideo=$('sourceVideo');
let selectionPlaying=false, previewAnimation=0, lastPreviewFrame=-Infinity;
const sourceReady=()=>sourceVideo.readyState>=2&&sourceVideo.videoWidth>0&&!sourceVideo.error;
const clamp=(n,a,b)=>Math.max(a,Math.min(b,n));
const mediaTime=()=>Number.isFinite(sourceVideo.currentTime)?clamp(sourceVideo.currentTime,0,clipDuration):0;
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
 if(clipDuration>0&&clipDuration<1)$('keepTrim').checked=true;
 $('keepTrim').disabled=clipDuration<1;
 const keep=$('keepTrim').checked;
 for(const id of ['trimStart','trimEnd','trimFullEnd','startRange','endRange'])$(id).disabled=keep||clipDuration<1;
 if(keep){$('trimStart').value='0';$('trimEnd').value=String(clipDuration);}
 const interval=durationInterval(),status=$('trimStatus');
 status.style.color=interval.error?'#fca5a5':'#a7f3d0';
 status.textContent=interval.error||(interval.keep?'Duração preservada: '+trimFmt(clipDuration)+' s.':'Nova duração: '+trimFmt(interval.end-interval.start)+' s.'+(interval.snapped?' O final arredondado será ajustado ao último instante disponível.':''));
 if(!interval.error){
  $('startRange').value=String(interval.start);$('endRange').value=String(interval.end);
  $('timelineSelection').style.left=100*interval.start/clipDuration+'%';
  $('timelineSelection').style.width=100*(interval.end-interval.start)/clipDuration+'%';
 }
 $('timelineSelection').classList.toggle('invalid',!!interval.error);
 $('playSelection').disabled=!!interval.error||!sourceReady();
 drawVisualPreview();
 return interval;
}
$('keepTrim').onchange=()=>{stopSelection();updateTrim()};
$('trimStart').oninput=$('trimEnd').oninput=()=>{stopSelection();updateTrim()};
$('trimFullEnd').onclick=()=>{stopSelection();$('trimEnd').value=String(clipDuration);updateTrim()};
$('resetTrim').onclick=()=>{stopSelection();$('keepTrim').checked=true;updateTrim();seekSource(0)};
function stopSelection(){selectionPlaying=false;sourceVideo.pause();$('playSelection').textContent='Reproduzir recorte'}
function seekSource(seconds){if(sourceVideo.readyState<1)return;sourceVideo.currentTime=clamp(seconds,0,Math.min(clipDuration,Number.isFinite(sourceVideo.duration)?sourceVideo.duration:clipDuration));updatePlayhead()}
function setBoundary(which,value){
 if(clipDuration<1)return;
 stopSelection();
 let a=Number($('trimStart').value),b=Number($('trimEnd').value);
 if(!Number.isFinite(a)||!Number.isFinite(b)||a<0||b>clipDuration||b-a<1-1e-8){a=0;b=clipDuration}
 // A slider cannot accidentally cross the opposite handle.
 $('keepTrim').checked=false;
 if(which==='start'){a=clamp(Math.round(value*1000)/1000,0,b-1);$('trimStart').value=String(a);$('trimEnd').value=String(b)}
 else{b=clamp(value===clipDuration?clipDuration:Math.round(value*1000)/1000,a+1,clipDuration);$('trimStart').value=String(a);$('trimEnd').value=String(b)}
 updateTrim();seekSource(which==='start'?a:b);
}
$('startRange').oninput=()=>setBoundary('start',Number($('startRange').value));
$('endRange').oninput=()=>setBoundary('end',Number($('endRange').value));
$('markStart').onclick=()=>setBoundary('start',mediaTime());
$('markEnd').onclick=()=>setBoundary('end',mediaTime());
$('playhead').oninput=()=>{stopSelection();seekSource(Number($('playhead').value))};
$('previewHook').onclick=()=>{const range=durationInterval();if(!range.error){stopSelection();seekSource(range.start)}};
$('playSelection').onclick=async()=>{
 if(selectionPlaying){stopSelection();return}
 const range=durationInterval();if(range.error||!sourceReady())return;
 selectionPlaying=true;seekSource(range.start);$('playSelection').textContent='Pausar recorte';
 try{await sourceVideo.play()}catch(e){stopSelection();$('previewHint').textContent='Não foi possível reproduzir. Use os controles do vídeo original.'}
};
function updatePlayhead(){
 const t=mediaTime();$('playhead').value=String(t);$('playheadLabel').textContent=trimFmt(t)+' s';
 $('timelineCursor').style.left=(clipDuration?100*t/clipDuration:0)+'%';
}
function updateSourceControls(){
 const ready=sourceReady();
 for(const id of ['playhead','previewHook'])$(id).disabled=!ready;
 for(const id of ['markStart','markEnd'])$(id).disabled=!ready||clipDuration<1;
 $('playSelection').disabled=!ready||!!durationInterval().error;
}
function renderTimeline(events){
 for(const id of ['playhead','startRange','endRange'])$(id).max=String(clipDuration);
 $('timelineDuration').textContent='Duração disponível: '+trimFmt(clipDuration)+' s';
 $('timelineEnd').textContent=trimFmt(clipDuration)+' s';
 $('timelineEvents').replaceChildren();$('eventLinks').replaceChildren();
 for(const e of events||[]){
  if(!(Number.isFinite(e.seconds)&&e.seconds>=0&&e.seconds<clipDuration))continue;
  const marker=document.createElement('span');marker.className='event-marker '+e.type;marker.style.left=100*e.seconds/clipDuration+'%';$('timelineEvents').append(marker);
  const btn=document.createElement('button');btn.type='button';btn.className='event-chip '+e.type;btn.textContent=e.label+' · '+trimFmt(e.seconds)+' s';btn.onclick=()=>{stopSelection();seekSource(e.seconds)};$('eventLinks').append(btn);
 }
 if(!$('eventLinks').childNodes.length)$('eventLinks').textContent='Sem eventos de OCR neste recorte.';
 updatePlayhead();updateSourceControls();
}
function previewTick(now){
 previewAnimation=0;
 if(sourceVideo.paused||sourceVideo.ended)return;
 const range=durationInterval();
 if(selectionPlaying&&(!range.error&&mediaTime()>=range.end)){
  stopSelection();seekSource(range.end);drawVisualPreview();return;
 }
 if(now-lastPreviewFrame>=66){lastPreviewFrame=now;updatePlayhead();drawVisualPreview()}
 previewAnimation=requestAnimationFrame(previewTick);
}
sourceVideo.addEventListener('play',()=>{$('editVideo').pause();if(!previewAnimation)previewAnimation=requestAnimationFrame(previewTick)});
sourceVideo.addEventListener('pause',()=>{selectionPlaying=false;$('playSelection').textContent='Reproduzir recorte';updatePlayhead();drawVisualPreview()});
sourceVideo.addEventListener('ended',stopSelection);
for(const event of ['loadeddata','seeked','timeupdate','error'])sourceVideo.addEventListener(event,()=>{
 const range=durationInterval();if(selectionPlaying&&!range.error&&mediaTime()>=range.end){stopSelection();seekSource(range.end)}
 updatePlayhead();updateSourceControls();drawVisualPreview();
});
$('editVideo').addEventListener('play',stopSelection);
async function openEditor(r){
 if(editSubmitting)return;
 const request=++editorRequest;
 try{
  const res=await fetch('/edit-info?id='+encodeURIComponent(r.id));const d=await res.json();if(request!==editorRequest)return;if(!res.ok)throw Error(d.message);
  stopSelection();sourceVideo.removeAttribute('src');sourceVideo.load();$('editVideo').pause();
  editing=r.id;clipDuration=Number(d.duration);
  if(!Number.isFinite(clipDuration)||clipDuration<=0)throw Error('Duração do recorte indisponível.');
  const f=$('editForm');f.reset();savedAssets={};$('editorPreset').value='';$('keepTrim').checked=true;
  $('trimLimit').textContent='Os segundos se referem ao recorte original, não à partida inteira. Use os marcadores, os controles ou informe os tempos.';
  renderTimeline(d.events);
  f.elements.title.value=d.title;f.elements.hook.value=d.hook;f.elements.layout.value=d.layout;f.elements.mode.value=d.mode==='gameplay'?'gameplay':'editorial';
  $('hookDuration').value=String(d.hook_duration_seconds??3);
  $('editName').textContent=r.file;$('editVideo').poster='/thumbnail?id='+encodeURIComponent(r.id);$('editVideo').src='/media?id='+encodeURIComponent(r.id);$('editor').hidden=false;resetVisualPreview();
  const style=d.visual_style||{};for(const k of ['accent','text_color','background','font_size'])if(style[k]!==undefined)f.elements[k].value=style[k];
  restoreVisualAssets(style);
  updateTrim();sourceVideo.src='/edit-source?id='+encodeURIComponent(r.id);sourceVideo.load();$('editor').scrollIntoView();$('editMsg').textContent='Edite o recorte original. A nova renderização não substitui a versão anterior.';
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
ctx.setTransform(.5,0,0,.5,0,0);
let previewImages={}, previewFont='Arial', previewEpoch=0;
function drawVisualPreview(){
 const f=$('editForm').elements, layout=f.layout.value, editorial=f.mode.value==='editorial';
 const bg=f.background.value, accent=f.accent.value, color=f.text_color.value;
 ctx.fillStyle=layout==='hibrido'&&editorial?bg:'#101827';ctx.fillRect(0,0,1080,1920);
 const y=layout==='hibrido'?300:layout==='blur'?656:0, h=layout==='hibrido'?1320:layout==='blur'?608:1920;
 if(sourceReady()){
  const vw=sourceVideo.videoWidth,vh=sourceVideo.videoHeight;
  const cover=(x,py,w,ph)=>{const ratio=Math.max(w/vw,ph/vh),sw=w/ratio,sh=ph/ratio;ctx.drawImage(sourceVideo,(vw-sw)/2,(vh-sh)/2,sw,sh,x,py,w,ph)};
  if(layout==='blur'){
   ctx.save();ctx.filter='blur(24px)';cover(-30,-30,1140,1980);ctx.restore();
   const scale=Math.min(1080/vw,1920/vh),w=vw*scale,ph=vh*scale;ctx.drawImage(sourceVideo,(1080-w)/2,(1920-ph)/2,w,ph);
  }else cover(0,y,1080,h);
  $('previewHint').textContent='Prévia aproximada; zooms de evento e acabamento de texto são aplicados na renderização.';
 }else{
  ctx.fillStyle='#344653';ctx.fillRect(0,y,1080,h);
  ctx.fillStyle='#b5c4d4';ctx.font='42px Arial';ctx.textAlign='center';ctx.textBaseline='top';ctx.fillText('ÁREA DA GAMEPLAY',540,y+h/2-22);
  $('previewHint').textContent=sourceVideo.error?'Prévia do arquivo indisponível; os campos de tempo continuam utilizáveis.':'Aguardando o recorte original.';
 }
 if(!editorial)return;
 if(layout==='hibrido'){for(const [key,py] of [['topAsset',0],['bottomAsset',1620]])if(previewImages[key])ctx.drawImage(previewImages[key],0,py,1080,300);}
 function textLines(lines,size,py,ink,gap=8){ctx.font=size+'px '+previewFont;ctx.textAlign='center';ctx.textBaseline='top';const widths=lines.map(t=>ctx.measureText(t).width), w=Math.max(...widths,0);ctx.fillStyle=bg;ctx.globalAlpha=.85;ctx.fillRect(540-w/2-10,py-10,w+20,lines.length*(size+gap)-gap+20);ctx.globalAlpha=1;ctx.fillStyle=ink;lines.forEach((t,i)=>ctx.fillText(t,540,py+i*(size+gap),900));}
 const range=durationInterval(), t=mediaTime(), seconds=Number($('hookDuration').value);
 const showHook=seconds>0&&(range.error||!sourceReady()||(t>=range.start-0.001&&t<Math.min(range.end,range.start+seconds)));
 const hook=showHook?f.hook.value.toUpperCase().trim():'';
 function linesFor(size){ctx.font=size+'px '+previewFont;let lines=[], line='';for(let word of hook.split(/\s+/)){while(ctx.measureText(word).width>900&&word.length>1){if(line){lines.push(line);line=''}let j=1;while(j<word.length&&ctx.measureText(word.slice(0,j+1)).width<=900)j++;lines.push(word.slice(0,j));word=word.slice(j)}if(line&&ctx.measureText(line+' '+word).width>900){lines.push(line);line=word}else line+=(line?' ':'')+word}if(line)lines.push(line);return lines}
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
function restoreVisualAssets(style){
 savedAssets={};
 const epoch=previewEpoch;
 for(const [id,k] of [['fontAsset','font'],['topAsset','top'],['bottomAsset','bottom']]){
  $(id).value='';if(!style[k])continue;
  savedAssets[k]=style[k];const url='/visual-asset?name='+encodeURIComponent(style[k]);
  if(k==='font'){
   const name='SavedFont'+epoch;
   new FontFace(name,'url('+url+')').load().then(face=>{if(epoch===previewEpoch&&!$(id).files[0]&&savedAssets[k]===style[k]){document.fonts.add(face);previewFont=name;drawVisualPreview()}}).catch(()=>{if(epoch===previewEpoch)$('presetMsg').textContent='Fonte anterior não disponível para prévia.'});
  }else{
   const img=new Image();img.onload=()=>{if(epoch===previewEpoch&&!$(id).files[0]&&savedAssets[k]===style[k]){previewImages[id]=img;drawVisualPreview()}};img.src=url;
  }
 }
}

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
// V1.5: on-demand read-only project diagnostics.
function durationHuman(value){
 if(typeof value!=='number'||!Number.isFinite(value)||value<0)return '—';
 if(value<60)return value.toLocaleString('pt-BR',{maximumFractionDigits:1})+' s';
 const total=Math.round(value),h=Math.floor(total/3600),m=Math.floor((total%3600)/60),sec=total%60;
 return (h?h+' h ':'')+m+' min '+sec+' s';
}
function healthCell(row,value){
 const cell=document.createElement('td');cell.textContent=String(value??'—');row.append(cell);
}
function renderHealth(data){
 const {database:db,storage:space,audit:check,runtime}=data;
 $('maintenanceResults').hidden=false;
 $('healthDB').textContent=({ok:'Íntegro',warning:'Atenção',error:'Falha'})[db.status]||db.status;
 $('healthDB').dataset.level=db.status;$('healthDBDetail').textContent=db.detail;
 $('healthDisk').textContent=bytesHuman(space.free_bytes);
 $('healthDisk').dataset.level=space.level;
 $('healthDiskDetail').textContent=bytesHuman(space.total_bytes)+' no volume · '+({ok:'Espaço disponível',warning:'Atenção ao espaço livre',critical:'Pouco espaço para novas produções'})[space.level];
 $('healthIssues').textContent=check.issue_count+' ocorrência(s)';
 $('healthIssues').dataset.level=check.issue_count?'warning':'ok';
 const c=check.counts;
 $('healthCounts').textContent=c.readable_finals+'/'+c.final_videos+' finais disponíveis · '+(c.deleted_finals||0)+' excluído(s) manualmente · '+c.complete_exports+'/'+c.export_items+' itens de exportação completos';
 $('healthRuntime').textContent=runtime.os+' · Python '+runtime.python+' · '+(runtime.logical_cpus??'?')+' núcleos lógicos';
 $('healthTools').replaceChildren();
 for(const tool of runtime.tools){const span=document.createElement('span');span.className='health-tool';span.dataset.level=tool.found?'ok':tool.required?'error':'warning';span.textContent=tool.name+': '+(tool.found?'localizado':tool.required?'ausente':'opcional, ausente');$('healthTools').append(span)}
 $('healthStorage').replaceChildren();
 for(const row of space.buckets){
  const line=document.createElement('div');line.className='maintenance-storage-row';
  const label=document.createElement('span');label.textContent=row.label;
  const size=document.createElement('strong');size.textContent=bytesHuman(row.bytes)+' · '+row.files+' arquivo(s)';
  const progress=document.createElement('progress');progress.max=Math.max(1,space.used_workspace_bytes);progress.value=row.bytes;
  progress.setAttribute('aria-label',row.label);line.append(label,size,progress);$('healthStorage').append(line);
 }
 $('healthStorageNote').textContent=bytesHuman(space.used_workspace_bytes)+' no workspace (tamanho lógico). '+space.skipped_links+' links ignorados · '+space.scan_errors+' erros de leitura. Cache intermediário removido pelo Auto-clean não é verificado como arquivo faltante.';
 $('healthIssueSummary').textContent=check.issue_count?('Mostrando '+check.issues.length+' de '+check.issue_count+' ocorrências. Nenhuma correção automática foi aplicada.'):'Nenhuma ocorrência nas referências verificadas.';
 $('healthIssueRows').replaceChildren();
 for(const issue of check.issues){const tr=document.createElement('tr');for(const val of [issue.kind,issue.location,issue.reason])healthCell(tr,val);$('healthIssueRows').append(tr)}
 $('healthTimingSummary').textContent=check.timed_runs+' execução(ões) com medição · '+check.legacy_runs+' sem medição. '+(check.recent.length?'Exibindo as '+check.recent.length+' medições mais recentes.':'Faça uma nova produção ou revisão para registrar tempos.');
 $('healthTimingRows').replaceChildren();
 const names={detector:'Análise',clip_selector:'Recortes',creative:'Roteiro',editor:'Edição',composer:'Composição','voice_engine.py':'Narração'};
 for(const row of check.recent){
  const tr=document.createElement('tr');const stages=Object.entries(row.stages).map(([name,seconds])=>(names[name]||name)+': '+durationHuman(seconds)).join(' · ');
  for(const val of [row.video+' · '+row.run,translate(row.status),durationHuman(row.elapsed_seconds),stages||'—'])healthCell(tr,val);
  $('healthTimingRows').append(tr)
 }
 $('maintenanceStatus').textContent='Verificação concluída: '+data.checked_at.replace('T',' ')+' · '+c.runs+' produções e '+c.export_lots+' lotes consultados.';
}
$('healthCheck').onclick=async()=>{
 const btn=$('healthCheck');btn.disabled=true;$('maintenanceStatus').textContent='Verificando arquivos e SQLite. Aguarde…';
 try{renderHealth(await postJson('/maintenance-health',{}))}
 catch(e){$('maintenanceStatus').textContent=String(e)}
 finally{btn.disabled=false}
};
$('reloadGallery').onclick=gallery;init().then(refresh);gallery();loadExports();loadStorage();setInterval(refresh,2000);setInterval(loadStorage,15000);