import argparse
import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from darkshorts.media import ROOT, WORKSPACE, command_exists, find_tesseract, probe, analyze_gameplay, render_plan

def ensure_dirs():
    for p in [
        "input/gameplays","research","analysis","scripts","audio",
        "subtitles","editing","output","state"
    ]:
        (WORKSPACE / p).mkdir(parents=True, exist_ok=True)

def doctor():
    print("FORTNITE DARK CHANNEL — diagnóstico")
    print(f"Python: {sys.version.split()[0]}")
    for tool in ("ffmpeg", "ffprobe"):
        print(f"{tool}: {'OK' if command_exists(tool) else 'NÃO ENCONTRADO'}")
    try:
        import PIL
        print("Pillow: OK")
    except ImportError:
        print("Pillow: opcional, não instalado (folha de contato desativada)")
    print(f"tesseract: {'OK' if find_tesseract() else 'opcional, não encontrado (OCR da kill feed desativado)'}")
    if not command_exists("ffmpeg") or not command_exists("ffprobe"):
        print("\nInstale FFmpeg e adicione a pasta bin ao PATH. Depois abra um terminal novo.")
        return 1
    return 0

def scan():
    ensure_dirs()
    exts = {".mp4",".mov",".mkv",".webm",".avi"}
    videos = sorted(p for p in (WORKSPACE/"input/gameplays").iterdir() if p.is_file() and p.suffix.lower() in exts)
    if not videos:
        print("Nenhuma gameplay encontrada em workspace/input/gameplays/")
        return
    for p in videos:
        try:
            meta = probe(p)
            duration = float(meta.get("format",{}).get("duration",0))
            print(f"- {p.name} | {duration:.1f}s | {p.stat().st_size/1024/1024:.1f} MB")
        except Exception as e:
            print(f"- {p.name} | erro ao ler metadados: {e}")

def analyze(video_name, interval=0.5, detail_interval=0.25, low_detail_interval=1.0, pad=3.0, max_candidates=12, enable_ocr=True):
    ensure_dirs()
    video = Path(video_name)
    if not video.is_absolute():
        video = WORKSPACE/"input/gameplays"/video
    if not video.exists():
        raise FileNotFoundError(f"Não encontrei: {video}")
    out, manifest_path, report = analyze_gameplay(
        video,
        pass1_interval=interval,
        detail_interval=detail_interval,
        low_detail_interval=low_detail_interval,
        pad_before=pad,
        pad_after=pad,
        max_candidates=max_candidates,
        enable_ocr=enable_ocr,
    )
    pass1 = report["pass1"]
    pass2 = report["pass2"]
    ocr = report["ocr"]
    candidates = report["candidates"]
    print(f"Passagem 1 (~{pass1['approx_fps']} FPS): {pass1['frames_analyzed']} quadros analisados")
    print(f"Áudio: {pass1['audio_status']}")
    print(f"OCR: {ocr['status']}")
    print(f"Candidatos provisórios encontrados: {len(candidates)} | categorias: {report['category_counts']}")
    for c in candidates:
        print(
            f"- {c['id']} [{c['provisional_category']}] {c['start_seconds']:.1f}s..{c['end_seconds']:.1f}s "
            f"(investigado {c['investigated_start_seconds']:.1f}s..{c['investigated_end_seconds']:.1f}s @ {c['extraction_interval_seconds']}s) "
            f"conf={c['confidence']:.2f} | {c['selection_reason']}"
        )
    print(f"Quadros extraídos na passagem 2: {pass2['frames_extracted']}")
    print(f"Relatório JSON: {manifest_path}")
    print(f"Resultado: {out}")
    print("As categorias são hipóteses provisórias (NÃO confirmadas). Confira os contact_sheet.jpg em candidates/.")

def status():
    state_dir = WORKSPACE/"state"
    state_dir.mkdir(parents=True,exist_ok=True)
    files = list(state_dir.glob("*.json"))
    print(f"Registros de produção: {len(files)}")
    for f in files:
        try:
            d=json.loads(f.read_text(encoding="utf-8"))
            print(f"- {f.name}: {d.get('status','sem status')}")
        except Exception:
            print(f"- {f.name}: registro inválido")

def main():
    parser=argparse.ArgumentParser(description="Fortnite Dark Channel — ferramentas locais")
    sub=parser.add_subparsers(dest="cmd",required=True)
    sub.add_parser("doctor")
    sub.add_parser("scan")
    a=sub.add_parser("analyze")
    a.add_argument("--video",required=True)
    a.add_argument("--interval",type=float,default=0.5,help="Intervalo (s) da varredura geral (~2 FPS padrão)")
    a.add_argument("--detail-interval",type=float,default=0.25,help="Intervalo (s) para combate/eliminação provável")
    a.add_argument("--low-detail-interval",type=float,default=1.0,help="Intervalo (s) para candidatos menos relevantes")
    a.add_argument("--pad",type=float,default=3.0,help="Segundos extras antes/depois de cada candidato")
    a.add_argument("--max-candidates",type=int,default=12,help="Máximo de candidatos investigados")
    a.add_argument("--no-ocr",action="store_true",help="Desativa OCR local mesmo se o Tesseract estiver instalado")
    r=sub.add_parser("render")
    r.add_argument("--plan",required=True)
    sub.add_parser("status")
    args=parser.parse_args()
    ensure_dirs()
    try:
        if args.cmd=="doctor": return doctor()
        if args.cmd=="scan": scan()
        elif args.cmd=="analyze": analyze(args.video,args.interval,args.detail_interval,args.low_detail_interval,args.pad,args.max_candidates,not args.no_ocr)
        elif args.cmd=="render":
            if not command_exists("ffmpeg"): raise RuntimeError("FFmpeg não encontrado no PATH.")
            output=render_plan(args.plan)
            print(f"Vídeo renderizado: {output}")
            print("Assista ao vídeo inteiro antes de aprová-lo.")
        elif args.cmd=="status": status()
    except Exception as e:
        print(f"ERRO: {e}",file=sys.stderr)
        return 1
    return 0

if __name__=="__main__":
    raise SystemExit(main())
