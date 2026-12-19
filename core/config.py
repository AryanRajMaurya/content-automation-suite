"""YAML-driven configuration for Content Automation Suite.

Pattern consolidated from the LD instaposter config.yaml approach:
defaults live here, config.yaml (copied from config.yaml.example) overrides
them, and environment variables always win for credentials.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "server": {"host": "127.0.0.1", "port": 5000, "debug": False},
    "output_dir": "output",
    "topics": [
        "human psychology", "motivation", "shocking facts", "short poetry",
        "self improvement", "success quotes", "dark truths", "healing",
    ],
    "reel": {
        "width": 1080,
        "height": 1920,
        "fps": 24,
        "max_duration": 60,
        "beats_per_image": 4,
        "image_count": 40,
        "fallback_images": 5,
        "music_volume": 0.06,
        "tts_volume": 1.0,
        "caption_margin_ratio": 0.12,
    },
    "tts": {
        "default_voice": "en-US-AriaNeural",
        "rate": "+0%",
        "pitch": None,
        "voice_mappings": {
            "sad": {"voice": "en-US-JennyNeural", "rate": "+0%", "pitch": "-20Hz"},
            "serious": {"voice": "en-US-GuyNeural", "rate": "+0%", "pitch": "-28Hz"},
            "psychology": {"voice": "en-IN-PrabhatNeural", "rate": "+25%", "pitch": None},
            "poetry": {"voice": "en-GB-SoniaNeural", "rate": "+12%", "pitch": None},
            "motivation": {"voice": "en-AU-NatashaNeural", "rate": "+20%", "pitch": "+10Hz"},
            "healing": {"voice": "en-GB-LibbyNeural", "rate": "+0%", "pitch": "+20Hz"},
        },
        "topic_styles": {
            "depressed quotes": "sad",
            "loneliness": "sad",
            "trauma": "sad",
            "heart breaking facts": "sad",
            "manipulation techniques": "serious",
            "sigma": "serious",
            "dark truths": "serious",
            "confidence": "serious",
            "human psychology": "psychology",
            "self improvement": "psychology",
            "emotional intelligence": "psychology",
            "short poetry": "poetry",
            "poems": "poetry",
            "very short stories": "poetry",
            "motivation": "motivation",
            "success quotes": "motivation",
            "healing": "healing",
            "female psychology": "healing",
        },
    },
    "music": {
        "local_dir": "assets/music",
        "volume": 0.06,
    },
    "images": {
        "picsum_url": "https://picsum.photos/1080/1920",
        "grayscale": False,
        "cache_dir": "output/images",
        "hf_models": [
            "black-forest-labs/FLUX.1-schnell",
            "stabilityai/stable-diffusion-3.5-large",
            "stabilityai/stable-diffusion-xl-base-1.0",
            "stabilityai/stable-diffusion-3.5-large-turbo",
        ],
    },
    "fonts": {
        "main": None,
        "caption": None,
        "watermark": None,
        "quote_size": 60,
        "caption_size": 72,
        "watermark_size": 30,
    },
    "captions": {
        "whisper_model": "base",
        "max_caption_size": 15,
    },
    "video": {
        "orientation": "portrait",
        "fps": 25,
        "width": 1080,
        "height": 1920,
    },
    "openai": {"model": "gpt-4o"},
    "instagram": {
        "username": None,
        "session_file": "output/ig_session.json",
        "watermark_handle": None,
    },
    "post": {"auto_publish": False},
}


def deep_merge(base, override):
    """Recursively merge override into base (override wins)."""
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path=None):
    """Load config.yaml (or config.yaml.example as fallback) over defaults."""
    import yaml

    candidates = []
    if path:
        candidates.append(Path(path))
    env_path = os.getenv("CONFIG_PATH")
    if env_path:
        candidates.append(Path(env_path))
    candidates += [ROOT / "config.yaml", ROOT / "config.yaml.example"]

    cfg = dict(DEFAULTS)
    for candidate in candidates:
        if candidate and candidate.exists():
            with open(candidate, "r", encoding="utf-8") as fh:
                loaded = yaml.safe_load(fh) or {}
            cfg = deep_merge(cfg, loaded)
            break

    # Environment variables always win for credentials / key settings.
    cfg["instagram"]["username"] = (
        os.getenv("INSTAGRAM_USERNAME") or cfg["instagram"].get("username")
    )
    cfg["instagram"]["watermark_handle"] = (
        os.getenv("IG_WATERMARK_HANDLE")
        or cfg["instagram"].get("watermark_handle")
        or cfg["instagram"]["username"]
    )
    server = cfg["server"]
    server["host"] = os.getenv("FLASK_HOST", server["host"])
    server["port"] = int(os.getenv("FLASK_PORT", server["port"]))
    return cfg


def output_dir(cfg, *parts):
    """Resolve (and create) a path under the configured output directory."""
    base = Path(cfg.get("output_dir", "output"))
    if not base.is_absolute():
        base = ROOT / base
    target = base.joinpath(*parts) if parts else base
    target.mkdir(parents=True, exist_ok=True)
    return target
