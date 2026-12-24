"""Evidence-driven event normalization and bounded highlight planning."""
import math
import re
import unicodedata

LOCAL_REGIONS = {'experience_notification','bottom_center_notification','elim_badge'}
KEYWORDS = {
    'knock': ('atordoamento','atordoou','nocauteou','nocauteado','knocked down','knocked out','knockdown','downed','inimigo abatido'),
    'elimination': ('eliminacao','eliminou','eliminado','eliminada','enemy eliminated','eliminated','finalizou'),
    'combat': ('escudo quebrado','shield broken','shield break'),
}
MAIN = {'knock','elimination'}
KINDS = MAIN | {'combat'}
MAX_SPAN = 58.0
GAP = 18.0

def num(value, default=0.0):
    try:
        n=float(value)
        return n if math.isfinite(n) else default
    except (ValueError,TypeError,OverflowError):
        return default

def normalized(text):
    return re.sub(r'[^a-z0-9]+',' ',unicodedata.normalize('NFKD',str(text)).encode('ascii','ignore').decode().lower()).strip()

def types_from_text(text):
    norm=normalized(text)
    found={kind for kind,words in KEYWORDS.items() if any(re.search(r'\b'+re.escape(w)+r'\b',norm) for w in words)}
    # Explicit assist phrases are evidence of participation, not a personal elimination.
    if re.search(r'\b(?:assistencia (?:na|de) eliminacao|elimination assist|assist(?:ed)? elimination)\b',norm):
        found.discard('elimination')
        found.add('combat')
    return found

def event_samples(candidate, candidate_id, duration):
    raw=candidate.get('ocr_results')
    if isinstance(raw,list) and raw:
        for r in raw:
            if r.get('region') not in LOCAL_REGIONS: continue
            t=num(r.get('timestamp_seconds'),-1)
            conf=num(r.get('confidence'))
            if not 0<=t<duration or conf<.40: continue
            for kind in types_from_text(r.get('text','')):
                yield dict(event_type=kind,timestamp_seconds=t,last_seen_seconds=t,confidence=min(1,conf),observations=1,
                           text=str(r.get('text','')),region=r['region'],candidate_ids=[candidate_id],source='ocr_text')
    else:
        # Old/minimal reports may have only a grouped timeline, never invent
        # observations that are not actually present in those reports.
        for r in candidate.get('event_timeline',[]):
            t=num(r.get('timestamp_seconds'),-1); kind=r.get('event_type')
            if kind not in KINDS or not 0<=t<duration: continue
            if r.get('region') and r['region'] not in LOCAL_REGIONS: continue
            if r.get('text') and kind not in types_from_text(r['text']): continue
            yield dict(event_type=kind,timestamp_seconds=t,
                       last_seen_seconds=min(duration,max(t,num(r.get('last_seen_seconds'),t))),
                       confidence=min(1,num(r.get('confidence'),.60)),observations=max(1,int(num(r.get('observations'),1))),
                       text=str(r.get('text','')),region=r.get('region','legacy_timeline'),candidate_ids=[candidate_id],source='legacy_timeline')

def deduplicate(samples):
    merged=[]
    for kind in sorted(KINDS):
        group=[]
        for s in sorted((dict(x) for x in samples if x['event_type']==kind),key=lambda x:x['timestamp_seconds']):
            prev=group[-1] if group else None
            if prev and s['timestamp_seconds']<=prev['last_seen_seconds']+1.25:
                # Same on-screen notification repeated across rows/overlapping windows.
                # Equal timestamps and overlapping grouped legacy readings count only once.
                if s['timestamp_seconds']>prev['last_seen_seconds']+0.01:
                    prev['observations']+=s['observations']
                else:
                    prev['observations']=max(prev['observations'],s['observations'])
                prev['last_seen_seconds']=max(prev['last_seen_seconds'],s['last_seen_seconds'])
                prev['candidate_ids']=sorted(set(prev['candidate_ids']+s['candidate_ids']))
                if s['confidence']>prev['confidence']:
                    prev['confidence']=s['confidence'];prev['text']=s['text']
            else:group.append(s)
        merged.extend(group)
    return sorted(merged,key=lambda x:(x['timestamp_seconds'],x['event_type']))

