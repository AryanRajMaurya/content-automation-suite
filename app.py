"""Content Automation Suite - Flask backend.

Exposes the content pipelines as JSON endpoints:
    GET  /api/health      - liveness, integration status, ffmpeg availability
    GET  /api/topics      - configured topic quick-picks
    POST /api/reel        - beat-synced reel (MoviePy + Librosa + edge-tts)
    POST /api/image-post  - AI image (HF FLUX/SD) or quote-card static post
    POST /api/video       - text-to-video with Pexels footage + whisper captions
    POST /api/hashtags    - hashtag generation for a topic/content
    GET  /media/<path>    - serve generated output (preview / download)

Run:  python app.py   (serves the control panel at http://127.0.0.1:5000)
"""
import os
import shutil
import subprocess
import threading
import time
import traceback
import uuid
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

from core import editor, generators, images, instagram, video
from core.config import ROOT, load_config, output_dir

# Load .env if present (never required; real env vars take precedence).
try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

CFG = load_config()

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024  # 512 MB (video uploads)
app.config["JSON_SORT_KEYS"] = False


def _ffmpeg_version():
    """Return ffmpeg version string, or None if not installed."""
    exe = shutil.which("ffmpeg")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "-version"], capture_output=True, text=True, timeout=10
        ).stdout
        return out.splitlines()[0] if out else "present"
    except Exception:  # noqa: BLE001
        return "present"


def _media_url(path):
    """Map an absolute output path to a servable /media/ URL (or None)."""
    if not path:
        return None
    try:
        rel = Path(path).resolve().relative_to(ROOT.resolve())
    except ValueError:
        return None
    return "/media/" + rel.as_posix()


def _result_media(result):
    """Attach preview URLs to a pipeline result dict (path or list of paths)."""
    out = dict(result)
    p = out.get("path")
    if isinstance(p, list):
        out["media_urls"] = [_media_url(x) for x in p]
        out["media_url"] = out["media_urls"][0] if out["media_urls"] else None
    else:
        out["media_url"] = _media_url(p)
    return out


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/media/<path:rel>")
def media(rel):
    """Serve a generated file from under ROOT, guarding against traversal."""
    base = ROOT.resolve()
    target = (base / rel).resolve()
    if not str(target).startswith(str(base) + os.sep) or not target.is_file():
        abort(404)
    return send_from_directory(base, rel)


@app.get("/api/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "app": "content-automation-suite",
            "ffmpeg": _ffmpeg_version(),
            "output_dir": str(output_dir(CFG)),
            "configured": {
                "openai": bool(os.getenv("OPENAI_API_KEY")),
                "huggingface": bool(os.getenv("HF_TOKEN")),
                "pexels": bool(os.getenv("PEXELS_API_KEY")),
                "instagram": bool(
                    os.getenv("INSTAGRAM_USERNAME") and os.getenv("INSTAGRAM_PASSWORD")
                ),
            },
        }
    )


@app.get("/api/topics")
def topics():
    return jsonify({"ok": True, "topics": CFG.get("topics", [])})


def _payload():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object.")
    return data


def _topic(data):
    topic = (data.get("topic") or "").strip()
    if not topic:
        raise ValueError("'topic' is required.")
    if len(topic) > 300:
        raise ValueError("'topic' is too long (max 300 chars).")
    return topic


def _maybe_publish(data, cfg, media_path, caption, kind):
    """Publish to Instagram when the request asks for it."""
    if not data.get("publish"):
        return None
    return instagram.post_media(cfg, media_path, caption, kind=kind)


@app.post("/api/reel")
def api_reel():
    """Body: {topic, text?, music_path?, image_paths?, publish?}."""
    try:
        data = _payload()
        topic = _topic(data)
        result = video.build_reel(
            topic,
            CFG,
            text=data.get("text"),
            music_path=data.get("music_path"),
            image_paths=data.get("image_paths"),
        )
        published = None
        if data.get("publish"):
            caption = instagram.build_caption(topic, result["script"], CFG)
            published = _maybe_publish(data, CFG, result["path"], caption, "reel")
        return jsonify({"ok": True, **_result_media(result), "published": published})
    except Exception as exc:  # noqa: BLE001 - surface errors as JSON
        traceback.print_exc()
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/image-post")
def api_image_post():
    """Body: {topic, prompt?, text?, mode?: 'ai'|'quote', count?, publish?}."""
    try:
        data = _payload()
        topic = _topic(data)
        mode = data.get("mode", "ai")
        if mode not in ("ai", "quote"):
            raise ValueError("mode must be 'ai' or 'quote'.")
        text = data.get("text") or generators.generate_script(topic, CFG)
        if mode == "ai":
            prompt = data.get("prompt") or (
                f"Cinematic, high-detail vertical artwork evoking '{topic}', "
                "dramatic lighting, no text."
            )
            count = max(1, min(int(data.get("count", 1)), 8))
            paths = images.generate_ai_images(prompt, CFG, count=count)
            media_path = paths[0] if len(paths) == 1 else paths
            kind = "photo" if len(paths) == 1 else "album"
        else:
            media_path = images.make_image_post(text, CFG)
            kind = "photo"
        published = None
        if data.get("publish"):
            caption = instagram.build_caption(topic, text, CFG)
            published = _maybe_publish(data, CFG, media_path, caption, kind)
        result = {"mode": mode, "path": media_path, "text": text}
        return jsonify({"ok": True, **_result_media(result), "published": published})
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/video")
def api_video():
    """Body: {topic, script?, publish?} - text-to-video with stock footage."""
    try:
        data = _payload()
        topic = _topic(data)
        result = video.build_text_to_video(topic, CFG, script=data.get("script"))
        published = None
        if data.get("publish"):
            caption = instagram.build_caption(topic, result["script"], CFG)
            published = _maybe_publish(data, CFG, result["path"], caption, "reel")
        return jsonify({"ok": True, **_result_media(result), "published": published})
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/hashtags")
def api_hashtags():
    """Body: {topic, content?} - returns hashtags + short caption."""
    try:
        data = _payload()
        topic = _topic(data)
        content = data.get("content") or generators.generate_script(topic, CFG)
        hashtags = generators.generate_hashtags(topic, content, CFG)
        subtext = generators.generate_subtext(topic, content, CFG)
        return jsonify(
            {
                "ok": True,
                "topic": topic,
                "hashtags": hashtags,
                "tags": [t.strip() for t in hashtags.split(",") if t.strip()],
                "subtext": subtext,
            }
        )
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"ok": False, "error": str(exc)}), 400


