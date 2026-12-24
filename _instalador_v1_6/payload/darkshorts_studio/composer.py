"""Compose existing vertical edits; narration is optional."""
from .paths import project_root
from .encoder import EncoderSession, MODES
import argparse, json, math, shutil, subprocess, tempfile, textwrap
from pathlib import Path
from datetime import datetime

def load(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def probe(p):
    return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(p)],text=True))
def hook_duration(value=3):
    """Legacy videos show the hook for three seconds; zero disables it."""
    try:
        seconds=float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError('Duração do gancho inválida: use 0 a 15 segundos.') from exc
    if not math.isfinite(seconds) or not 0 <= seconds <= 15:
        raise ValueError('Duração do gancho inválida: use 0 a 15 segundos.')
    return seconds

def plan_hook_duration(plan):
    return hook_duration(plan.get('branding',{}).get('hook_duration_seconds',3))

def hybrid_text_overlays(work, font, hook, style):
    """Measure actual glyphs and keep all text/boxes in a 1080x300 band."""
    from PIL import Image, ImageDraw, ImageFont
    from PIL import ImageColor
    work=Path(work)
    width,height=1080,300
    margin=24; pad=10; gap=6
    accent=style.get('accent','#FBBF24'); text_color=style.get('text_color','#ffffff')
    background=style.get('background','#101827')
    max_size=max(24,min(76,int(style.get('font_size',48))))
    label=Image.new('RGBA',(width,height)); ld=ImageDraw.Draw(label)
    def box_color(color,alpha=218): return (*ImageColor.getrgb(color),alpha)
    bg=box_color(background)
    def glyph_box(draw,text,f): return draw.textbbox((0,0),text,font=f)
    def glyph_width(draw,text,f):
        b=glyph_box(draw,text,f);return b[2]-b[0]
    def line_height(draw,text,f):
        b=glyph_box(draw,text,f);return max(1,b[3]-b[1])
    def wrap(draw,text,f,max_width):
        lines=[]; line=''
        for word in text.split():
            while glyph_width(draw,word,f)>max_width:
                if line:lines.append(line);line=''
                n=1
                while n<len(word) and glyph_width(draw,word[:n+1],f)<=max_width:n+=1
                lines.append(word[:n]);word=word[n:]
            if not word:continue
            proposed=(line+' '+word).strip()
            if line and glyph_width(draw,proposed,f)>max_width:lines.append(line);line=word
            else:line=proposed
        if line:lines.append(line)
        return lines
    def draw_line(draw,text,f,top,color):
        b=glyph_box(draw,text,f);w=b[2]-b[0];h=b[3]-b[1]
        left=(width-w)//2
        draw.rectangle((left-pad,top-pad,left+w+pad,top+h+pad),fill=bg)
        draw.text((left-b[0],top-b[1]),text,font=f,fill=color)
        return top+h
    font_label=ImageFont.truetype(str(font),52)
    while glyph_width(ld,'FORTNITE',font_label)>width-2*(margin+pad) or line_height(ld,'FORTNITE',font_label)>58:
        font_label=ImageFont.truetype(str(font),font_label.size-1)
    label_end=draw_line(ld,'FORTNITE',font_label,margin+pad,accent)
    label.save(work/'label_overlay.png')
    image=Image.new('RGBA',(width,height));d=ImageDraw.Draw(image)
    hook=' '.join(str(hook).upper().split())
    top=max(100,label_end+pad+18)+pad
    avail=height-margin-pad-top
    max_width=min(900,width-2*(margin+pad))
    chosen=None
    for size in range(max_size,15,-1):
        f=ImageFont.truetype(str(font),size)
        lines=wrap(d,hook,f,max_width)
        heights=[line_height(d,line,f) for line in lines]
        if sum(heights)+gap*max(0,len(lines)-1)<=avail:
            chosen=(f,lines,heights);break
    if chosen is None:
        # Pathological text/custom fonts must not cross the band. Ellipsize
        # rather than draw outside it. Usual hooks fit without truncation.
        f=ImageFont.truetype(str(font),16);shortened=hook
        while shortened:
            lines=wrap(d,shortened+'…',f,max_width);heights=[line_height(d,x,f) for x in lines]
            if sum(heights)+gap*max(0,len(lines)-1)<=avail:
                chosen=(f,lines,heights);break
            shortened=shortened[:-1].rstrip()
        if chosen is None:chosen=(f,[],[])
    f,lines,heights=chosen
    if lines:
        widest=max(glyph_width(d,line,f) for line in lines)
        full_height=sum(heights)+gap*(len(lines)-1)
        left=(width-widest)//2
        d.rectangle((left-pad,top-pad,left+widest+pad,top+full_height+pad),fill=bg)
        for line,h in zip(lines,heights):
            b=glyph_box(d,line,f);w=b[2]-b[0]
            d.text(((width-w)//2-b[0],top-b[1]),line,font=f,fill=text_color)
            top+=h+gap
    image.save(work/'hook_overlay.png')
    return {'font_size':f.size,'lines':lines,'label_bounds':label.getbbox(),'hook_bounds':image.getbbox()}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--creative',type=Path,required=True); p.add_argument('--edits',type=Path,required=True); p.add_argument('--voice',type=Path); p.add_argument('--clip'); p.add_argument('--mode',choices=['gameplay','editorial','narrado'],default='editorial'); p.add_argument('--layout',choices=['central','blur','hibrido']); p.add_argument('--encoder',choices=MODES,default='auto'); a=p.parse_args()
    encoder=EncoderSession(a.encoder) if a.mode!='gameplay' else None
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
    out=a.edits.parent/'finalizados'/datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__composer_v1.3'); out.mkdir(parents=True)
    report={'version':'1.3','encoder_preference':a.encoder,'mode':a.mode,'creative':str(a.creative.resolve()),'edits':str(a.edits.resolve()),'voice':str(a.voice.resolve()) if a.voice else None,'videos':[]}
    def save():
        t=out/'report.tmp'; t.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8'); t.replace(out/'final_manifest.json')
    for plan,edit in jobs:
        src=(a.edits.parent/edit['file']).resolve(); dest=out/(src.stem+'__'+a.mode+'.mp4'); tmp=dest.with_suffix('.partial.mp4'); entry={'clip_id':plan['clip_id'],'layout':edit['layout'],'file':dest.name,'status':'processing','title':plan['title'],'description':plan['description'],'hashtags':plan['hashtags'],'review_required':True}; report['videos'].append(entry); save()
        try:
            if a.mode=='gameplay':
                shutil.copyfile(src,tmp); entry['encoding']={'selected':'copy','requested':a.encoder,'source_encoding':edit.get('encoding')}
            else:
                info=probe(src); dur=float(info['format']['duration']); hook_seconds=min(dur,plan_hook_duration(plan)); entry['hook_duration_seconds']=hook_seconds; has_audio=any(s['codec_type']=='audio' for s in info['streams'])
                with tempfile.TemporaryDirectory() as td:
                    work=Path(td); (work/'hook.txt').write_text('\n'.join(textwrap.wrap(plan['hook'].upper(),25)),encoding='utf-8'); (work/'label.txt').write_text('FORTNITE',encoding='utf-8')
                    font=Path('C:/Windows/Fonts/arialbd.ttf')
                    if not font.is_file(): font=Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')
                    if not font.is_file(): raise RuntimeError('Fonte Arial Bold/DejaVu nao encontrada')
                    style=plan.get('visual_style',{}); assets=project_root(__file__)/'workspace'/'visual_assets'
                    if style.get('font'): font=assets/style['font']
                    shutil.copyfile(font,work/'font.ttf')
                    vf="drawtext=fontfile=font.ttf:textfile=label.txt:fontsize=52:fontcolor=0xFBBF24:x=(w-tw)/2:y=160:box=1:boxcolor=0x101827@0.85:boxborderw=12,drawtext=fontfile=font.ttf:textfile=hook.txt:fontsize=58:fontcolor=white:x=(w-tw)/2:y=235:box=1:boxcolor=0x101827@0.85:boxborderw=12:enable='between(t,0,3)'"
                    cmd=['ffmpeg','-hide_banner','-loglevel','error','-stats','-nostdin','-i',str(src)]
                    if edit['layout']=='hibrido':
                        entry['text_layout']=hybrid_text_overlays(work,work/'font.ttf',plan['hook'],style)
                        filters=[]
                        if style:
                            bg=style['background'][1:]
                            filters.append(f'drawbox=x=0:y=0:w=1080:h=300:color=0x{bg}:t=fill,drawbox=x=0:y=1620:w=1080:h=300:color=0x{bg}:t=fill')
                            for key,y in [('top',0),('bottom',1620)]:
                                if style.get(key):
                                    subprocess.run(['ffmpeg','-v','error','-i',str(assets/style[key]),'-vf','scale=1080:300','-frames:v','1','-threads','1',str(work/(key+'.png'))],check=True)
                                    filters.append(f'[{key}base];movie={key}.png[{key}img];[{key}base][{key}img]overlay=0:{y}')
                        # Both PNGs are physically bounded to the top 300 pixels.
                        vf=(filters[0] if filters else 'null')
                        for part in filters[1:]: vf+=part
                        vf+="[labelbase];movie=label_overlay.png,format=rgba[labelimg];[labelbase][labelimg]overlay=0:0[hookbase];movie=hook_overlay.png,format=rgba[hookimg];[hookbase][hookimg]overlay=0:0:enable='between(t,0,3)'"
                    elif style:
                        accent=style['accent'][1:]; color=style['text_color'][1:]; bg=style['background'][1:]; size=int(style['font_size'])
                        lines=textwrap.wrap(plan['hook'].upper(),max(10,min(28,850//size)))
                        (work/'hook.txt').write_text('\n'.join(lines),encoding='utf-8')
                        vf=vf.replace('0xFBBF24','0x'+accent).replace('fontcolor=white','fontcolor=0x'+color).replace('0x101827','0x'+bg).replace('fontsize=58','fontsize='+str(size)).replace('textfile=','expansion=none:textfile=')
                    vf=vf.replace("between(t,0,3)",f"lt(t,{hook_seconds:.6f})")
                    if a.mode=='narrado':
                        voice=next(x for x in v['plans'] if x['clip_id']==plan['clip_id'] and x['status']=='ok'); seg=voice['segments'][0]; delay=round(seg['start_seconds']*1000); end=seg['start_seconds']+seg['duration_seconds']; shutil.copyfile(a.voice.parent/voice['subtitles'],work/'captions.srt'); vf+=",subtitles=captions.srt:force_style='FontName=Arial,FontSize=16,Alignment=2,MarginV=45,Outline=2'"
                        cmd+=['-i',str((a.voice.parent/seg['audio']).resolve())]; base="[0:a]volume='if(between(t,0,"+str(end)+"),0.30,1)':eval=frame[g]" if has_audio else 'anullsrc=r=48000:cl=stereo[g]'; af=base+f';[1:a]adelay={delay}:all=1,apad[n];[g][n]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]'; cmd+=['-filter_complex',f'[0:v]{vf}[v];{af}','-map','[v]','-map','[a]']
                    else: cmd+=['-filter_complex_threads','2','-filter_complex','[0:v]'+vf+'[v]','-map','[v]','-map','0:a:0?']
                    cmd+=['-t',str(dur),'-c:a','aac','-b:a','192k','-movflags','+faststart',str(tmp.resolve())]; entry['encoding']=encoder.render(cmd,quality=20,cwd=work)
            tmp.replace(dest); entry['status']='rendered'; print(dest,flush=True)
        except BaseException as exc:
            entry['status']='failed'; entry['error']=str(exc); tmp.unlink(missing_ok=True); save(); raise
        save()
    print('Relatorio:',out/'final_manifest.json')
if __name__=='__main__': main()
