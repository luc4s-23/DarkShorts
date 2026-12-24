"""DarkShorts Auto Editor 1.2: vertical previews from a clips manifest."""
from encoder_engine import EncoderSession, MODES
import argparse
import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

LAYOUTS = {
    'central': '[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30[v]',
    'blur': '[0:v]split=2[b][f];[b]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,scale=1080:1920,setsar=1[bg];[f]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30[v]',
    'hibrido': '[0:v]scale=1080:1320:force_original_aspect_ratio=increase,crop=1080:1320,setsar=1,pad=1080:1920:0:300:color=0x101827,fps=30[v]',
}

def event_anchors(clip):
    start=float(clip['start_seconds'])
    duration=float(clip['duration_seconds'])
    anchors=[]
    for event in sorted(clip.get('events', []), key=lambda e:e['timestamp_seconds']):
        if event.get('event_type') not in ('knock','elimination'): continue
        t=float(event['timestamp_seconds'])-start
        if 0 <= t < duration:
            anchors.append(round(t,3))
    return sorted(set(anchors))

def dynamic_filter(layout, anchors):
    # Keep the full HUD in blur mode. Other layouts zoom only the gameplay area.
    if not anchors or layout == 'blur': return LAYOUTS[layout], []
    height=1920 if layout=='central' else 1320
    # Smooth cosine pulse: 0.6s approach, 0.8s hold, 0.8s release.
    pulses=[]
    for t in anchors:
        d=f'(on/30-{t:.3f})'
        pulses.append(f'if(between({d},-0.6,0),0.5*(1+cos(PI*{d}/0.6)),if(between({d},0,0.8),1,if(between({d},0.8,1.6),0.5*(1+cos(PI*({d}-0.8)/0.8)),0)))')
    pulse=pulses[0]
    for other in pulses[1:]: pulse=f'max({pulse},{other})'
    zoom=f'1+0.10*({pulse})'
    # Upscale before zoompan to reduce quantization jitter; one output per input frame.
    base=f'[0:v]scale=1080:{height}:force_original_aspect_ratio=increase,crop=1080:{height},setsar=1,fps=30,scale=2160:{height*2},zoompan=z=\'{zoom}\':x=\'iw/2-iw/zoom/2\':y=\'ih/2-ih/zoom/2\':d=1:s=1080x{height}:fps=30,setsar=1'
    if layout=='hibrido': base+=',pad=1080:1920:0:300:color=0x101827'
    return base+'[v]', anchors

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest', required=True, type=Path)
    p.add_argument('--clip', help='Clip ID, e.g. clip_001; omit for all rendered clips')
    p.add_argument('--layout', choices=['all', *LAYOUTS], default='all')
    p.add_argument('--static', action='store_true', help='Disable event zooms')
    p.add_argument('--encoder', choices=MODES, default='auto')
    a = p.parse_args()
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg: p.error('FFmpeg not found in PATH')
    encoder = EncoderSession(a.encoder, ffmpeg)
    data = json.loads(a.manifest.read_text(encoding='utf-8-sig'))
    rows = [c for c in data['clips'] if c.get('status') == 'rendered' and c.get('file') and (not a.clip or c['id'] == a.clip)]
    if not rows: p.error('No matching rendered clips')
    for c in rows:
        if not (a.manifest.parent / c['file']).is_file(): p.error('Missing clip: '+c['file'])
    layouts = list(LAYOUTS) if a.layout == 'all' else [a.layout]
    out = a.manifest.parent / 'edicoes' / datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__editor_v1.2')
    out.mkdir(parents=True)
    report = dict(editor_version='1.2', encoder_preference=a.encoder, source_manifest=str(a.manifest.resolve()), width=1080, height=1920, fps=30, edits=[])
    def save():
        tmp=out/'edits_manifest.tmp'; tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(out/'edits_manifest.json')
    save()
    total=len(rows)*len(layouts)
    for c in rows:
        src=a.manifest.parent/c['file']
        for layout in layouts:
            name=src.stem+'__'+layout+'__9x16.mp4'
            temp=out/(src.stem+'__'+layout+'.partial.mp4')
            filters, anchors = dynamic_filter(layout, [] if a.static else event_anchors(c))
            entry=dict(zoom_events_seconds=anchors, zoom_max=1.10 if anchors else 1.0, clip_id=c['id'],category=c.get('category'),layout=layout,source=str(src.resolve()),file=name,status='rendering')
            report['edits'].append(entry); save()
            print(f"[{len(report['edits'])}/{total}] {c['id']} | {layout}",flush=True)
            try:
                entry['encoding']=encoder.render([ffmpeg,'-hide_banner','-loglevel','error','-stats','-nostdin','-i',str(src),'-filter_complex_threads','2','-filter_complex',filters,'-map','[v]','-map','0:a:0?','-c:a','aac','-b:a','192k','-movflags','+faststart',str(temp)],quality=20)
                temp.replace(out/name); entry['status']='rendered'
            except BaseException as exc:
                entry['status']='interrupted' if isinstance(exc,KeyboardInterrupt) else 'failed'; entry['error']=str(exc); temp.unlink(missing_ok=True); save(); raise
            save()
    print('Relatorio:',out/'edits_manifest.json',flush=True)

if __name__=='__main__': main()
