"""Content Automation Suite - Flask backend.

Exposes the content pipelines as JSON endpoints:
    GET  /api/health      - liveness + configuration status
    POST /api/reel        - beat-synced reel (MoviePy + Librosa + edge-tts)
    POST /api/image-post  - AI image (HF FLUX/SD) or quote-card static post
    POST /api/video       - text-to-video with Pexels footage + whisper captions
    POST /api/hashtags    - hashtag generation for a topic/content

Run:  python app.py   (serves the control panel at http://127.0.0.1:5000)
"""
import os
import traceback
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from core import generators, images, instagram, video
from core.config import ROOT, load_config

# Load .env if present (never required; real env vars take precedence).
try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

CFG = load_config()

app = Flask(__name__, static_folder="static", static_url_path="/static")


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "app": "content-automation-suite",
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


def _payload():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object.")
    return data


def _topic(data):
    topic = (data.get("topic") or "").strip()
    if not topic:
        raise ValueError("'topic' is required.")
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
        return jsonify({"ok": True, **result, "published": published})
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
        text = data.get("text") or generators.generate_script(topic, CFG)
        if mode == "ai":
            prompt = data.get("prompt") or (
                f"Cinematic, high-detail vertical artwork evoking '{topic}', "
                "dramatic lighting, no text."
            )
            paths = images.generate_ai_images(
                prompt, CFG, count=int(data.get("count", 1))
            )
            media_path = paths[0] if len(paths) == 1 else paths
            kind = "photo" if len(paths) == 1 else "album"
        else:
            media_path = images.make_image_post(text, CFG)
            kind = "photo"
        published = None
        if data.get("publish"):
            caption = instagram.build_caption(topic, text, CFG)
            published = _maybe_publish(data, CFG, media_path, caption, kind)
        return jsonify(
            {"ok": True, "mode": mode, "path": media_path, "text": text,
             "published": published}
        )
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
        return jsonify({"ok": True, **result, "published": published})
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


if __name__ == "__main__":
    server = CFG.get("server", {})
    app.run(
        host=server.get("host", "127.0.0.1"),
        port=int(server.get("port", 5000)),
        debug=bool(server.get("debug", False)),
    )
