import json
import math
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import unicodedata
from .quality import types_from_text
from array import array
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "workspace"

PROVISIONAL_CATEGORIES = (
    "possible_elimination",
    "possible_knock",
    "possible_combat",
    "possible_failed_engagement",
    "movement_or_scene_change",
    "unknown",
)

CATEGORY_PRIORITY = {
    "possible_elimination": 6,
    "possible_knock": 5,
    "possible_combat": 4,
    "possible_failed_engagement": 3,
    "unknown": 2,
    "movement_or_scene_change": 1,
}

# Regiões normalizadas do HUD do Fortnite (x0, y0, x1, y1)
HUD_REGIONS = {
    "center_combat": (0.25, 0.20, 0.75, 0.80),
    "experience_notification": (0.62, 0.27, 0.75, 0.36),
    "kill_feed": (0.00, 0.50, 0.44, 0.72),
    "elim_badge": (0.72, 0.25, 0.99, 0.42),
    # Notificação observada na parte inferior central da gravação de referência.
    "bottom_center_notification": (0.25, 0.72, 0.75, 0.96),
}

KNOCK_PATTERNS = (
    "atordoamento", "atordoou", "nocauteou", "nocauteado",
    "knocked down", "knocked out", "knockdown", "downed", "inimigo abatido",
)
ELIMINATION_PATTERNS = (
    "eliminacao", "eliminou", "eliminado", "eliminada",
    "enemy eliminated", "eliminated", "finalizou",
)
COMBAT_PATTERNS = ("escudo quebrado", "shield broken", "shield break")

# Mantido como alias de compatibilidade para consumidores antigos.
SPECIFIC_ELIM_PATTERNS = KNOCK_PATTERNS + ELIMINATION_PATTERNS

def command_exists(name):
    return shutil.which(name) is not None

def find_tesseract():
    """Localiza o binário do Tesseract OCR caso esteja instalado."""
    found = shutil.which("tesseract")
    if found:
        return found
    candidates = [
        Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
        Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
        Path.home() / "AppData" / "Local" / "Programs" / "Tesseract-OCR" / "tesseract.exe",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    return None

def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True)

def probe(path):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {path}")
    try:
        result = run([
            "ffprobe", "-v", "error", "-show_entries",
            "format=duration:stream=codec_type,width,height,r_frame_rate,codec_name,duration",
            "-of", "json", str(path)
        ])
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise RuntimeError(f"Erro ao ler metadados de '{path.name}' com ffprobe: {detail}") from exc
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Resposta inválida do ffprobe para '{path.name}'.") from exc

def _extract_duration(meta):
    candidates = [meta.get("format", {}).get("duration")]
    for stream in meta.get("streams", []):
        if stream.get("codec_type") == "video":
            candidates.append(stream.get("duration"))
    for raw in candidates:
        if raw is None or raw == "N/A":
            continue
        try:
            val = float(raw)
            if math.isfinite(val) and val > 0:
                return val
        except (TypeError, ValueError):
            continue
    return 0.0

def _format_timestamp(seconds):
    seconds = max(0.0, float(seconds))
    mins = int(seconds // 60)
    secs = seconds - mins * 60
    return f"{mins:02d}:{secs:04.1f}"

def _normalize_text_for_match(text):
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", ascii_only.lower())).strip()

def _classify_ocr_text(text, confidence=1.0):
    """Classifica texto do HUD sem confundir nocaute com eliminação."""
    norm = _normalize_text_for_match(text)
    def matches(patterns):
        return [kw for kw in patterns if re.search(r"\b" + re.escape(kw) + r"\b", norm)]
    kinds = types_from_text(text)
    knock = matches(KNOCK_PATTERNS) if 'knock' in kinds else []
    elimination = matches(ELIMINATION_PATTERNS) if 'elimination' in kinds else []
    combat = matches(COMBAT_PATTERNS) if 'combat' in kinds else []
    if 'combat' in kinds and not combat:
        combat = ['assistência explícita']
    reliable = confidence >= 0.40 and len(norm) >= 4
    event_type = "elimination" if elimination else ("knock" if knock else ("combat" if combat else None))
    return {
        "detected_event_type": event_type if reliable else None,
        "knock_evidence": bool(knock) and reliable,
        "elimination_evidence": bool(elimination) and reliable,
        "combat_evidence": bool(combat) and reliable,
        "matched_knock_keywords": knock,
        "matched_elimination_keywords": elimination,
        "matched_combat_keywords": combat,
        "specific_elimination_evidence": bool(elimination or knock) and reliable,
    }

def _parse_tesseract_tsv(tsv_text):
    """Extrai texto, confiança e tipo de evento reconhecido no OCR."""
    words = []
    confs = []
    lines = tsv_text.splitlines()
    for line in lines[1:]:
        cols = line.split("\t")
        if len(cols) < 12:
            continue
        raw_word = cols[11].strip()
        if not raw_word:
            continue
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        if conf < 25:
            continue
        words.append(raw_word)
        confs.append(max(0.0, min(100.0, conf)))
    if not words:
        return None
    preserved_text = " ".join(words)
    avg_conf = round((sum(confs) / len(confs)) / 100.0, 3)
    event = _classify_ocr_text(preserved_text, avg_conf)
    return {
        "text": preserved_text,
        "confidence": avg_conf,
        "matched_keywords": event["matched_knock_keywords"] + event["matched_elimination_keywords"] + event["matched_combat_keywords"],
        **event,
    }

def _correlate_event_timeline(events, window_seconds=12.0):
    """Relaciona nocaute com eliminação posterior, sem promovê-los a confirmação."""
    # Agrupa leituras consecutivas por tipo; não identifica o adversário.
    timeline = []
    last = {}
    for event in sorted(events, key=lambda e: e["timestamp_seconds"]):
        kind = event["event_type"]
        ts = event["timestamp_seconds"]
        prev = last.get(kind)
        if prev and ts - prev["last_seen_seconds"] <= 1.0:
            prev["last_seen_seconds"] = ts
            prev["observations"] += 1
            if event["region"] not in prev["regions"]:
                prev["regions"].append(event["region"])
        else:
            entry = dict(event, last_seen_seconds=ts, observations=1, regions=[event["region"]])
            timeline.append(entry)
            last[kind] = entry
    for knock in (e for e in timeline if e["event_type"] == "knock"):
        later = next((e for e in timeline if e["event_type"] == "elimination" and
                      0 < e["timestamp_seconds"] - knock["timestamp_seconds"] <= window_seconds), None)
        knock["followed_by_elimination_within_12s"] = later is not None
        if later:
            knock["correlated_elimination_timestamp_seconds"] = later["timestamp_seconds"]
    return timeline

def _get_tesseract_lang(tesseract_cmd):
    try:
        res = subprocess.run(
            [tesseract_cmd, "--list-langs"],
            capture_output=True, text=True, check=True, timeout=5
        )
        langs = {line.strip().lower() for line in res.stdout.splitlines()}
        if "por" in langs and "eng" in langs:
            return "por+eng"
        if "por" in langs:
            return "por"
    except Exception:
        pass
    return "eng"

def _run_ocr_on_candidate(video, cand, tesseract_cmd, tesseract_lang, sample_interval=0.5):
    """Batch extraction and OCR of the validated XP region, in bounded chunks."""
    if not tesseract_cmd:
        return []
    start = cand["investigated_start_seconds"]
    end = cand["investigated_end_seconds"]
    count = max(1, int(math.ceil(max(0,end-start)/sample_interval - 1e-6)))
    results = []
    import time
    started = time.monotonic()
    for offset in range(0, count, 40):
        n = min(40, count-offset)
        ts = start + offset*sample_interval
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                 "-ss", f"{ts:.3f}", "-i", str(video), "-an",
                 "-vf", f"fps=1/{sample_interval},format=rgb24,crop=iw*0.13:ih*0.09:iw*0.62:ih*0.27,scale=iw*4:ih*4,format=gray",
                 "-frames:v", str(n), str(tmp / "frame_%05d.png")])
            frames = sorted(tmp.glob("frame_*.png"))
            if not frames:
                continue
            listing = tmp / "images.txt"
            listing.write_text("".join(str(f)+"\n" for f in frames), encoding="utf-8")
            import os
            env = dict(os.environ, OMP_THREAD_LIMIT="2")
            proc = subprocess.run([tesseract_cmd, str(listing), "stdout", "-l", tesseract_lang,
                                   "--psm", "6", "tsv"], capture_output=True, encoding="utf-8",
                                  errors="replace", timeout=180, env=env)
            if proc.returncode != 0:
                raise RuntimeError(f"OCR falhou: {proc.stderr}")
            pages = {}
            lines = proc.stdout.splitlines()
            for line in lines[1:]:
                cols = line.split("\t")
                if len(cols) >= 12 and cols[1].isdigit():
                    pages.setdefault(int(cols[1]), []).append(line)
            for page, rows in sorted(pages.items()):
                if not 1 <= page <= len(frames):
                    continue
                parsed = _parse_tesseract_tsv(lines[0]+"\n"+"\n".join(rows))
                if parsed and len(parsed["text"]) >= 4:
                    results.append(dict(parsed, timestamp_seconds=round(ts+(page-1)*sample_interval,2),
                                        region="experience_notification"))
        done = min(count, offset+n)
        elapsed = time.monotonic()-started
        print(f"  OCR: {done}/{count} amostras | {elapsed:.0f}s | restante nesta janela ~{elapsed/done*(count-done):.0f}s", flush=True)
    return results

