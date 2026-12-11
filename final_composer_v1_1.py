"""Compose existing vertical edits; narration is optional."""
import argparse, json, shutil, subprocess, tempfile, textwrap
from pathlib import Path
from datetime import datetime

def load(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def probe(p):
    return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(p)],text=True))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--creative',type=Path,required=True); p.add_argument('--edits',type=Path,required=True); p.add_argument('--voice',type=Path); p.add_argument('--clip'); p.add_argument('--mode',choices=['gameplay','editorial','narrado'],default='editorial'); p.add_argument('--layout',choices=['central','blur','hibrido']); a=p.parse_args()
    c,e=load(a.creative),load(a.edits)
    if Path(c['source_manifest']).resolve()!=Path(e['source_manifest']).resolve(): p.error('Relatorios de clipes diferentes')
    v=load(a.voice) if a.voice else None
    if a.mode=='narrado' and (not v or Path(v['source_manifest']).resolve()!=a.creative.resolve()): p.error('Informe --voice do mesmo planejamento criativo')
    jobs=[]
    for plan in c['plans']:
        if a.clip and plan['clip_id']!=a.clip: continue
        layout=a.layout or plan['layout']; edit=next((x for x in e['edits'] if x['clip_id']==plan['clip_id'] and x['layout']==layout and x['status']=='rendered'),None)
        if not edit: p.error(f"Edicao ausente: {plan['clip_id']} / {layout}")
        jobs.append((plan,edit))
    if not jobs: p.error('Nenhum clipe')
    out=a.edits.parent/'finalizados'/datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__composer_v1.0'); out.mkdir(parents=True)
    report={'version':'1.0','mode':a.mode,'creative':str(a.creative.resolve()),'edits':str(a.edits.resolve()),'voice':str(a.voice.resolve()) if a.voice else None,'videos':[]}
    def save():
        t=out/'report.tmp'; t.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8'); t.replace(out/'final_manifest.json')
    for plan,edit in jobs:
        src=(a.edits.parent/edit['file']).resolve(); dest=out/(src.stem+'__'+a.mode+'.mp4'); tmp=dest.with_suffix('.partial.mp4'); entry={'clip_id':plan['clip_id'],'layout':edit['layout'],'file':dest.name,'status':'processing','title':plan['title'],'description':plan['description'],'hashtags':plan['hashtags'],'review_required':True}; report['videos'].append(entry); save()
        try:
            if a.mode=='gameplay': shutil.copyfile(src,tmp)
            else:
                info=probe(src); dur=float(info['format']['duration']); has_audio=any(s['codec_type']=='audio' for s in info['streams'])
                with tempfile.TemporaryDirectory() as td:
                    work=Path(td); (work/'hook.txt').write_text('\n'.join(textwrap.wrap(plan['hook'].upper(),25)),encoding='utf-8'); (work/'label.txt').write_text('FORTNITE',encoding='utf-8')
                    font=Path('C:/Windows/Fonts/arialbd.ttf')
                    if not font.is_file(): font=Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')
                    if not font.is_file(): raise RuntimeError('Fonte Arial Bold/DejaVu nao encontrada')
                    style=plan.get('visual_style',{}); assets=Path(__file__).resolve().parent/'workspace'/'visual_assets'
                    if style.get('font'): font=assets/style['font']
                    shutil.copyfile(font,work/'font.ttf')
                    vf="drawtext=fontfile=font.ttf:textfile=label.txt:fontsize=52:fontcolor=0xFBBF24:x=(w-tw)/2:y=160:box=1:boxcolor=0x101827@0.85:boxborderw=12,drawtext=fontfile=font.ttf:textfile=hook.txt:fontsize=58:fontcolor=white:x=(w-tw)/2:y=235:box=1:boxcolor=0x101827@0.85:boxborderw=12:enable='between(t,0,3)'"
                    if edit['layout']=='hibrido': vf=vf.replace('y=160','y=65').replace('y=235','y=145').replace('fontsize=58','fontsize=48')
                    cmd=['ffmpeg','-hide_banner','-loglevel','error','-stats','-nostdin','-i',str(src)]
                    if style:
                        accent=style['accent'][1:]; color=style['text_color'][1:]; bg=style['background'][1:]; size=int(style['font_size'])
                        # Conservative wrapping and size limit for the available width.
                        lines=textwrap.wrap(plan['hook'].upper(),max(10, min(28, 850//size)))
                        size=min(size, max(24, 105//max(1,len(lines)))) if edit['layout']=='hibrido' else size
                        (work/'hook.txt').write_text('\n'.join(lines),encoding='utf-8')
                        vf=vf.replace('0xFBBF24','0x'+accent).replace('fontcolor=white','fontcolor=0x'+color).replace('0x101827','0x'+bg).replace('fontsize=48','fontsize='+str(size)).replace('fontsize=58','fontsize='+str(size)).replace('textfile=','expansion=none:textfile=')
                        if edit['layout']=='hibrido':
                            prefix=f'drawbox=x=0:y=0:w=1080:h=300:color=0x{bg}:t=fill,drawbox=x=0:y=1620:w=1080:h=300:color=0x{bg}:t=fill'
                            for key,y in [('top',0),('bottom',1620)]:
                                if style.get(key):
                                    subprocess.run(['ffmpeg','-v','error','-i',str(assets/style[key]),'-vf','scale=1080:300','-frames:v','1','-threads','1',str(work/(key+'.png'))],check=True)
                                    prefix+=f'[{key}base];movie={key}.png[{key}img];[{key}base][{key}img]overlay=0:{y}'
                            vf=prefix+','+vf
                    if a.mode=='narrado':
                        voice=next(x for x in v['plans'] if x['clip_id']==plan['clip_id'] and x['status']=='ok'); seg=voice['segments'][0]; delay=round(seg['start_seconds']*1000); end=seg['start_seconds']+seg['duration_seconds']; shutil.copyfile(a.voice.parent/voice['subtitles'],work/'captions.srt'); vf+=",subtitles=captions.srt:force_style='FontName=Arial,FontSize=16,Alignment=2,MarginV=45,Outline=2'"
                        cmd+=['-i',str((a.voice.parent/seg['audio']).resolve())]; base="[0:a]volume='if(between(t,0,"+str(end)+"),0.30,1)':eval=frame[g]" if has_audio else 'anullsrc=r=48000:cl=stereo[g]'; af=base+f';[1:a]adelay={delay}:all=1,apad[n];[g][n]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]'; cmd+=['-filter_complex',f'[0:v]{vf}[v];{af}','-map','[v]','-map','[a]']
                    else: cmd+=['-filter_complex_threads','2','-filter_complex','[0:v]'+vf+'[v]','-map','[v]','-map','0:a:0?']
                    cmd+=['-t',str(dur),'-c:v','libx264','-threads','4','-preset','fast','-crf','20','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-movflags','+faststart',str(tmp.resolve())]; subprocess.run(cmd,cwd=work,check=True)
            tmp.replace(dest); entry['status']='rendered'; print(dest,flush=True)
        except BaseException as exc:
            entry['status']='failed'; entry['error']=str(exc); tmp.unlink(missing_ok=True); save(); raise
        save()
    print('Relatorio:',out/'final_manifest.json')
if __name__=='__main__': main()