# --------------------------------------------------------------------------
# Timeline editor
# --------------------------------------------------------------------------

@app.get("/editor")
def editor_page():
    return send_from_directory(app.static_folder, "editor.html")


@app.get("/api/editor/presets")
def editor_presets():
    return jsonify({
        "ok": True,
        "captions": editor.CAPTION_PRESETS,
        "filters": editor.FILTER_PRESETS,
        "aspects": {k: list(v) for k, v in editor.ASPECTS.items()},
        "transitions": editor.TRANSITIONS,
        "fonts": sorted({p["font"] for p in editor.CAPTION_PRESETS.values()}),
    })


@app.post("/api/editor/upload")
def editor_upload():
    try:
        f = request.files.get("file")
        if not f or not f.filename:
            raise ValueError("No file uploaded (form field 'file').")
        info = editor.save_upload(f, f.filename)
        info["media_url"] = _media_url(info["path"])
        return jsonify({"ok": True, **info})
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/editor/transcribe")
def editor_transcribe():
    try:
        data = _payload()
        result = editor.transcribe(data.get("src"), data.get("model", "small.en"))
        return jsonify({"ok": True, **result})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.get("/api/editor/waveform")
def editor_waveform():
    try:
        src = request.args.get("src", "")
        cin = float(request.args.get("in", 0) or 0)
        cout = request.args.get("out")
        cout = float(cout) if cout else None
        points = int(request.args.get("points", 160))
        return jsonify({"ok": True, **editor.waveform(src, cin, cout, points)})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/editor/export")
def editor_export():
    try:
        job = _payload()
        result = editor.render(job, CFG)
        return jsonify({"ok": True, **_result_media(result)})
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"ok": False, "error": str(exc)}), 400


# --- background exports with progress -------------------------------------

EXPORT_JOBS = {}
EXPORT_LOCK = threading.Lock()
EXPORT_TTL = 6 * 3600


def _prune_jobs():
    cutoff = time.time() - EXPORT_TTL
    with EXPORT_LOCK:
        for jid in [k for k, v in EXPORT_JOBS.items() if v.get("created", 0) < cutoff]:
            EXPORT_JOBS.pop(jid, None)


@app.post("/api/editor/export/async")
def editor_export_async():
    """Start a render in a worker thread; poll /api/editor/export/status/<id>."""
    try:
        job = _payload()
        if not (job.get("clips") or []):
            raise ValueError("Add at least one clip to the timeline.")
        _prune_jobs()
        jid = uuid.uuid4().hex[:12]
        with EXPORT_LOCK:
            EXPORT_JOBS[jid] = {"status": "queued", "phase": "queued", "progress": 0,
                                "created": time.time(), "result": None, "error": None}

        def work():
            st = EXPORT_JOBS.get(jid)
            if not st:
                return
            st.update(status="running", phase="starting")
            try:
                result = editor.render(
                    job, CFG,
                    progress=lambda phase, pct: st.update(phase=phase, progress=int(pct)),
                )
                st.update(status="done", phase="done", progress=100,
                          result=_result_media(result))
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                st.update(status="error", phase="error", error=str(exc))

        threading.Thread(target=work, daemon=True).start()
        return jsonify({"ok": True, "job_id": jid})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.get("/api/editor/export/status/<job_id>")
def editor_export_status(job_id):
    st = EXPORT_JOBS.get(job_id)
    if not st:
        return jsonify({"ok": False, "error": "Unknown or expired job."}), 404
    payload = {"ok": True, "job_id": job_id, "status": st["status"],
               "phase": st.get("phase"), "progress": st.get("progress", 0)}
    if st["status"] == "done":
        payload["result"] = st.get("result")
    if st["status"] == "error":
        payload["error"] = st.get("error")
    return jsonify(payload)


# --- project save / load ---------------------------------------------------

@app.get("/api/editor/projects")
def editor_projects():
    try:
        return jsonify({"ok": True, "projects": editor.list_projects(CFG)})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.post("/api/editor/project")
def editor_project_save():
    try:
        data = _payload()
        saved = editor.save_project(data.get("name"), data.get("state") or {}, CFG)
        return jsonify({"ok": True, **saved})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.get("/api/editor/project/<path:name>")
def editor_project_load(name):
    try:
        return jsonify({"ok": True, **editor.load_project(name, CFG)})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 400


if __name__ == "__main__":
    server = CFG.get("server", {})
    app.run(
        host=server.get("host", "127.0.0.1"),
        port=int(server.get("port", 5000)),
        debug=bool(server.get("debug", False)),
    )