def reliable(e,policy):
    if e['observations']>=2 and e['confidence']>=.40: return True
    # A single high-quality reading can be real (a previous 0.616 elimination).
    return e['confidence'] >= (.78 if policy=='strict' else .60)

def fallback(candidate):
    # In balanced mode, reject isolated sound, menus and camera movement.
    if candidate.get('provisional_category')!='possible_combat': return False
    v=candidate.get('visual_indicators',{}); a=candidate.get('audio_indicators',{})
    if num(candidate.get('confidence'))<.63 or num(v.get('center_sequence_frames'))<3 or num(a.get('active_audio_bins'))<3:
        return False
    if num(v.get('max_changed_pixel_ratio'))>=.65: return False
    points=candidate.get('evidences',[])
    center=sorted({num(x.get('timestamp_seconds'),-1) for x in points if x.get('type')=='visual' and x.get('signal')=='center_action_score'})
    audio={num(x.get('timestamp_seconds'),-1) for x in points if x.get('type')=='audio'}
    joint=[t for t in center if t>=0 and any(a>=0 and abs(t-a)<=.5 for a in audio)]
    return joint if len(joint)>=3 and 1<=joint[-1]-joint[0]<=12 else []

def bounded_window(events, duration, rows_by_id):
    primary=[e for e in events if e['event_type'] in MAIN] or events
    first=min(e['timestamp_seconds'] for e in events)
    last=max(min(e['last_seen_seconds'],e['timestamp_seconds']+6) for e in events)
    first_main=min(e['timestamp_seconds'] for e in primary)
    # Retain at most 12 s of lead-in, and a few seconds after the last notification.
    contextual=min([num(rows_by_id[x].get('start_seconds'),first) for e in events for x in e['candidate_ids'] if x in rows_by_id] or [first])
    start=max(0,first-12,min(first-8,contextual-2))
    end=min(duration,max(last+5,start+15))
    if end-start>MAX_SPAN:
        start=max(0,last+5-MAX_SPAN,first-8)
        start=min(start,first)
        end=min(duration,start+MAX_SPAN)
    # Never drop a valid anchor if long persistence reaches beyond the window.
    end=min(duration,max(end,last))
    return start,end,first_main

