"""DarkShorts Clip Selector 1.3. Standard library + FFmpeg."""
from encoder_engine import EncoderSession, MODES
import argparse
import json
import shutil
import subprocess
from pathlib import Path
from datetime import datetime


def quality_gate(c, policy):
    events=c.get('event_timeline', [])
    if any(e['event_type'] in ('knock','elimination') for e in events):
        return True, 'evento OCR de eliminacao/atordoamento'
    if c['provisional_category'] != 'possible_combat':
        return False, 'sem evidencia de combate'
    if policy == 'legacy':
        return True, 'modo permissivo'
    if any(e['event_type']=='combat' for e in events):
        return True, 'OCR de combate'
    v=c.get('visual_indicators',{}); a=c.get('audio_indicators',{})
    if policy=='balanced' and v.get('active_sequence_frames',0)>=3 and a.get('active_audio_bins',0)>=2 and c.get('confidence',0)>=0.58:
        return True, 'atividade audiovisual sustentada; revisar'
    return False, 'evidencia insuficiente para combate sem OCR'


def plan(data, limit=5, include_combat=False, partial=None, policy="balanced", audit=None):
    duration = float(data['duration_seconds'])
    rows = sorted(partial or data['candidates'], key=lambda c:c['start_seconds'])
    ids = {c['start_seconds']:c['id'] for c in data['candidates']}
    options=[]
    for c in rows:
        main=[e for e in c.get('event_timeline',[]) if e['event_type'] in ('knock','elimination')]
        if not main and not (include_combat and c['provisional_category']=='possible_combat'): continue
        accepted, reason=quality_gate(c,policy)
        if audit is not None: audit.append(dict(start_seconds=c['start_seconds'],end_seconds=c['end_seconds'],category=c['provisional_category'],accepted=accepted,reason=reason))
        if not accepted: continue
        first=min([e['timestamp_seconds'] for e in main] or [c['start_seconds']])
        start=max(0,min(first-8,c['start_seconds']-3))
        # Preserve the entire detected action window, not just the OCR anchor.
        end=min(duration,max(c['end_seconds']+5,max([e.get('last_seen_seconds',e['timestamp_seconds']) for e in main] or [first])+5,start+15))
        if any(e['event_type']=='knock' for e in main) and not any(e['event_type']=='elimination' for e in main):
            end=min(duration,max(end,first+18))
        options.append(dict(start_seconds=start,end_seconds=end,events=main,candidate_ids=[ids.get(c['start_seconds'],f"window_{c['start_seconds']:.2f}")],confidence=float(c['confidence'])))
    # Merge adjacent event clips, including a later elimination in another window.
    merged=[]
    for x in options:
        if merged and x['start_seconds']<=merged[-1]['end_seconds']+2 and max(x['end_seconds'],merged[-1]['end_seconds'])-merged[-1]['start_seconds']<=60:
            y=merged[-1]; y['end_seconds']=max(y['end_seconds'],x['end_seconds']); y['events']+=x['events']; y['candidate_ids']+=x['candidate_ids']; y['confidence']=max(y['confidence'],x['confidence'])
        else: merged.append(x)
    for x in merged:
        # Extend through nearby OCR combat evidence; unknown audio alone is insufficient.
        for c in rows:
            if c['start_seconds']>x['end_seconds']+4: break
            if c['end_seconds']<x['start_seconds']: continue
            if any(e['event_type']=='combat' for e in c.get('event_timeline',[])):
                proposed=min(duration,max(x['end_seconds'],c['end_seconds']+5,max(e.get('last_seen_seconds',e['timestamp_seconds']) for e in c['event_timeline'])+5))
                if proposed-x['start_seconds']<=60: x['end_seconds']=proposed
        types={e['event_type'] for e in x['events']}
        kind='sequence' if types=={'knock','elimination'} else 'elimination' if 'elimination' in types else 'knock' if types else 'combat'
        x.update(category=kind,score={'sequence':400,'elimination':300,'knock':200,'combat':100}[kind]+x['confidence'])
        # Do not truncate a long detected fight silently: mark it for review.
        x['long_window']=x['end_seconds']-x['start_seconds']>60
    selected=[]
    for x in sorted(merged,key=lambda x:-x['score']):
        if any(x['start_seconds']<y['end_seconds'] and y['start_seconds']<x['end_seconds'] for y in selected): continue
        if len(selected)>=limit: break
        x.update(id=f'clip_{len(selected)+1:03d}',duration_seconds=round(x['end_seconds']-x['start_seconds'],3),status='planned',requires_human_review=True)
        selected.append(x)
    return selected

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
        raw=json.loads(partial_path.read_text(encoding='utf-8-sig'))
        if raw['completed']==raw['total']==data['pass2']['candidates_before_limit']==len(raw['candidates']):
            partial=raw['candidates']
    print('Fonte: '+('OCR completo' if partial else 'manifest final'),flush=True)
    audit=[]
    clips=plan(data,a.max_clips,a.include_combat,partial,a.quality,audit)
    print(f"QC: {sum(not x['accepted'] for x in audit)} janelas rejeitadas de {len(audit)} avaliadas",flush=True)
    out=a.manifest.parent/'clips'/datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__clipes_v1.3')
    out.mkdir(parents=True)
    report=dict(selector_version='1.3',encoder_preference=a.encoder,used_full_ocr=partial is not None,source_manifest=str(a.manifest.resolve()),video=str(video),clips=clips,quality_policy=a.quality,quality_audit=audit)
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
