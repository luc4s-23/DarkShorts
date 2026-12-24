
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
$('reloadGallery').onclick=gallery;init().then(refresh);gallery();loadExports();loadStorage();setInterval(refresh,2000);setInterval(loadStorage,15000);