def plan(data,limit=5,include_combat=False,partial=None,policy='balanced',audit=None):
    duration=num(data.get('duration_seconds'))
    if duration<=0 or limit<1:return []
    source=partial if partial is not None else data.get('candidates',[])
    ids={num(c.get('start_seconds')):c.get('id') for c in data.get('candidates',[])}
    rows=sorted(source,key=lambda c:num(c.get('start_seconds')))
    by_id={};samples=[]
    for n,c in enumerate(rows):
        cid=c.get('id') or ids.get(num(c.get('start_seconds'))) or f'window_{n:04d}'
        if cid in by_id: cid=f'{cid}__{n}'
        by_id[cid]=c
        samples.extend(event_samples(c,cid,duration))
    events=[e for e in deduplicate(samples) if reliable(e,policy)]
    if not include_combat:
        # Shield evidence may provide context for a main event but never a standalone clip.
        events=[e for e in events if e['event_type'] in MAIN or any(m['event_type'] in MAIN and abs(e['timestamp_seconds']-m['timestamp_seconds'])<=8 for m in events)]
    groups=[]
    for e in events:
        # Bound the event span (not entire audiovisual windows). Keep distant actions separate.
        if groups and e['timestamp_seconds']-max(min(x['last_seen_seconds'],x['timestamp_seconds']+6) for x in groups[-1])<=GAP and max(min(e['last_seen_seconds'],e['timestamp_seconds']+6),max(min(x['last_seen_seconds'],x['timestamp_seconds']+6) for x in groups[-1]))-groups[-1][0]['timestamp_seconds']<=40:
            groups[-1].append(e)
        else:groups.append([e])
    options=[];accepted_ids=set()
    for group in groups:
        main=[e for e in group if e['event_type'] in MAIN]
        if not main and not include_combat:continue
        start,end,_=bounded_window(group,duration,by_id)
        ids_=sorted({x for e in group for x in e['candidate_ids']})
        accepted_ids.update(ids_)
        kinds={e['event_type'] for e in main}
        kind='sequence' if kinds==MAIN else 'elimination' if 'elimination' in kinds else 'knock' if kinds else 'combat'
        evidence_score=sum(min(5,e['observations']) for e in group)
        score={'sequence':400,'elimination':300,'knock':200,'combat':120}[kind]+min(20,evidence_score)+max(e['confidence'] for e in group)
        options.append(dict(start_seconds=start,end_seconds=end,events=main, combat_evidence=[e for e in group if e['event_type']=='combat'],
                            candidate_ids=ids_,confidence=round(max(e['confidence'] for e in group),3),category=kind,score=score,
                            evidence_level='hud_ocr',anchor_first=min(e['timestamp_seconds'] for e in group),anchor_last=max(e['timestamp_seconds'] for e in group),
                            quality_reason='Notificações locais do HUD; corte ancorado em eventos.'))
    # Only a genuinely correlated audiovisual sequence may be considered without OCR.
    if policy=='balanced' and include_combat:
        for cid,c in by_id.items():
            if cid in accepted_ids:continue
            joint=fallback(c)
            if not joint:continue
            # Anchor the cut to the actual coincident evidence, not a broad
            # candidate that may start many seconds before the fight.
            a=max(0,joint[0]-6);b=min(duration,max(joint[-1]+5,a+12))
            if b-a<2:continue
            if any(a<x['end_seconds'] and x['start_seconds']<b for x in options):continue
            accepted_ids.add(cid)
            options.append(dict(start_seconds=a,end_seconds=b,events=[],combat_evidence=[],candidate_ids=[cid],confidence=num(c.get('confidence')),
                                category='combat',score=80+num(c.get('confidence')),evidence_level='audiovisual_only',
                                anchor_first=a,anchor_last=b,quality_reason='Atividade audiovisual simultânea; sem evento específico, requer revisão.'))
    # Remove overlapping padding between adjacent OCR clusters without losing anchors.
    options.sort(key=lambda x:x['anchor_first'])
    for a,b in zip(options,options[1:]):
        if a['end_seconds']>b['start_seconds'] and a['anchor_last']<b['anchor_first']:
            split=(a['anchor_last']+b['anchor_first'])/2
            a['end_seconds']=min(a['end_seconds'],split)
            b['start_seconds']=max(b['start_seconds'],split)
    selected=[]
    for x in sorted(options,key=lambda x:(-x['score'],x['start_seconds'])):
        if len(selected)>=limit:break
        if x['end_seconds']-x['start_seconds']<1:continue
        if any(x['start_seconds']<y['end_seconds'] and y['start_seconds']<x['end_seconds'] for y in selected):continue
        x.pop('anchor_first');x.pop('anchor_last')
        # Render duration and timestamps use equal precision.
        x['start_seconds']=round(x['start_seconds'],3);x['end_seconds']=round(x['end_seconds'],3)
        x.update(id=f'clip_{len(selected)+1:03d}',duration_seconds=round(x['end_seconds']-x['start_seconds'],3),status='planned',requires_human_review=True,long_window=x['end_seconds']-x['start_seconds']>60)
        selected.append(x)
    if audit is not None:
        chosen={cid for x in selected for cid in x['candidate_ids']}
        for cid,c in by_id.items():
            audit.append(dict(candidate_id=cid,start_seconds=c.get('start_seconds'),end_seconds=c.get('end_seconds'),category=c.get('provisional_category'),
                              accepted=cid in accepted_ids,selected=cid in chosen,reason='Evidência aproveitada' if cid in accepted_ids else 'Sem evidência local suficiente ou atividade audiovisual simultânea'))
    return selected
