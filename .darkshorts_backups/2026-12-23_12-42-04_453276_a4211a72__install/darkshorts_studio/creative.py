"""DarkShorts creative planner 1.0: offline, evidence-based editorial drafts."""
import argparse,json
from pathlib import Path
from datetime import datetime

PROFILES={
 'sequence':('Do atordoamento ao desfecho','A luta ainda não acabou.','Há indicações de atordoamento e eliminação próximas no tempo; confira o contexto da jogada.'),
 'elimination':('Momento decisivo no Fortnite','Olha o desfecho dessa jogada!','O HUD mostra uma indicação de eliminação durante o trecho.'),
 'knock':('O combate continua','Será que essa jogada vai dar certo?','O atordoamento aparece, mas o resultado final ainda precisa ser conferido.'),
 'combat':('No meio da partida','O que acontece nessa jogada?','Confira esse trecho da partida.'),
}

def build(c):
    duration=float(c['duration_seconds']); start=float(c['start_seconds'])
    events=[{'type':e['event_type'],'seconds':round(float(e['timestamp_seconds'])-start,3)} for e in c.get('events',[]) if e['event_type'] in ('knock','elimination') and 0<=float(e['timestamp_seconds'])-start<duration]
    types={e['type'] for e in events}
    kind='sequence' if types=={'knock','elimination'} else 'elimination' if 'elimination' in types else 'knock' if 'knock' in types else 'combat'
    title,hook,body=PROFILES[kind]
    if kind=='sequence' and not any(k['seconds']<e['seconds'] for k in events if k['type']=='knock' for e in events if e['type']=='elimination'):
        title,hook,body='Dois momentos de ação','Olha essa sequência!','O trecho contém indicações de atordoamento e eliminação.'
    shield=bool(c.get('combat_evidence'))
    if kind=='combat' and shield:
        title,hook,body='A pressão do combate','Olha essa troca de tiros!','O HUD indica escudo quebrado ou assistência; confira o desfecho da jogada.'
    return dict(clip_id=c['id'],source_file=c['file'],duration_seconds=duration,category=kind,layout='blur' if kind=='combat' else 'hibrido',title=title,hook=hook,narration_draft=hook+' '+body,description=title+' — trecho de gameplay de Fortnite.',hashtags=['#Fortnite','#Gameplay','#Shorts'],events=events,review_required=True,review_reason='OCR provisório; conferir ação, desfecho e contexto antes de publicar.' if events else 'OCR de combate; conferir o desfecho.' if shield else 'Sem evento específico: pode ser apenas movimentação.',branding={'label':'FORTNITE','accent':'#FBBF24','text':'#FFFFFF','background':'#101827','hook_start':0,'hook_end':min(3,duration)})

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--manifest',required=True,type=Path); p.add_argument('--clip'); a=p.parse_args()
    data=json.loads(a.manifest.read_text(encoding='utf-8-sig')); rows=[c for c in data['clips'] if c.get('status')=='rendered' and c.get('file') and (not a.clip or c['id']==a.clip)]
    if not rows:p.error('Nenhum clipe renderizado encontrado')
    out=a.manifest.parent/'criativo'/datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__criativo_v1.0'); out.mkdir(parents=True)
    plans=[build(c) for c in rows]; report=dict(version='1.0',engine='offline_templates',source_manifest=str(a.manifest.resolve()),plans=plans)
    (out/'creative_manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    for x in plans: print(x['clip_id'], '|',x['layout'],'|',x['hook'])
    print('Relatorio:',out/'creative_manifest.json')
if __name__=='__main__':main()
