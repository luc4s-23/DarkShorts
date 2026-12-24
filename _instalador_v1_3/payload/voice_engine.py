import argparse, asyncio, json, re, shutil, subprocess
from datetime import datetime
from pathlib import Path


def stamp(seconds):
    ms = max(0, round(seconds * 1000))
    h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f'{h:02}:{m:02}:{s:02},{ms:03}'


def captions(words, offset):
    groups = []
    for w in words:
        if not groups or len(groups[-1]) >= 5 or len(' '.join(x['text'] for x in groups[-1]) + ' ' + w['text']) > 38:
            groups.append([])
        groups[-1].append(w)
    return [(offset+g[0]['start'], offset+g[-1]['end'], ' '.join(w['text'] for w in g)) for g in groups]


async def synth(text, path, voice, rate):
    import edge_tts
    words = []
    with path.open('wb') as f:
        async for chunk in edge_tts.Communicate(text, voice, rate=rate, boundary='WordBoundary').stream():
            if chunk['type'] == 'audio': f.write(chunk['data'])
            elif chunk['type'] == 'WordBoundary':
                start = chunk['offset']/1e7
                words.append({'text':chunk['text'], 'start':start, 'end':start+chunk['duration']/1e7})
    if not words or not path.stat().st_size: raise RuntimeError('TTS sem audio ou marcadores de palavras')
    return words


def duration(path):
    return float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(path)], text=True).strip())


async def main(a):
    src=Path(a.manifest).resolve(); data=json.loads(src.read_text(encoding='utf-8-sig'))
    plans=[p for p in data['plans'] if not a.clip or p['clip_id']==a.clip]
    if not plans: raise SystemExit('Nenhum clipe encontrado')
    if not shutil.which('ffprobe'): raise SystemExit('FFprobe nao encontrado no PATH')
    out=src.parent/'narracoes'/(datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f')+'__voz_v1.0'); out.mkdir(parents=True)
    report={'version':'1.0','source_manifest':str(src),'voice':a.voice,'rate':a.rate,'plans':[]}
    for p in plans:
        cid=p['clip_id']; assert re.fullmatch(r'clip_\d+',cid)
        entry={'clip_id':cid,'status':'failed','segments':[]}; report['plans'].append(entry)
        try:
            # Use only the hook initially: preserve gameplay audio and avoid robotic claims.
            text=p['hook'].strip(); audio=out/f'{cid}__gancho.mp3'; words=await synth(text,audio,a.voice,a.rate)
            offset=0.25; length=duration(audio)
            if offset+length>float(p['duration_seconds']): raise ValueError('Narracao excede duracao do clipe')
            cues=captions(words,offset)
            srt=out/f'{cid}.srt'; srt.write_text('\n\n'.join(f'{i}\n{stamp(s)} --> {stamp(min(e,offset+length))}\n{t}' for i,(s,e,t) in enumerate(cues,1))+'\n',encoding='utf-8')
            entry.update(status='ok', subtitles=srt.name, segments=[{'audio':audio.name,'text':text,'start_seconds':offset,'duration_seconds':length,'words':words}])
            print(f'{cid}: {length:.2f}s | {text}',flush=True)
        except Exception as exc:
            entry['error']=str(exc); print(f'{cid}: ERRO: {exc}',flush=True)
        (out/'voice_manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Relatorio:',out/'voice_manifest.json')
    if any(p['status']!='ok' for p in report['plans']): raise SystemExit(1)


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--manifest',required=True); parser.add_argument('--clip'); parser.add_argument('--voice',default='pt-BR-AntonioNeural'); parser.add_argument('--rate',default='+8%'); asyncio.run(main(parser.parse_args()))