def _build_contact_sheet(frame_items, sheet_path, cols=4):
    """Gera uma folha de contato com rótulos opcionais via Pillow."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    if not frame_items:
        return None
    thumbs = []
    for path, label in frame_items:
        try:
            with Image.open(path) as src:
                im = src.convert("RGB")
                im.thumbnail((240, 150))
                thumbs.append((label, im.copy()))
        except Exception:
            continue
    if not thumbs:
        return None
    cols = max(1, min(cols, len(thumbs)))
    rows = (len(thumbs) + cols - 1) // cols
    cell_w, cell_h = 260, 182
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), "white")
    draw = ImageDraw.Draw(sheet)
    for i, (label, im) in enumerate(thumbs):
        x, y = (i % cols) * cell_w, (i // cols) * cell_h
        sheet.paste(im, (x + 10, y + 24))
        draw.text((x + 10, y + 5), label, fill="black")
    sheet.save(sheet_path, quality=88)
    return sheet_path

def create_analysis_run_dir(video):
    """Cria um diretório de saída único para não sobrescrever análises anteriores."""
    video = Path(video).resolve()
    base = WORKSPACE / "analysis" / video.stem
    base.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S__analise_v2.4")
    candidate = base / stamp
    suffix = 1
    while candidate.exists():
        candidate = base / f"{stamp}_{suffix:02d}"
        suffix += 1
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate

def _robust_spread(values, center):
    if len(values) < 2:
        return 0.0
    deviations = [abs(v - center) for v in values]
    mad = statistics.median(deviations)
    if mad > 1e-9:
        return 1.4826 * mad
    return statistics.pstdev(values)

def _build_region_indices(width, height):
    """Pré-calcula índices de pixels para regiões de combate, kill feed e badge de eliminação."""
    def box_indices(rx0, ry0, rx1, ry1):
        x0 = max(0, int(rx0 * width))
        x1 = min(width, int(math.ceil(rx1 * width)))
        y0 = max(0, int(ry0 * height))
        y1 = min(height, int(math.ceil(ry1 * height)))
        indices = []
        for y in range(y0, y1):
            row_start = y * width
            indices.extend(range(row_start + x0, row_start + x1))
        return tuple(indices)

    return {
        "center_combat": box_indices(*HUD_REGIONS["center_combat"]),
        "kill_feed": box_indices(*HUD_REGIONS["kill_feed"]),
        "elim_badge": box_indices(*HUD_REGIONS["elim_badge"]),
    }

def _region_diff_score(prev_frame, curr_frame, indices, diff_thresh=18):
    if not indices:
        return 0.0
    total = 0
    changed = 0
    for idx in indices:
        a = prev_frame[idx]
        b = curr_frame[idx]
        d = a - b if a >= b else b - a
        total += d
        if d >= diff_thresh:
            changed += 1
    n = len(indices)
    mean_diff = total / (n * 255.0)
    ratio = changed / n
    return 0.55 * mean_diff + 0.45 * ratio

def _extract_visual_pass1_metrics(video, sample_interval=0.5, width=160, height=90):
    """Extrai quadros reduzidos (~2 FPS padrão) via pipe rawvideo e calcula indicadores globais e por região."""
    frame_size = width * height
    regions = _build_region_indices(width, height)
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", str(video),
        "-vf", f"fps=1/{sample_interval},scale={width}:{height}",
        "-an", "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"
    ]
    metrics = []
    prev_frame = None
    prev_mean_luma = None
    frame_idx = 0
    with tempfile.SpooledTemporaryFile(max_size=65536, mode="w+b") as err_file:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err_file)
        try:
            while True:
                buf = bytearray()
                while len(buf) < frame_size:
                    chunk = proc.stdout.read(frame_size - len(buf))
                    if not chunk:
                        break
                    buf.extend(chunk)
                if len(buf) < frame_size:
                    break
                curr = bytes(buf)
                mean_luma = sum(curr) / (frame_size * 255.0)
                if prev_frame is None:
                    mean_abs_diff = 0.0
                    changed_ratio = 0.0
                    luma_delta = 0.0
                    center_score = 0.0
                    kill_feed_change = 0.0
                    elim_badge_change = 0.0
                else:
                    total_diff = 0
                    changed = 0
                    for a, b in zip(prev_frame, curr):
                        d = a - b if a >= b else b - a
                        total_diff += d
                        if d >= 20:
                            changed += 1
                    mean_abs_diff = total_diff / (frame_size * 255.0)
                    changed_ratio = changed / frame_size
                    luma_delta = abs(mean_luma - prev_mean_luma)
                    center_score = _region_diff_score(prev_frame, curr, regions["center_combat"], diff_thresh=18)
                    kill_feed_change = _region_diff_score(prev_frame, curr, regions["kill_feed"], diff_thresh=22)
                    elim_badge_change = _region_diff_score(prev_frame, curr, regions["elim_badge"], diff_thresh=22)
                visual_score = 0.45 * mean_abs_diff + 0.35 * changed_ratio + 0.20 * luma_delta
                metrics.append({
                    "index": frame_idx,
                    "timestamp_seconds": round(frame_idx * sample_interval, 2),
                    "mean_luma": round(mean_luma, 4),
                    "mean_abs_diff": round(mean_abs_diff, 4),
                    "changed_pixel_ratio": round(changed_ratio, 4),
                    "luma_delta": round(luma_delta, 4),
                    "visual_score": round(visual_score, 4),
                    "center_action_score": round(center_score, 4),
                    "kill_feed_change": round(kill_feed_change, 4),
                    "elim_badge_change": round(elim_badge_change, 4),
                })
                prev_frame = curr
                prev_mean_luma = mean_luma
                frame_idx += 1
        finally:
            if proc.stdout:
                proc.stdout.close()
            ret = proc.wait()
        if ret != 0:
            err_file.seek(0)
            err_text = err_file.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"FFmpeg falhou na varredura visual: {err_text or f'código {ret}'}")
    if not metrics:
        raise RuntimeError("Nenhum quadro pôde ser lido durante a varredura visual.")
    return metrics

def _extract_audio_pass1_metrics(video, sample_interval=0.5, sample_rate=4000):
    """Analisa variações de volume em janelas alinhadas com a varredura da Passagem 1."""
    samples_per_bin = max(1, int(round(sample_rate * sample_interval)))
    bytes_per_bin = samples_per_bin * 2
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", str(video),
        "-vn", "-ac", "1", "-ar", str(sample_rate),
        "-f", "s16le", "pipe:1"
    ]
    bins = []
    idx = 0
    with tempfile.SpooledTemporaryFile(max_size=65536, mode="w+b") as err_file:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err_file)
        try:
            while True:
                buf = bytearray()
                while len(buf) < bytes_per_bin:
                    chunk = proc.stdout.read(bytes_per_bin - len(buf))
                    if not chunk:
                        break
                    buf.extend(chunk)
                usable = len(buf) - (len(buf) % 2)
                if usable < 2:
                    break
                arr = array("h")
                arr.frombytes(buf[:usable])
                if sys.byteorder != "little":
                    arr.byteswap()
                sq_sum = 0
                peak = 0
                for s in arr:
                    sq_sum += s * s
                    a = -s if s < 0 else s
                    if a > peak:
                        peak = a
                rms = math.sqrt(sq_sum / len(arr))
                rms_db = max(-90.0, 20.0 * math.log10(max(rms, 1e-9) / 32768.0))
                peak_db = max(-90.0, 20.0 * math.log10(max(peak, 1e-9) / 32768.0))
                bins.append({
                    "index": idx,
                    "timestamp_seconds": round(idx * sample_interval, 2),
                    "rms_db": round(rms_db, 2),
                    "peak_db": round(peak_db, 2),
                })
                idx += 1
        finally:
            if proc.stdout:
                proc.stdout.close()
            ret = proc.wait()
        if ret != 0:
            err_file.seek(0)
            err_text = err_file.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError(err_text or f"código {ret}")
    if not bins:
        return []
    global_median_db = statistics.median(b["rms_db"] for b in bins)
    lookback = max(4, int(round(5.0 / sample_interval)))
    for i, b in enumerate(bins):
        hist = [bins[j]["rms_db"] for j in range(max(0, i - lookback), i)]
        local_base = statistics.median(hist) if hist else global_median_db
        b["audio_delta_db"] = round(max(0.0, b["rms_db"] - local_base), 2)
        b["above_global_db"] = round(max(0.0, b["rms_db"] - global_median_db), 2)
    return bins

def _classify_and_score_group(group, has_audio_bins, ocr_results=None):
    """Classifica um grupo candidato em categoria provisória sem confirmar o evento."""
    v_items = [p["visual"] for p in group]
    a_items = [p["audio"] for p in group if p["audio"] is not None]
    ocr_results = ocr_results or []

    max_v = max(x["visual_score"] for x in v_items)
    max_center = max(x["center_action_score"] for x in v_items)
    max_kf = max(x["kill_feed_change"] for x in v_items)
    max_eb = max(x["elim_badge_change"] for x in v_items)
    max_ratio = max(x["changed_pixel_ratio"] for x in v_items)
    max_luma = max(x["luma_delta"] for x in v_items)

    seq_center_hits = sum(1 for p in group if p["flags"]["center_active"])
    seq_visual_hits = sum(1 for p in group if p["flags"]["visual_active"] or p["flags"]["center_active"])
    hud_kf_hits = sum(1 for p in group if p["flags"]["hud_kf_spike"])
    hud_eb_hits = sum(1 for p in group if p["flags"]["hud_eb_spike"])
    scene_jump_hits = sum(1 for p in group if p["flags"]["scene_or_ui_jump"])

    audio_hits = sum(1 for p in group if p["flags"]["audio_spike"] or p["flags"]["audio_elevated"])
    strong_audio_hits = sum(1 for p in group if p["flags"]["audio_spike"])
    max_delta_db = max((x["audio_delta_db"] for x in a_items), default=0.0)
    max_rms_db = max((x["rms_db"] for x in a_items), default=-90.0)

    local_ocr = [r for r in ocr_results if r.get("region") in ("experience_notification", "bottom_center_notification", "elim_badge")]
    ocr_knocks = [r for r in local_ocr if r.get("knock_evidence") or r.get("detected_event_type") == "knock"]
    ocr_eliminations = [r for r in local_ocr if r.get("elimination_evidence") or r.get("detected_event_type") == "elimination"]
    ocr_specific = ocr_knocks + ocr_eliminations
    reasons = []

    # Determinação provisória: texto explícito tem precedência sobre sinais indiretos.
    if ocr_eliminations:
        category = "possible_elimination"
        reasons.append("OCR encontrou texto específico compatível com eliminação")
    elif ocr_knocks:
        category = "possible_knock"
        reasons.append("OCR encontrou texto específico compatível com nocaute/atordoamento")
    elif any(r.get("combat_evidence") for r in local_ocr):
        category = "possible_combat"
        reasons.append("OCR encontrou texto compatível com escudo quebrado")
    elif (hud_eb_hits >= 1 or hud_kf_hits >= 1) and (
        (audio_hits >= 1 and seq_center_hits >= 1)
        or ((audio_hits >= 1 or seq_center_hits >= 2) and scene_jump_hits == 0)
    ):
        category = "possible_combat"
        reasons.append("alteração de HUD combinada com sinais de combate; evento não identificado pelo OCR")
    elif (
        (seq_center_hits >= 2 and (audio_hits >= 1 or not has_audio_bins))
        or (seq_visual_hits >= 2 and strong_audio_hits >= 1)
        or (seq_center_hits >= 3 and scene_jump_hits == 0)
    ):
        category = "possible_combat"
        reasons.append(f"sequência de {max(seq_center_hits, seq_visual_hits)} quadros próximos com ação visual")
        if audio_hits >= 1:
            reasons.append("atividade de áudio coincidente com a sequência visual")
        if hud_kf_hits >= 1 or hud_eb_hits >= 1:
            reasons.append("variação secundária na área de kill feed/HUD")
    elif scene_jump_hits >= 1 or (max_ratio >= 0.55 and audio_hits == 0):
        category = "movement_or_scene_change"
        if max_luma >= 0.09 or max_ratio >= 0.65:
            reasons.append("mudança ampla de quadro ou abertura de menu/interface sem pico de combate")
        else:
            reasons.append("variação visual contínua sem indício forte de combate")
    else:
        category = "unknown"
        if strong_audio_hits >= 1:
            reasons.append("salto de volume no áudio sem sequência visual de combate definida")
        elif hud_kf_hits >= 1 or hud_eb_hits >= 1:
            reasons.append("alteração isolada na região do HUD sem suporte audiovisual")
        else:
            reasons.append("variação audiovisual moderada que requer inspeção manual")

    # Cálculo conservador de confiança (máximo 0.85 sem revisão humana)
    conf = 0.22
    conf += min(0.22, seq_center_hits * 0.07)
    if has_audio_bins and audio_hits >= 1:
        conf += min(0.22, 0.08 + max(0.0, max_delta_db) / 45.0)
    if hud_kf_hits >= 1 or hud_eb_hits >= 1:
        conf += 0.12
    if ocr_specific:
        conf += 0.20
    if category == "movement_or_scene_change":
        conf = min(conf, 0.45)
    elif category == "unknown":
        conf = min(conf, 0.55)
    confidence = round(max(0.15, min(0.85, conf)), 3)

    if not reasons:
        reasons.append("sinal detectado acima da linha de base")

    visual_ind = {
        "max_visual_score": round(max_v, 4),
        "mean_visual_score": round(sum(x["visual_score"] for x in v_items) / len(v_items), 4),
        "max_mean_abs_diff": round(max(x["mean_abs_diff"] for x in v_items), 4),
        "max_changed_pixel_ratio": round(max_ratio, 4),
        "max_luma_delta": round(max_luma, 4),
        "max_center_action_score": round(max_center, 4),
        "max_kill_feed_change": round(max_kf, 4),
        "max_elim_badge_change": round(max_eb, 4),
        "active_sequence_frames": seq_visual_hits,
        "center_sequence_frames": seq_center_hits,
    }
    if a_items:
        audio_ind = {
            "available": True,
            "max_rms_db": round(max_rms_db, 2),
            "max_peak_db": round(max(x["peak_db"] for x in a_items), 2),
            "max_audio_delta_db": round(max_delta_db, 2),
            "max_above_global_db": round(max(x["above_global_db"] for x in a_items), 2),
            "active_audio_bins": audio_hits,
        }
    else:
        audio_ind = {
            "available": False,
            "max_rms_db": None,
            "max_peak_db": None,
            "max_audio_delta_db": None,
            "max_above_global_db": None,
            "active_audio_bins": 0,
        }

    # Lista de evidências com timestamp
    evidences = []
    for p in group:
        ts = p["timestamp"]
        fl = p["flags"]
        if fl["hud_eb_spike"]:
            evidences.append({
                "timestamp_seconds": ts,
                "type": "hud_elim_badge",
                "signal": "elim_badge_change",
                "value": p["visual"]["elim_badge_change"],
                "detail": "Alteração localizada na área de badge de eliminação/XP",
            })
        if fl["hud_kf_spike"]:
            evidences.append({
                "timestamp_seconds": ts,
                "type": "hud_kill_feed",
                "signal": "kill_feed_change",
                "value": p["visual"]["kill_feed_change"],
                "detail": "Alteração localizada na região da kill feed",
            })
        if fl["center_active"] or fl["visual_active"]:
            evidences.append({
                "timestamp_seconds": ts,
                "type": "visual",
                "signal": "center_action_score" if fl["center_active"] else "visual_score",
                "value": p["visual"]["center_action_score"] if fl["center_active"] else p["visual"]["visual_score"],
                "detail": "Atividade visual na zona central" if fl["center_active"] else "Mudança visual global",
            })
        if p["audio"] is not None and (fl["audio_spike"] or fl["audio_elevated"]):
            evidences.append({
                "timestamp_seconds": ts,
                "type": "audio",
                "signal": "audio_delta_db",
                "value": p["audio"]["audio_delta_db"],
                "detail": f"RMS {p['audio']['rms_db']} dBFS (pico {p['audio']['peak_db']} dBFS)",
            })
    for r in ocr_results:
        evidences.append({
            "timestamp_seconds": r["timestamp_seconds"],
            "type": "ocr",
            "signal": r["region"],
            "value": r["confidence"],
            "detail": f"OCR ({r['region']}): {r['text']}",
        })
    evidences.sort(key=lambda item: item["timestamp_seconds"])
    event_timeline = _correlate_event_timeline(
        [{"timestamp_seconds": r["timestamp_seconds"], "event_type": kind, "region": r["region"], "text": r["text"]}
         for r in local_ocr if r.get("confidence",0)>=.40
         for kind in sorted(types_from_text(r.get("text","")))],
        window_seconds=12.0,
    )

    return {
        "provisional_category": category,
        "confidence": confidence,
        "classification_reasons": reasons,
        "selection_reason": "; ".join(reasons),
        "visual_indicators": visual_ind,
        "audio_indicators": audio_ind,
        "ocr_results": ocr_results,
        "event_timeline": event_timeline,
        "evidences": evidences,
    }

def _detect_candidates_v2(
    visual_metrics,
    audio_metrics,
    duration,
    sample_interval=0.5,
    pad_before=3.0,
    pad_after=3.0,
    merge_gap=2.5,
    max_candidates=12,
):
    """Detector v2: prioriza sequências visuais + áudio + sinais de HUD/kill feed."""
    n = len(visual_metrics)
    if n < 2:
        return [], {
            "visual_score_median": 0.0,
            "visual_threshold": 0.0,
            "center_action_threshold": 0.0,
            "kill_feed_threshold": 0.0,
            "elim_badge_threshold": 0.0,
            "audio_rms_median_db": None,
            "audio_delta_threshold_db": None,
        }

    tail_v = visual_metrics[1:]
    v_med = statistics.median(m["visual_score"] for m in tail_v)
    v_spread = _robust_spread([m["visual_score"] for m in tail_v], v_med)
    v_thresh = max(0.020, v_med + max(0.016, 2.0 * v_spread))

    c_med = statistics.median(m["center_action_score"] for m in tail_v)
    c_spread = _robust_spread([m["center_action_score"] for m in tail_v], c_med)
    c_thresh = max(0.022, c_med + max(0.016, 1.9 * c_spread))

    kf_med = statistics.median(m["kill_feed_change"] for m in tail_v)
    kf_spread = _robust_spread([m["kill_feed_change"] for m in tail_v], kf_med)
    kf_thresh = max(0.040, kf_med + max(0.025, 2.8 * kf_spread))

    eb_med = statistics.median(m["elim_badge_change"] for m in tail_v)
    eb_spread = _robust_spread([m["elim_badge_change"] for m in tail_v], eb_med)
    eb_thresh = max(0.045, eb_med + max(0.028, 3.0 * eb_spread))

    has_audio_bins = bool(audio_metrics)
    if has_audio_bins:
        rms_vals = [b["rms_db"] for b in audio_metrics]
        delta_vals = [b["audio_delta_db"] for b in audio_metrics]
        a_med = statistics.median(rms_vals)
        a_spread = _robust_spread(rms_vals, a_med)
        d_med = statistics.median(delta_vals)
        d_spread = _robust_spread(delta_vals, d_med)
        a_delta_thresh = max(4.0, d_med + max(2.8, 2.2 * d_spread))
        a_high_thresh = min(-24.0, max(-50.0, a_med + max(6.0, 2.0 * a_spread)))
    else:
        a_med = None
        a_delta_thresh = None
        a_high_thresh = None

    # Passo A: flags por quadro de 0,5s
    frame_flags = []
    for i, vm in enumerate(visual_metrics):
        if i == 0:
            frame_flags.append(None)
            continue
        am = audio_metrics[i] if (has_audio_bins and i < len(audio_metrics)) else None
        center_active = vm["center_action_score"] >= c_thresh
        visual_active = vm["visual_score"] >= v_thresh
        is_wide_jump = vm["changed_pixel_ratio"] >= 0.65 or vm["luma_delta"] >= 0.11
        hud_kf_spike = vm["kill_feed_change"] >= kf_thresh and not is_wide_jump
        hud_eb_spike = vm["elim_badge_change"] >= eb_thresh and not is_wide_jump
        audio_spike = False
        audio_elevated = False
        if am is not None and am["rms_db"] > -56.0:
            audio_spike = (
                (am["audio_delta_db"] >= a_delta_thresh and am["above_global_db"] >= 6.0)
                or am["rms_db"] >= a_high_thresh
            )
            audio_elevated = audio_spike or (
                am["audio_delta_db"] >= max(2.5, 0.6 * a_delta_thresh)
                and am["above_global_db"] >= 4.0
            )
        scene_or_ui_jump = is_wide_jump and not audio_spike
        frame_flags.append({
            "center_active": center_active,
            "visual_active": visual_active,
            "hud_kf_spike": hud_kf_spike,
            "hud_eb_spike": hud_eb_spike,
            "audio_spike": audio_spike,
            "audio_elevated": audio_elevated,
            "scene_or_ui_jump": scene_or_ui_jump,
        })

    # Passo B: avaliar janelas temporais (evita selecionar ruído/pico isolado sem sequência)
    half_win = max(2, int(round(1.0 / sample_interval)))
    active_points = []
    for i in range(1, n):
        fl = frame_flags[i]
        lo = max(1, i - half_win)
        hi = min(n, i + half_win + 1)
        win_flags = [frame_flags[j] for j in range(lo, hi) if frame_flags[j] is not None]
        seq_center = sum(1 for f in win_flags if f["center_active"])
        seq_visual = sum(1 for f in win_flags if f["center_active"] or f["visual_active"])
        seq_audio = sum(1 for f in win_flags if f["audio_spike"] or f["audio_elevated"])
        has_hud = fl["hud_kf_spike"] or fl["hud_eb_spike"]

        keep = False
        if has_hud and (seq_audio >= 1 or seq_center >= 1):
            keep = True
        elif seq_center >= 2 and (seq_audio >= 1 or not has_audio_bins):
            keep = True
        elif fl["audio_spike"] and seq_visual >= 1:
            keep = True
        elif fl["audio_spike"] and seq_audio >= 2:
            keep = True
        elif fl["scene_or_ui_jump"] and seq_visual >= 2:
            keep = True
        elif not has_audio_bins and seq_center >= 2:
            keep = True

        if keep:
            active_points.append({
                "index": i,
                "timestamp": visual_metrics[i]["timestamp_seconds"],
                "visual": visual_metrics[i],
                "audio": audio_metrics[i] if (has_audio_bins and i < len(audio_metrics)) else None,
                "flags": fl,
            })

    stats = {
        "visual_score_median": round(v_med, 4),
        "visual_threshold": round(v_thresh, 4),
        "center_action_threshold": round(c_thresh, 4),
        "kill_feed_threshold": round(kf_thresh, 4),
        "elim_badge_threshold": round(eb_thresh, 4),
        "audio_rms_median_db": round(a_med, 2) if a_med is not None else None,
        "audio_delta_threshold_db": round(a_delta_thresh, 2) if a_delta_thresh is not None else None,
    }
    if not active_points:
        return [], stats

    # Agrupar pontos próximos
    raw_groups = []
    current = [active_points[0]]
    for pt in active_points[1:]:
        if pt["timestamp"] - current[-1]["timestamp"] <= merge_gap:
            current.append(pt)
        else:
            raw_groups.append(current)
            current = [pt]
    raw_groups.append(current)

    def build_group_candidate(group):
        start_s = max(0.0, group[0]["timestamp"] - sample_interval)
        end_s = min(duration, group[-1]["timestamp"] + sample_interval * 0.5)
        if end_s <= start_s:
            end_s = min(duration, start_s + sample_interval)
        win_start = max(0.0, start_s - pad_before)
        win_end = min(duration, end_s + pad_after)
        classified = _classify_and_score_group(group, has_audio_bins)
        classified.update({
            "start_seconds": round(start_s, 2),
            "end_seconds": round(end_s, 2),
            "investigated_start_seconds": round(win_start, 2),
            "investigated_end_seconds": round(win_end, 2),
            "_points": group,
        })
        return classified

    candidates = [build_group_candidate(g) for g in raw_groups]

    # Mesclar janelas sobrepostas ou adjacentes
    merged = []
    for cand in candidates:
        if not merged:
            merged.append(cand)
            continue
        prev = merged[-1]
        if cand["investigated_start_seconds"] <= prev["investigated_end_seconds"] + 1.0:
            merged[-1] = build_group_candidate(prev["_points"] + cand["_points"])
        else:
            merged.append(cand)

    # Priorizar combate / possível eliminação e limitar movimentação irrelevante
    if max_candidates and len(merged) > max_candidates:
        merged = sorted(
            merged,
            key=lambda c: (CATEGORY_PRIORITY[c["provisional_category"]], c["confidence"]),
            reverse=True,
        )[:max_candidates]
        merged = sorted(merged, key=lambda c: c["investigated_start_seconds"])

    # Limitar excesso de movement_or_scene_change quando já há candidatos fortes de combate/eliminação
    strong_count = sum(
        1 for c in merged if c["provisional_category"] in ("possible_elimination", "possible_combat")
    )
    if max_candidates and strong_count >= 2:
        filtered = []
        movement_kept = 0
        for c in merged:
            if c["provisional_category"] == "movement_or_scene_change":
                if movement_kept < 2:
                    filtered.append(c)
                    movement_kept += 1
            else:
                filtered.append(c)
        merged = filtered

    return merged, stats

def _investigate_candidates_pass2(
    video,
    out_dir,
    candidates,
    high_detail_interval=0.25,
    low_detail_interval=1.0,
    frame_width=480,
):
    """Passagem 2 adaptativa: 0,25 s para combate/eliminação provável; frequência menor para demais."""
    candidates_dir = out_dir / "candidates"
    candidates_dir.mkdir(parents=True, exist_ok=True)
    all_frame_relpaths = []

    enriched = []
    for idx, cand in enumerate(candidates, 1):
        cand_id = f"cand_{idx:03d}"
        cand_dir = candidates_dir / cand_id
        cand_dir.mkdir(parents=True, exist_ok=True)
        cat = cand["provisional_category"]
        if cat in ("possible_elimination", "possible_knock", "possible_combat", "possible_failed_engagement"):
            detail_interval = high_detail_interval
        elif cat == "unknown":
            detail_interval = min(low_detail_interval, max(high_detail_interval, 0.5))
        else:
            detail_interval = low_detail_interval

        win_start = cand["investigated_start_seconds"]
        win_end = cand["investigated_end_seconds"]
        span = max(detail_interval, win_end - win_start)
        pattern = cand_dir / "frame_%05d.jpg"
        try:
            run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{win_start:.3f}", "-i", str(video), "-t", f"{span:.3f}",
                "-vf", f"fps=1/{detail_interval},scale={frame_width}:-1",
                "-q:v", "3", str(pattern)
            ])
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            raise RuntimeError(f"Falha ao extrair quadros do candidato {cand_id}: {detail}") from exc

        frames = sorted(cand_dir.glob("frame_*.jpg"))
        frame_records = []
        sheet_items = []
        for f_idx, frame_path in enumerate(frames):
            ts = round(min(win_end, win_start + f_idx * detail_interval), 2)
            rel_path = frame_path.relative_to(out_dir).as_posix()
            all_frame_relpaths.append(rel_path)
            frame_records.append({
                "file": rel_path,
                "timestamp_seconds": ts,
            })
            sheet_items.append((frame_path, f"{frame_path.name} | {_format_timestamp(ts)}"))

        sheet_file = _build_contact_sheet(sheet_items, cand_dir / "contact_sheet.jpg", cols=4)
        enriched.append({
            "id": cand_id,
            "provisional_category": cat,
            "status": "unconfirmed_candidate",
            "confirmed": False,
            "requires_human_review": True,
            "confidence": cand["confidence"],
            "start_seconds": cand["start_seconds"],
            "end_seconds": cand["end_seconds"],
            "investigated_start_seconds": win_start,
            "investigated_end_seconds": win_end,
            "extraction_interval_seconds": detail_interval,
            "classification_reasons": cand["classification_reasons"],
            "selection_reason": cand["selection_reason"],
            "visual_indicators": cand["visual_indicators"],
            "audio_indicators": cand["audio_indicators"],
            "ocr_results": cand["ocr_results"],
            "event_timeline": cand.get("event_timeline", []),
            "discovery_source": cand.get("discovery_source","audiovisual_window"),
            "evidences": cand["evidences"],
            "frames_dir": cand_dir.relative_to(out_dir).as_posix(),
            "frames": frame_records,
            "contact_sheet": sheet_file.relative_to(out_dir).as_posix() if sheet_file else None,
            "note": (
                "Categoria provisória (hipótese baseada em sinais visuais, áudio e OCR opcional). "
                "NÃO é confirmação de eliminação, combate ou acontecimento."
            ),
        })
    return enriched, all_frame_relpaths

def uncovered_ranges(candidates, duration, minimum=0.75):
    """Complement of investigated windows; skip sub-sample-sized gaps."""
    cursor=0.0
    gaps=[]
    for start,end in sorted((max(0,c["investigated_start_seconds"]),min(duration,c["investigated_end_seconds"])) for c in candidates):
        if start>cursor and start-cursor>=minimum:
            gaps.append((cursor,start))
        cursor=max(cursor,end)
    if duration-cursor>=minimum:
        gaps.append((cursor,duration))
    return gaps


def _gap_candidate(hits, visual_metrics, audio_metrics, duration, stats, interval):
    first=hits[0]["timestamp_seconds"]
    last=hits[-1]["timestamp_seconds"]
    start=max(0,first-2);end=min(duration,last+2)
    points=[]
    # Use the actual measurements, never invent audiovisual evidence.
    for idx in range(max(0,int(start/interval)),min(len(visual_metrics),int(end/interval)+1)):
        v=visual_metrics[idx]
        if not start<=v["timestamp_seconds"]<=end: continue
        a=audio_metrics[idx] if idx<len(audio_metrics) else None
        jump=v["changed_pixel_ratio"]>=.65 or v["luma_delta"]>=.11
        elevated=bool(a and a["rms_db"]>-56 and a["above_global_db"]>=6)
        flags={"center_active":v["center_action_score"]>=stats["center_action_threshold"],
               "visual_active":v["visual_score"]>=stats["visual_threshold"],
               "hud_kf_spike":False,"hud_eb_spike":False,
               "audio_elevated":elevated,"audio_spike":elevated,
               "scene_or_ui_jump":jump and not elevated}
        points.append({"timestamp":v["timestamp_seconds"],"visual":v,"audio":a,"flags":flags})
    if not points:
        return None
    result=_classify_and_score_group(points,bool(audio_metrics),hits)
    result.update(start_seconds=round(start,2),end_seconds=round(end,2),
                  investigated_start_seconds=round(max(0,first-3),2),
                  investigated_end_seconds=round(min(duration,last+3),2),
                  discovery_source="gap_ocr")
    return result


def _scan_uncovered(video, ranges, tesseract_cmd, language, visual_metrics, audio_metrics, duration, stats, interval):
    """Search the previously unscanned XP area at 1 FPS, in bounded OCR batches.
    Retain only exact HUD notifications. This expands coverage, not a guarantee
    of finding every short-lived notification.
    """
    discovered=[]
    total=sum(end-start for start,end in ranges)
    scanned=0.0
    for index,(start,end) in enumerate(ranges,1):
        print(f"OCR complementar {index}/{len(ranges)}: {start:.1f}s..{end:.1f}s | {scanned:.0f}/{total:.0f}s de lacunas",flush=True)
        # Bound temporary files and align samples; one seek per batch, not per frame.
        hits=_run_ocr_on_candidate(video,{"investigated_start_seconds":start,"investigated_end_seconds":end},
                                  tesseract_cmd,language,sample_interval=1.0)
        groups=[]
        for hit in sorted(hits,key=lambda e:e["timestamp_seconds"]):
            if hit["timestamp_seconds"]>=end or hit.get("confidence",0)<.40 or not types_from_text(hit.get("text","")):continue
            if groups and hit["timestamp_seconds"]-groups[-1][-1]["timestamp_seconds"]<=5 and hit["timestamp_seconds"]-groups[-1][0]["timestamp_seconds"]<=30:
                groups[-1].append(hit)
            else:groups.append([hit])
        for group in groups:
            candidate=_gap_candidate(group,visual_metrics,audio_metrics,duration,stats,interval)
            if candidate:discovered.append(candidate)
        scanned+=end-start
    return discovered


def analyze_gameplay(
    video,
    pass1_interval=0.5,
    detail_interval=0.25,
    low_detail_interval=1.0,
    pad_before=3.0,
    pad_after=3.0,
    max_candidates=12,
    enable_ocr=True,
    scan_gaps=True,
):
    """Executa análise v2 em duas passagens (~2 FPS na Passagem 1; investigação adaptativa na Passagem 2)."""
    if not command_exists("ffmpeg") or not command_exists("ffprobe"):
        raise RuntimeError("FFmpeg e ffprobe precisam estar instalados e no PATH.")
    if pass1_interval <= 0 or detail_interval <= 0 or low_detail_interval <= 0:
        raise ValueError("Os intervalos de amostragem precisam ser maiores que zero.")
    if pad_before < 0 or pad_after < 0:
        raise ValueError("As margens antes/depois não podem ser negativas.")

    video = Path(video).resolve()
    meta = probe(video)
    streams = meta.get("streams", [])
    has_video = any(s.get("codec_type") == "video" for s in streams)
    if not has_video:
        raise ValueError(f"O arquivo '{video.name}' não possui fluxo de vídeo legível.")
    duration = _extract_duration(meta)
    if duration <= 0:
        raise ValueError(f"Duração inválida ou não legível em '{video.name}'.")

    has_audio_stream = any(s.get("codec_type") == "audio" for s in streams)
    print("Passagem 1: analisando vídeo e áudio...", flush=True)
    visual_metrics = _extract_visual_pass1_metrics(video, sample_interval=pass1_interval)

    audio_metrics = []
    audio_analyzed = False
    if not has_audio_stream:
        audio_status = "Vídeo sem faixa de áudio; análise realizada apenas com indicadores visuais."
    else:
        try:
            audio_metrics = _extract_audio_pass1_metrics(video, sample_interval=pass1_interval)
            if audio_metrics:
                audio_analyzed = True
                audio_status = "Faixa de áudio analisada por janelas de volume (RMS/pico em dBFS)."
            else:
                audio_status = "Faixa de áudio presente, porém sem amostras legíveis; análise seguiu apenas com vídeo."
        except Exception as exc:
            audio_status = f"Erro ao ler faixa de áudio ({exc}); análise seguiu apenas com indicadores visuais."

    raw_candidates, pass1_stats = _detect_candidates_v2(
        visual_metrics,
        audio_metrics,
        duration=duration,
        sample_interval=pass1_interval,
        pad_before=pad_before,
        pad_after=pad_after,
        max_candidates=0 if enable_ocr else max_candidates,
    )

    out_dir = create_analysis_run_dir(video)
    print(f"Passagem 1 concluída: {len(visual_metrics)} quadros; {len(raw_candidates)} candidatos.\nSaída: {out_dir}", flush=True)
    tesseract_cmd = find_tesseract() if enable_ocr else None
    gap_stats={"enabled":bool(tesseract_cmd and scan_gaps),"sample_interval_seconds":1.0,"ranges":0,"duration_seconds":0,"new_candidates":0}
    if tesseract_cmd:
        tesseract_lang = _get_tesseract_lang(tesseract_cmd)
        ocr_status = f"Tesseract disponível ({tesseract_lang}); aplicado na região de experiência em lotes."
        for idx, cand in enumerate(raw_candidates, 1):
            print(f"Candidato {idx}/{len(raw_candidates)}: {cand['investigated_start_seconds']:.1f}s a {cand['investigated_end_seconds']:.1f}s", flush=True)
            ocr_hits = _run_ocr_on_candidate(video, cand, tesseract_cmd, tesseract_lang)
            if ocr_hits:
                updated = _classify_and_score_group(
                    cand["_points"],
                    has_audio_bins=bool(audio_metrics),
                    ocr_results=ocr_hits,
                )
                updated.update({
                    "start_seconds": cand["start_seconds"],
                    "end_seconds": cand["end_seconds"],
                    "investigated_start_seconds": cand["investigated_start_seconds"],
                    "investigated_end_seconds": cand["investigated_end_seconds"],
                    "_points": cand["_points"],
                })
                cand.clear()
                cand.update(updated)
            checkpoint = out_dir / "ocr_partial.json"
            temp = checkpoint.with_suffix(".tmp")
            temp.write_text(json.dumps({"completed": idx, "total": len(raw_candidates), "candidates": [{k:v for k,v in c.items() if k != "_points"} for c in raw_candidates[:idx]]}, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(checkpoint)
    elif enable_ocr:
        ocr_status = "Tesseract não encontrado; análise continuou normalmente sem OCR."
    else:
        ocr_status = "OCR desativado por configuração; análise continuou sem OCR."

    if tesseract_cmd and scan_gaps:
        ranges=uncovered_ranges(raw_candidates,duration)
        gap_stats.update(ranges=len(ranges),duration_seconds=round(sum(b-a for a,b in ranges),3))
        print(f"OCR complementar em {len(ranges)} lacunas ({gap_stats['duration_seconds']:.1f}s de vídeo a 1 FPS)...",flush=True)
        extras=_scan_uncovered(video,ranges,tesseract_cmd,tesseract_lang,visual_metrics,audio_metrics,duration,pass1_stats,pass1_interval)
        gap_stats["new_candidates"]=len(extras)
        raw_candidates.extend(extras)
        raw_candidates.sort(key=lambda c:c["start_seconds"])
        print(f"OCR complementar: {len(extras)} janelas adicionais.",flush=True)
    candidates_before_limit = len(raw_candidates)
    if tesseract_cmd:
        # Replace checkpoint only after all scans complete; selection can read the full
        # timeline even when the pass2 review sheets are limited.
        checkpoint=out_dir/"ocr_partial.json"
        temp=checkpoint.with_suffix(".tmp")
        temp.write_text(json.dumps({"completed":candidates_before_limit,"total":candidates_before_limit,
                                    "candidates":[{k:v for k,v in c.items() if k!="_points"} for c in raw_candidates]},
                                   ensure_ascii=False,indent=2),encoding="utf-8")
        temp.replace(checkpoint)
    if max_candidates and len(raw_candidates) > max_candidates:
        raw_candidates = sorted(raw_candidates, key=lambda c: (CATEGORY_PRIORITY[c["provisional_category"]], c["confidence"]), reverse=True)[:max_candidates]
        raw_candidates.sort(key=lambda c: c["investigated_start_seconds"])
    for cand in raw_candidates:
        cand.pop("_points", None)

    print("Passagem 2: extraindo quadros de revisão...", flush=True)
    candidates, all_frames = _investigate_candidates_pass2(
        video,
        out_dir,
        raw_candidates,
        high_detail_interval=detail_interval,
        low_detail_interval=low_detail_interval,
    )

    category_counts = {cat: 0 for cat in PROVISIONAL_CATEGORIES}
    for c in candidates:
        category_counts[c["provisional_category"]] = category_counts.get(c["provisional_category"], 0) + 1

    report = {
        "detector_version": "2.4",
        "video": str(video),
        "duration_seconds": round(duration, 3),
        "analysis_mode": "two_pass_v2_4",
        "interval_seconds": detail_interval,
        "confirmation_status": "unconfirmed_candidates",
        "confirmed": False,
        "requires_human_review": True,
        "pass1": {
            "sample_interval_seconds": pass1_interval,
            "approx_fps": round(1.0 / pass1_interval, 3),
            "reduced_resolution": "160x90",
            "frames_analyzed": len(visual_metrics),
            "has_audio_stream": has_audio_stream,
            "audio_analyzed": audio_analyzed,
            "audio_status": audio_status,
            "hud_regions_normalized": HUD_REGIONS,
            "baselines": pass1_stats,
        },
        "ocr": {
            "engine": "tesseract" if tesseract_cmd else None,
            "available": bool(tesseract_cmd),
            "status": ocr_status,
            "regions_monitored": ["experience_notification"],
            "event_correlation_window_seconds": 12.0,
            "gap_scan": gap_stats,
        },
        "pass2": {
            "adaptive": True,
            "high_detail_interval_seconds": detail_interval,
            "low_detail_interval_seconds": low_detail_interval,
            "pad_before_seconds": pad_before,
            "pad_after_seconds": pad_after,
            "candidates_found": len(candidates),
            "candidates_before_limit": candidates_before_limit,
            "frames_extracted": len(all_frames),
        },
        "category_counts": category_counts,
        "candidates": candidates,
        "frames": all_frames,
        "note": (
            "Análise v2 em duas passagens concluída. As categorias registradas "
            "(possible_elimination, possible_knock, possible_combat, possible_failed_engagement, movement_or_scene_change, unknown) "
            "são hipóteses provisórias baseadas em sinais locais e NÃO confirmações de eventos. "
            "Confira os quadros, contact sheets e evidências antes de aprovar qualquer corte."
        ),
    }
    manifest_path = out_dir / "analysis_manifest.json"
    manifest_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_dir, manifest_path, report

