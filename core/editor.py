"""Timeline editor engine: probe, upload, styled captions (ASS), filters, export.

Rendering is ffmpeg-native (no MoviePy dependency) so it is fast and robust:
  1. normalize each clip to a common WxH/fps/SAR + audio (trim, scale, pad, filter)
  2. concat the normalized clips (concat demuxer)
  3. burn styled ASS captions + optional watermark, mix optional music
  4. write a publish-ready MP4 (H.264 / AAC)

Caption presets are modeled on capish.in: heavy condensed all-caps type,
word-level karaoke highlight, outline + shadow, pop/bounce animation.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from .config import ROOT, output_dir

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"
FONT_DIR = ROOT / "assets" / "fonts" / "captions"


# --------------------------------------------------------------------------
# Probing + uploads
# --------------------------------------------------------------------------

def probe(path):
    """Return duration/width/height/has_audio for a media file."""
    try:
        out = subprocess.run(
            [FFPROBE, "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=30,
        ).stdout
        data = json.loads(out or "{}")
    except Exception:  # noqa: BLE001
        return {"duration": 0.0, "width": 0, "height": 0, "has_audio": False}
    duration = float(data.get("format", {}).get("duration", 0) or 0)
    width = height = 0
    has_audio = False
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and not width:
            width = int(s.get("width", 0) or 0)
            height = int(s.get("height", 0) or 0)
        if s.get("codec_type") == "audio":
            has_audio = True
    return {"duration": round(duration, 3), "width": width,
            "height": height, "has_audio": has_audio}


def save_upload(stream, filename):
    """Persist an uploaded file under output/uploads and probe it."""
    up = output_dir({}, "uploads")
    ext = Path(filename or "clip.mp4").suffix.lower() or ".mp4"
    if ext not in (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v",
                   ".jpg", ".jpeg", ".png", ".webp", ".mp3", ".wav", ".m4a", ".ogg"):
        raise ValueError(f"Unsupported file type: {ext}")
    dest = up / f"{uuid.uuid4().hex[:12]}{ext}"
    stream.save(str(dest))
    info = probe(dest)
    kind = ("image" if ext in (".jpg", ".jpeg", ".png", ".webp")
            else "audio" if ext in (".mp3", ".wav", ".m4a", ".ogg")
            else "video")
    return {"path": str(dest), "type": kind, **info}


# --------------------------------------------------------------------------
# Presets (shared with the frontend via /api/editor/presets)
# --------------------------------------------------------------------------

# Caption presets: capish-style. Colors are #RRGGBB; converted to ASS BGR.
CAPTION_PRESETS = {
    "hormozi": {
        "label": "Hormozi", "font": "Montserrat ExtraBold", "caps": True,
        "primary": "#FFE500", "secondary": "#FFFFFF", "outline": "#000000",
        "outline_w": 4, "shadow": 2, "spacing": 0, "scale": 100,
        "animation": "pop", "highlight": "karaoke", "bold": True,
        "desc": "Bold white words, active word snaps yellow. The classic.",
    },
    "karaoke": {
        "label": "Karaoke", "font": "Anton", "caps": True,
        "primary": "#FF3B6B", "secondary": "#FFFFFF", "outline": "#0A0A0A",
        "outline_w": 3, "shadow": 1, "spacing": 1, "scale": 100,
        "animation": "pop", "highlight": "karaoke", "bold": False,
        "desc": "Condensed caps with a sweeping word highlight.",
    },
    "neon": {
        "label": "Neon", "font": "Bebas Neue", "caps": True,
        "primary": "#22E6FF", "secondary": "#22E6FF", "outline": "#FF2BD6",
        "outline_w": 2, "shadow": 0, "spacing": 2, "scale": 100,
        "animation": "fade", "highlight": "none", "bold": False,
        "desc": "Cyan glow with a magenta edge.",
    },
    "gradient": {
        "label": "Gradient Pop", "font": "Montserrat ExtraBold", "caps": True,
        "primary": "#FF4FD8", "secondary": "#FFFFFF", "outline": "#22E6FF",
        "outline_w": 3, "shadow": 4, "spacing": 0, "scale": 100,
        "animation": "pop", "highlight": "karaoke", "bold": True,
        "desc": "Magenta fill, cyan stroke, hard 3D shadow.",
    },
    "bounce": {
        "label": "Bounce", "font": "Anton", "caps": True,
        "primary": "#FFFFFF", "secondary": "#FFB020", "outline": "#000000",
        "outline_w": 4, "shadow": 2, "spacing": 0, "scale": 100,
        "animation": "bounce", "highlight": "karaoke", "bold": False,
        "desc": "Words bounce in and scale up as they're spoken.",
    },
    "minimal": {
        "label": "Minimal", "font": "Montserrat ExtraBold", "caps": False,
        "primary": "#FFFFFF", "secondary": "#FFFFFF", "outline": "#000000",
        "outline_w": 1, "shadow": 1, "spacing": 0, "scale": 100,
        "animation": "fade", "highlight": "none", "bold": True,
        "desc": "Clean white type, thin outline, gentle fade.",
    },
    "classic": {
        "label": "Classic", "font": "DejaVu Sans", "caps": False,
        "primary": "#FFFFFF", "secondary": "#FFFFFF", "outline": "#000000",
        "outline_w": 2, "shadow": 1, "spacing": 0, "scale": 100,
        "animation": "none", "highlight": "none", "bold": True,
        "desc": "Simple white captions with a black outline.",
    },
}

FILTER_PRESETS = {
    "none": {"label": "Original", "eq": {}, "colorbalance": {}},
    "warm": {"label": "Warm", "eq": {"saturation": 1.15},
             "colorbalance": {"rm": 0.08, "gm": 0.02, "bm": -0.08}},
    "cool": {"label": "Cool", "eq": {"saturation": 1.05},
             "colorbalance": {"rm": -0.08, "gm": 0.0, "bm": 0.1}},
    "bw": {"label": "B&W", "eq": {"saturation": 0.0, "contrast": 1.1},
           "colorbalance": {}},
    "vivid": {"label": "Vivid", "eq": {"saturation": 1.5, "contrast": 1.12},
              "colorbalance": {}},
    "cinematic": {"label": "Cinematic", "eq": {"saturation": 0.9, "contrast": 1.15},
                  "colorbalance": {"rm": 0.05, "bm": 0.06, "bs": 0.04}},
    "vintage": {"label": "Vintage", "eq": {"saturation": 0.75, "contrast": 0.95,
                                           "brightness": 0.03},
                "colorbalance": {"rm": 0.1, "gm": 0.05, "bm": -0.05}},
}

ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080),
           "4:5": (1080, 1350)}


def _ass_color(hex_rgb, alpha=0):
    h = hex_rgb.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def _ass_time(t):
    t = max(0.0, float(t))
    h = int(t // 3600); m = int((t % 3600) // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc_ass(text):
    return (text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
            .replace("\n", "\\N"))


def build_ass(captions, preset_key, width, height, position="bottom",
              size_pct=1.0):
    """Build an ASS subtitle string.

    captions: list of {start, end, text} segments OR {start, end, words:[{w,start,end}]}.
    Word-level timing enables karaoke highlight + per-word pop animation.
    """
    p = CAPTION_PRESETS.get(preset_key, CAPTION_PRESETS["hormozi"])
    font = p["font"]
    base_size = int(height * 0.052 * size_pct)
    primary = _ass_color(p["primary"])
    secondary = _ass_color(p["secondary"])
    outline = _ass_color(p["outline"])
    back = _ass_color("#000000", alpha=120)
    align = {"bottom": 2, "middle": 5, "top": 8}.get(position, 2)
    margin_v = int(height * (0.10 if position == "bottom" else 0.05))
    bold = -1 if p.get("bold") else 0
    style = (
        f"Style: Cap,{font},{base_size},{primary},{secondary},{outline},{back},"
        f"{bold},0,0,0,{p['scale']},{p['scale']},{p['spacing']},0,1,"
        f"{p['outline_w']},{p['shadow']},{align},60,60,{margin_v},1"
    )
    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: " + str(width) +
        "\nPlayResY: " + str(height) + "\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding\n" + style + "\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    anim = p.get("animation", "none")
    highlight = p.get("highlight", "none")
    lines = []
    for seg in captions:
        start = float(seg.get("start", 0)); end = float(seg.get("end", start + 1))
        if end <= start:
            continue
        words = seg.get("words")
        if words:
            text = _build_word_line(words, p, anim, highlight, primary, secondary)
        else:
            txt = seg.get("text", "")
            if p.get("caps"):
                txt = txt.upper()
            txt = _esc_ass(txt)
            if anim == "pop":
                txt = "{\\fscx70\\fscy70\\t(0,120,\\fscx100\\fscy100)}" + txt
            elif anim == "bounce":
                txt = "{\\fscx60\\fscy60\\t(0,160,\\fscx112\\fscy112)\\t(160,260,\\fscx100\\fscy100)}" + txt
            elif anim == "fade":
                txt = "{\\fad(120,120)}" + txt
            text = txt
        lines.append(
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Cap,,0,0,0,,{text}"
        )
    return header + "\n".join(lines) + "\n"


def _build_word_line(words, p, anim, highlight, primary, secondary):
    """Compose a caption line with per-word karaoke + pop/bounce."""
    parts = []
    for i, w in enumerate(words):
        txt = w.get("w") or w.get("text") or ""
        if p.get("caps"):
            txt = txt.upper()
        txt = _esc_ass(txt)
        ws = float(w.get("start", 0)); we = float(w.get("end", ws + 0.3))
        dur_cs = max(1, int(round((we - ws) * 100)))
        prefix = ""
        if anim == "pop":
            prefix = "{\\fscx72\\fscy72\\t(0,110,\\fscx100\\fscy100)}"
        elif anim == "bounce":
            prefix = "{\\fscx60\\fscy60\\t(0,150,\\fscx115\\fscy115)\\t(150,250,\\fscx100\\fscy100)}"
        if highlight == "karaoke":
            # \kf sweeps SecondaryColour -> PrimaryColour over the word duration
            parts.append(f"{prefix}{{\\kf{dur_cs}}}{txt}")
        else:
            parts.append(prefix + txt)
        if i < len(words) - 1:
            parts.append(" ")
    return "".join(parts)


# --------------------------------------------------------------------------
# Filters
# --------------------------------------------------------------------------

def _filter_chain(filt):
    preset = FILTER_PRESETS.get((filt or {}).get("preset", "none"),
                                FILTER_PRESETS["none"])
    eq = dict(preset.get("eq", {}))
    # user overrides
    for k in ("brightness", "contrast", "saturation"):
        if filt and k in filt and filt[k] is not None:
            v = float(filt[k])
            eq[k] = v if k != "brightness" else v  # brightness -1..1
    chain = []
    if eq:
        parts = []
        if "contrast" in eq: parts.append(f"contrast={eq['contrast']}")
        if "brightness" in eq: parts.append(f"brightness={eq['brightness']}")
        if "saturation" in eq: parts.append(f"saturation={eq['saturation']}")
        if parts:
            chain.append("eq=" + ":".join(parts))
    cb = preset.get("colorbalance", {})
    if cb:
        chain.append("colorbalance=" + ":".join(f"{k}={v}" for k, v in cb.items()))
    return ",".join(chain)


def _target_size(aspect, resolution):
    w, h = ASPECTS.get(aspect, ASPECTS["9:16"])
    base = int(resolution or 1080)
    scale = base / 1080.0
    W = int(round(w * scale / 2) * 2); H = int(round(h * scale / 2) * 2)
    return W, H


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------

def _run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "ffmpeg failed")[-1500:])
    return proc


def _run_with_progress(cmd, total, on_progress):
    """Run ffmpeg with -progress pipe:1 and stream percent back.

    total: expected output duration in seconds (0/None -> indeterminate).
    on_progress(pct) is called at most ~10x/second.
    """
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, errors="replace", bufsize=1)
    last = -5
    try:
        stream = proc.stdout
        if stream is None:
            raise RuntimeError("ffmpeg produced no progress stream")
        for line in stream:
            if not line.startswith(("out_time_us=", "out_time_ms=")):
                continue
            try:
                us = int(line.split("=", 1)[1].strip() or 0)
            except ValueError:
                continue
            if us <= 0 or not total:
                continue
            pct = min(99, int(100.0 * (us / 1_000_000.0) / max(0.1, total)))
            if pct >= last + 2:
                last = pct
                try:
                    on_progress(pct)
                except Exception:  # noqa: BLE001 - never let a callback kill a render
                    pass
    finally:
        proc.wait()
    if proc.returncode != 0:
        err = (proc.stderr.read() if proc.stderr else "") or "ffmpeg failed"
        raise RuntimeError(err[-1500:])


def _resolve_src(src):
    """Accept a /media/ URL or an absolute path under ROOT."""
    if not src:
        raise ValueError("clip src is required")
    if src.startswith("/media/"):
        rel = src[len("/media/"):]
        path = (ROOT / rel).resolve()
    else:
        path = Path(src).resolve()
    base = ROOT.resolve()
    if not str(path).startswith(str(base) + os.sep) or not path.is_file():
        raise ValueError(f"Source not found: {src}")
    return str(path)


def _normalize_clip(clip, W, H, fps, filt, tmpdir, idx):
    src = _resolve_src(clip["src"])
    info = probe(src)
    cin = float(clip.get("in", 0) or 0)
    cout = float(clip.get("out", info["duration"] or 0) or 0)
    if cout <= cin:
        cout = cin + float(clip.get("duration", 3) or 3)
    dur = cout - cin
    is_image = info["width"] and info["duration"] == 0 or src.lower().endswith(
        (".jpg", ".jpeg", ".png", ".webp"))
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
          f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={fps}")
    fc = _filter_chain(filt)
    if fc:
        vf += "," + fc
    out = str(Path(tmpdir) / f"clip_{idx:03d}.mp4")
    if is_image:
        cmd = [FFMPEG, "-y", "-loop", "1", "-t", f"{dur}", "-i", src,
               "-f", "lavfi", "-t", f"{dur}", "-i", "anullsrc=r=44100:cl=stereo",
               "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2",
               "-shortest", out]
    else:
        has_audio = info["has_audio"]
        cmd = [FFMPEG, "-y", "-ss", f"{cin}", "-to", f"{cout}", "-i", src]
        if not has_audio:
            cmd += ["-f", "lavfi", "-t", f"{dur}", "-i", "anullsrc=r=44100:cl=stereo"]
        cmd += ["-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2"]
        if not has_audio:
            cmd += ["-map", "0:v:0", "-map", "1:a:0", "-shortest"]
        cmd += [out]
    _run(cmd)
    return out, dur


def render(job, cfg=None, progress=None):
    """Render a timeline export job to an MP4. Returns {path, duration,...}.

    progress(phase, pct) - optional, pct is 0..100 over the whole job.
    """
    cfg = cfg or {}

    def report(phase, pct):
        if progress:
            try:
                progress(phase, max(0, min(100, int(pct))))
            except Exception:  # noqa: BLE001
                pass

    clips = job.get("clips") or []
    if not clips:
        raise ValueError("Add at least one clip to the timeline.")
    aspect = job.get("aspect", "9:16")
    W, H = _target_size(aspect, job.get("resolution", 1080))
    fps = int(job.get("fps", 30))
    filt = job.get("filter") or {}
    cap = job.get("captions") or {}
    tmpdir = tempfile.mkdtemp(prefix="cas_export_")
    try:
        norm, durs = [], []
        n = max(1, len(clips))
        report("normalising clips", 2)
        for i, clip in enumerate(clips):
            path, dur = _normalize_clip(clip, W, H, fps, filt, tmpdir, i)
            norm.append(path)
            durs.append(max(0.1, dur))
            report("normalising clips", 2 + 53 * (i + 1) / n)
        total = max(0.1, sum(durs))
        # concat
        listfile = Path(tmpdir) / "concat.txt"
        listfile.write_text("".join(f"file '{p}'\n" for p in norm))
        concat = str(Path(tmpdir) / "concat.mp4")
        report("joining clips", 57)
        _run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(listfile),
              "-c", "copy", concat])
        # final pass: captions + watermark + music
        vf_parts = []
        if cap.get("enabled") and cap.get("segments"):
            ass = build_ass(cap["segments"], cap.get("preset", "hormozi"),
                            W, H, cap.get("position", "bottom"),
                            float(cap.get("size", 1.0)))
            ass_path = Path(tmpdir) / "caps.ass"
            ass_path.write_text(ass, encoding="utf-8")
            fontdir = str(FONT_DIR).replace("\\", "/").replace(":", "\\:")
            ass_arg = str(ass_path).replace("\\", "/").replace(":", "\\:")
            vf_parts.append(f"ass='{ass_arg}':fontsdir='{fontdir}'")
        wm = job.get("watermark")
        if wm:
            safe = re.sub(r"[^@\w\s.\-]", "", str(wm))[:40]
            vf_parts.append(
                f"drawtext=text='{safe}':fontcolor=white@0.5:fontsize={int(H*0.022)}:"
                f"x=(w-text_w)/2:y=h-th-{int(H*0.04)}:font=DejaVu Sans")
        out = output_dir(cfg, "exports") / f"export_{uuid.uuid4().hex[:10]}.mp4"
        music = job.get("music") or {}
        cmd = [FFMPEG, "-y", "-i", concat]
        music_src = None
        if music.get("src"):
            try:
                music_src = _resolve_src(music["src"])
            except ValueError:
                music_src = None
        if music_src:
            cmd += ["-i", music_src]
        if vf_parts:
            cmd += ["-vf", ",".join(vf_parts)]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                "-pix_fmt", "yuv420p"]
        if music_src:
            vol = float(music.get("volume", 0.3))
            cmd += ["-filter_complex",
                    f"[1:a]volume={vol}[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0[a]",
                    "-map", "0:v:0", "-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
        else:
            cmd += ["-c:a", "aac", "-b:a", "192k"]
        cmd += ["-progress", "pipe:1", "-nostats",
                "-movflags", "+faststart", str(out)]
        report("encoding", 62)
        if progress:
            _run_with_progress(cmd, total, lambda pct: report("encoding", 62 + 0.37 * pct))
        else:
            _run(cmd)
        info = probe(out)
        report("done", 100)
        return {"path": str(out), "duration": info["duration"],
                "width": W, "height": H}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# --------------------------------------------------------------------------
# Transcription (optional; needs faster-whisper). Manual captions always work.
# --------------------------------------------------------------------------

def transcribe(src, model="small.en"):
    """Return word-level captions via the handbook faster-whisper tool.

    Best-effort: if the tool/venv is unavailable, raises a friendly error so
    the UI can fall back to manual caption entry.
    """
    path = _resolve_src(src)
    tool = Path("/root/handbook/bin/transcribe.py")
    py = None
    for cand in (
        "/root/.hermes/installs/8a4017c4cabfe15f/environments/46a78cb9bed549f78a7fc27502f13a6d/venv/bin/python",
        shutil.which("python3"),
    ):
        if cand and Path(cand).exists():
            chk = subprocess.run([cand, "-c", "import faster_whisper"],
                                 capture_output=True)
            if chk.returncode == 0:
                py = cand
                break
    if not tool.exists() or not py:
        raise EnvironmentError(
            "Auto-transcription needs Whisper (`pip install -r requirements.txt`), "
            "or type your captions manually in the Captions panel.")
    srt = Path(path).with_suffix(".srt")
    srt.unlink(missing_ok=True)          # never read a stale transcript
    proc = subprocess.run([py, str(tool), path, model],
                          capture_output=True, text=True, timeout=600)
    if not srt.exists():
        raise RuntimeError((proc.stderr or "transcription failed")[-800:])
    segments = _parse_srt(srt)
    if not segments:
        raise RuntimeError("No speech detected in this clip.")
    return {"segments": segments, "srt": str(srt)}


def _parse_srt(srt_path):
    text = Path(srt_path).read_text(encoding="utf-8")
    blocks = re.split(r"\n\s*\n", text.strip())
    segs = []
    for b in blocks:
        lines = [l for l in b.splitlines() if l.strip()]
        if len(lines) < 2:
            continue
        m = re.search(r"(\d+:\d+:\d+[,.]\d+)\s*-->\s*(\d+:\d+:\d+[,.]\d+)", b)
        if not m:
            continue
        def sec(ts):
            ts = ts.replace(",", ".")
            h, mm, ss = ts.split(":")
            return int(h) * 3600 + int(mm) * 60 + float(ss)
        content = " ".join(lines[2:]) if lines[0].strip().isdigit() else " ".join(lines[1:])
        segs.append({"start": round(sec(m.group(1)), 3),
                     "end": round(sec(m.group(2)), 3), "text": content.strip()})
    return segs


# --------------------------------------------------------------------------
# Projects (timeline state persistence)
# --------------------------------------------------------------------------

SAFE_NAME = re.compile(r"[^A-Za-z0-9 _\-]")


def _project_dir(cfg=None):
    d = output_dir(cfg or {}, "projects")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _project_path(name, cfg=None):
    clean = SAFE_NAME.sub("", str(name or "")).strip().replace(" ", "-")
    if not clean:
        raise ValueError("Project name is required (letters, digits, -_).")
    return _project_dir(cfg) / (clean[:64] + ".json")


def save_project(name, state, cfg=None):
    if not isinstance(state, dict) or not state.get("clips"):
        raise ValueError("Refusing to save an empty timeline.")
    path = _project_path(name, cfg)
    payload = {"name": name, "saved_at": int(time.time()), "state": state}
    path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    return {"name": name, "path": str(path), "saved_at": payload["saved_at"]}


def list_projects(cfg=None):
    out = []
    for p in sorted(_project_dir(cfg).glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - skip corrupt files
            continue
        state = data.get("state") or {}
        out.append({
            "name": data.get("name") or p.stem,
            "saved_at": data.get("saved_at", 0),
            "clips": len(state.get("clips") or []),
        })
    out.sort(key=lambda x: -x["saved_at"])
    return out


def load_project(name, cfg=None):
    path = _project_path(name, cfg)
    if not path.is_file():
        raise ValueError(f"No project named '{name}'.")
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"name": data.get("name") or name, "saved_at": data.get("saved_at", 0),
            "state": data.get("state") or {}}
