"""DarkShorts Clip Selector 1.0. Standard library + FFmpeg."""
import argparse
import json
import shutil
import subprocess
from pathlib import Path
from datetime import datetime


def plan(data, limit=5, include_combat=False):
    duration = float(data['duration_seconds'])
    options = []
    for c in data['candidates']:
        events = sorted(c.get('event_timeline', []), key=lambda e: e['timestamp_seconds'])
        main = [e for e in events if e['event_type'] in ('knock', 'elimination')]
        if not main and not (include_combat and c['provisional_category']=='possible_combat'):
            continue
        groups = []
        for e in main:
            if groups and e['timestamp_seconds']-groups[-1][-1]['timestamp_seconds'] <= 12:
                groups[-1].append(e)
            else:
                groups.append([e])
        for group in groups or [[]]:
            first = group[0]['timestamp_seconds'] if group else c['start_seconds']
            last = max(e.get('last_seen_seconds', e['timestamp_seconds']) for e in group) if group else min(c['end_seconds'], first+22)
            start = max(0, first-8)
            end = min(duration, max(last+3, start+15))
            if end-start>35: start=max(0,end-35)
            types = {e['event_type'] for e in group}
            kind = 'sequence' if types=={'knock','elimination'} else 'elimination' if 'elimination' in types else 'knock' if types else 'combat'
            options.append(dict(start_seconds=start,end_seconds=end,category=kind,score={'sequence':400,'elimination':300,'knock':200,'combat':100}[kind]+float(c['confidence']),candidate_ids=[c['id']],events=group))
    selected=[]
    for x in sorted(options,key=lambda x:-x['score']):
        overlaps=[y for y in selected if x['start_seconds']<y['end_seconds'] and y['start_seconds']<x['end_seconds']]
        if overlaps:
            if len(overlaps)==1:
                y=overlaps[0]; a=min(x['start_seconds'],y['start_seconds']); b=max(x['end_seconds'],y['end_seconds'])
                if b-a<=35 and not any(z is not y and a<z['end_seconds'] and z['start_seconds']<b for z in selected):
                    y.update(start_seconds=a,end_seconds=b,events=sorted(y['events']+x['events'],key=lambda e:e['timestamp_seconds']),candidate_ids=sorted(set(y['candidate_ids']+x['candidate_ids'])))
            continue
        if len(selected)<limit: selected.append(x)
    for i,x in enumerate(selected,1):
        x.update(id=f'clip_{i:03d}',duration_seconds=round(x['end_seconds']-x['start_seconds'],3),status='planned',requires_human_review=True)
    return selected


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',required=True,type=Path)
    p.add_argument('--video',type=Path,help='Override original video path')
    p.add_argument('--max-clips',type=int,default=5)
    p.add_argument('--include-combat',action='store_true')
    p.add_argument('--plan-only',action='store_true')
    a=p.parse_args()
    if a.max_clips<1: p.error('--max-clips must be positive')
    data=json.loads(a.manifest.read_text(encoding='utf-8-sig'))
    video=a.video or Path(data['video'])
    ffmpeg=shutil.which('ffmpeg')
    if not a.plan_only and (not video.is_file() or not ffmpeg): p.error('Video or FFmpeg not found; check --video and PATH')
    clips=plan(data,a.max_clips,a.include_combat)
    out=a.manifest.parent/'clips'/datetime.now().strftime('run_%Y%m%d_%H%M%S_%f')
    out.mkdir(parents=True)
    report=dict(selector_version='1.0',source_manifest=str(a.manifest.resolve()),video=str(video),clips=clips)
    def save():
        target=out/'clips_manifest.json'; tmp=target.with_suffix('.tmp'); tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(target)
    save()
    for i,c in enumerate(clips,1):
        print(f"[{i}/{len(clips)}] {c['category']} {c['start_seconds']:.2f}s..{c['end_seconds']:.2f}s",flush=True)
        if a.plan_only: continue
        name=c['id']+'.mp4'; temp=out/(c['id']+'.partial.mp4')
        try:
            subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-nostdin','-ss',str(c['start_seconds']),'-i',str(video),'-t',str(c['duration_seconds']),'-map','0:v:0','-map','0:a:0?','-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-movflags','+faststart',str(temp)],check=True)
            temp.replace(out/name); c.update(status='rendered',file=name)
        except (subprocess.CalledProcessError,KeyboardInterrupt) as exc:
            c.update(status='failed' if isinstance(exc,subprocess.CalledProcessError) else 'interrupted'); temp.unlink(missing_ok=True); save(); raise
        save()
    print(f'Relatorio: {out / "clips_manifest.json"}',flush=True)

if __name__=='__main__': main()
