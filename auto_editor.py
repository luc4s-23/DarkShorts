"""DarkShorts Auto Editor 1.0: vertical previews from a clips manifest."""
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

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest', required=True, type=Path)
    p.add_argument('--clip', help='Clip ID, e.g. clip_001; omit for all rendered clips')
    p.add_argument('--layout', choices=['all', *LAYOUTS], default='all')
    a = p.parse_args()
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg: p.error('FFmpeg not found in PATH')
    data = json.loads(a.manifest.read_text(encoding='utf-8-sig'))
    rows = [c for c in data['clips'] if c.get('status') == 'rendered' and c.get('file') and (not a.clip or c['id'] == a.clip)]
    if not rows: p.error('No matching rendered clips')
    for c in rows:
        if not (a.manifest.parent / c['file']).is_file(): p.error('Missing clip: '+c['file'])
    layouts = list(LAYOUTS) if a.layout == 'all' else [a.layout]
    out = a.manifest.parent / 'edicoes' / datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f__editor_v1.0')
    out.mkdir(parents=True)
    report = dict(editor_version='1.0', source_manifest=str(a.manifest.resolve()), width=1080, height=1920, fps=30, edits=[])
    def save():
        tmp=out/'edits_manifest.tmp'; tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(out/'edits_manifest.json')
    save()
    total=len(rows)*len(layouts)
    for c in rows:
        src=a.manifest.parent/c['file']
        for layout in layouts:
            name=src.stem+'__'+layout+'__9x16.mp4'
            temp=out/(src.stem+'__'+layout+'.partial.mp4')
            entry=dict(clip_id=c['id'],category=c.get('category'),layout=layout,source=str(src.resolve()),file=name,status='rendering')
            report['edits'].append(entry); save()
            print(f"[{len(report['edits'])}/{total}] {c['id']} | {layout}",flush=True)
            try:
                subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-stats','-nostdin','-i',str(src),'-filter_complex_threads','2','-filter_complex',LAYOUTS[layout],'-map','[v]','-map','0:a:0?','-c:v','libx264','-threads','4','-preset','fast','-crf','20','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-movflags','+faststart',str(temp)],check=True)
                temp.replace(out/name); entry['status']='rendered'
            except (subprocess.CalledProcessError,KeyboardInterrupt,OSError) as exc:
                entry['status']='interrupted' if isinstance(exc,KeyboardInterrupt) else 'failed'; entry['error']=str(exc); temp.unlink(missing_ok=True); save(); raise
            save()
    print('Relatorio:',out/'edits_manifest.json',flush=True)

if __name__=='__main__': main()
