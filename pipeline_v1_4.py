"""DarkShorts pipeline 1.4. Run from the project root; preserves all inputs."""
from encoder_engine import MODES
import argparse, json, subprocess, sys, shutil, re
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parent

def load(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    src=p.add_mutually_exclusive_group(required=True); src.add_argument('--video'); src.add_argument('--manifest',type=Path)
    p.add_argument('--mode',choices=['gameplay','editorial','narrado'],default='editorial')
    p.add_argument('--quality',choices=['balanced','strict','legacy'],default='balanced')
    p.add_argument('--max-clips',type=int,default=5); p.add_argument('--layout',choices=['auto','central','blur','hibrido'],default='auto')
    p.add_argument('--voice',default='pt-BR-AntonioNeural'); p.add_argument('--no-combat',action='store_true'); p.add_argument('--static',action='store_true')
    p.add_argument('--encoder',choices=MODES,default='auto'); p.add_argument('--visual-style',type=json.loads); p.add_argument('--queue-run-id',help=argparse.SUPPRESS); a=p.parse_args()
    if a.queue_run_id and not re.fullmatch(r'\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_\d{6}__fila_\d+_[a-f0-9]{8}',a.queue_run_id): p.error('Identificador de execução inválido')
    if a.max_clips<1: p.error('max-clips deve ser positivo')
    scripts=['clip_selector_v1_3.py','creative_agent.py','auto_editor_v1_2.py','final_composer_v1_3.py']+(['voice_engine.py'] if a.mode=='narrado' else [])
    for s in scripts:
        if not (ROOT/s).is_file(): p.error('Modulo ausente: '+s)
    for s in ['ffmpeg','ffprobe']:
        if not shutil.which(s): p.error(s+' ausente no PATH')
    if a.manifest:
        analysis=a.manifest.resolve(); data=load(analysis); video=Path(data['video'])
    else:
        video=Path(a.video)
        if not video.is_file(): video=ROOT/'workspace'/'input'/'gameplays'/video
        video=video.resolve()
    if not video.is_file(): p.error('Video original nao encontrado: '+str(video))
    out=ROOT/'workspace'/'pipeline_runs'/(a.queue_run_id or datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__pipeline_v1.4')); out.mkdir(parents=True)
    report={'version':'1.4','encoder_preference':a.encoder,'visual_style':a.visual_style,'video':str(video),'mode':a.mode,'quality':a.quality,'status':'running','stages':[],'final_manifests':[]}
    def save():
        tmp=out/'pipeline.tmp'; tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(out/'pipeline_manifest.json')
    def run(script,args,expected):
        entry={'module':script,'status':'running'}; report['stages'].append(entry); save(); print('\n=== '+script+' ===',flush=True)
        found=None
        with subprocess.Popen([sys.executable,'-u',str(ROOT/script),*map(str,args)],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',env={**__import__('os').environ,'PYTHONIOENCODING':'utf-8'}) as proc:
            try:
                for line in proc.stdout:
                    print(line,end='',flush=True)
                    if line.startswith('Relatorio:'): found=Path(line.split(':',1)[1].strip()).resolve()
                if proc.wait(): raise RuntimeError(script+' falhou')
            except BaseException:
                proc.terminate(); raise
        if not found or found.name!=expected or not found.is_file(): raise RuntimeError('Relatorio ausente: '+expected)
        entry.update(status='ok',manifest=str(found)); save(); return found
    save()
    try:
        if not a.manifest:
            from darkshorts.media import analyze_gameplay
            entry={'module':'detector','status':'running'}; report['stages'].append(entry); save()
            _,analysis,_=analyze_gameplay(video); analysis=Path(analysis).resolve(); entry.update(status='ok',manifest=str(analysis)); save()
        report['analysis_manifest']=str(analysis); save()
        clips=run(scripts[0],['--encoder',a.encoder,'--manifest',analysis,'--max-clips',a.max_clips,'--quality',a.quality]+([] if a.no_combat else ['--include-combat']),'clips_manifest.json')
        if not load(clips)['clips']:
            report['status']='no_clips'; save(); print('Nenhum clipe elegivel.'); return
        creative=run('creative_agent.py',['--manifest',clips],'creative_manifest.json')
        if a.visual_style:
            data=load(creative)
            for plan in data['plans']: plan['visual_style']=a.visual_style
            creative.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        voice=run('voice_engine.py',['--manifest',creative,'--voice',a.voice],'voice_manifest.json') if a.mode=='narrado' else None
        for plan in load(creative)['plans']:
            cid=plan['clip_id']; layout=plan['layout'] if a.layout=='auto' else a.layout
            edits=run('auto_editor_v1_2.py',['--encoder',a.encoder,'--manifest',clips,'--clip',cid,'--layout',layout]+(['--static'] if a.static else []),'edits_manifest.json')
            final=run('final_composer_v1_3.py',['--encoder',a.encoder,'--creative',creative,'--edits',edits,'--clip',cid,'--mode',a.mode,'--layout',layout]+(['--voice',voice] if voice else []),'final_manifest.json')
            report['final_manifests'].append(str(final)); save()
        report['status']='completed'
    except BaseException as exc:
        report['status']='interrupted' if isinstance(exc,KeyboardInterrupt) else 'failed'; report['error']=str(exc)
        if report['stages'] and report['stages'][-1]['status']=='running': report['stages'][-1]['status']=report['status']
        raise
    finally:
        save(); print('\nPipeline:',out/'pipeline_manifest.json',flush=True)
if __name__=='__main__': main()
