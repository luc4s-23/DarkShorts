"""DarkShorts Clip Selector 1.4. Standard library + FFmpeg."""
from .encoder import EncoderSession, MODES
import argparse
import json
import shutil
import subprocess
from pathlib import Path
from datetime import datetime


from .quality import plan as refined_plan
from .legacy_selector import plan as legacy_plan

def plan(data,limit=5,include_combat=False,partial=None,policy='balanced',audit=None):
    fn=legacy_plan if policy=='legacy' else refined_plan
    return fn(data,limit,include_combat,partial,policy,audit)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',required=True,type=Path)
    p.add_argument('--video',type=Path,help='Override original video path')
    p.add_argument('--max-clips',type=int,default=5)
    p.add_argument('--include-combat',action='store_true')
    p.add_argument('--plan-only',action='store_true')
    p.add_argument('--quality',choices=['balanced','strict','legacy'],default='balanced')
    p.add_argument('--encoder',choices=MODES,default='auto')
    a=p.parse_args()
    if a.max_clips<1: p.error('--max-clips must be positive')
    data=json.loads(a.manifest.read_text(encoding='utf-8-sig'))
    video=a.video or Path(data['video'])
    ffmpeg=shutil.which('ffmpeg')
    if not a.plan_only and (not video.is_file() or not ffmpeg): p.error('Video or FFmpeg not found; check --video and PATH')
    encoder=EncoderSession(a.encoder, ffmpeg) if not a.plan_only else None
    partial_path=a.manifest.parent/'ocr_partial.json'
    partial=None
    if partial_path.is_file():
        try:
            raw=json.loads(partial_path.read_text(encoding='utf-8-sig'))
            if raw['completed']==raw['total']==data['pass2']['candidates_before_limit']==len(raw['candidates']):
                partial=raw['candidates']
        except (OSError,ValueError,KeyError,TypeError):
            print('OCR parcial inválido; usando manifesto final.',flush=True)
    print('Fonte: '+('OCR completo' if partial else 'manifest final'),flush=True)
    audit=[]
    clips=plan(data,a.max_clips,a.include_combat,partial,a.quality,audit)
    print(f"QC: {sum(not x['accepted'] for x in audit)} janelas rejeitadas de {len(audit)} avaliadas",flush=True)
    out=a.manifest.parent/'clips'/datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__clipes_v1.4')
    out.mkdir(parents=True)
    report=dict(selector_version='1.4',encoder_preference=a.encoder,used_full_ocr=partial is not None,source_manifest=str(a.manifest.resolve()),video=str(video),clips=clips,quality_policy=a.quality,quality_audit=audit)
    def save():
        target=out/'clips_manifest.json'; tmp=target.with_suffix('.tmp'); tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(target)
    save()
    for i,c in enumerate(clips,1):
        print(f"[{i}/{len(clips)}] {c['category']} {c['start_seconds']:.2f}s..{c['end_seconds']:.2f}s",flush=True)
        if a.plan_only: continue
        labels={'sequence':'sequencia','elimination':'eliminacao','knock':'atordoamento','combat':'combate'}
        def stamp(t):
            sec=int(t); return f'{sec//60:02d}m{sec%60:02d}s'
        name=f"{c['id']}__{labels[c['category']]}__{stamp(c['start_seconds'])}-{stamp(c['end_seconds'])}.mp4"; temp=out/(c['id']+'.partial.mp4')
        try:
            c['encoding']=encoder.render([ffmpeg,'-hide_banner','-loglevel','error','-nostdin','-ss',str(c['start_seconds']),'-i',str(video),'-t',str(c['duration_seconds']),'-map','0:v:0','-map','0:a:0?','-c:a','aac','-b:a','192k','-movflags','+faststart',str(temp)],quality=18)
            temp.replace(out/name); c.update(status='rendered',file=name)
        except BaseException as exc:
            c.update(status='interrupted' if isinstance(exc,KeyboardInterrupt) else 'failed',error=str(exc)); temp.unlink(missing_ok=True); save(); raise
        save()
    print(f'Relatorio: {out / "clips_manifest.json"}',flush=True)

if __name__=='__main__': main()
