"""Instagram posting wrapper around instagrapi.

Credentials come from INSTAGRAM_USERNAME / INSTAGRAM_PASSWORD env vars.
Login sessions are cached to a local settings file (gitignored) so repeated
posts do not trigger fresh logins.
"""
import os
from pathlib import Path

from .config import ROOT, output_dir

_client = None


def get_client(cfg):
    """Return a logged-in instagrapi Client (cached per process)."""
    global _client
    if _client is not None:
        return _client

    from instagrapi import Client

    username = cfg.get("instagram", {}).get("username") or os.getenv("INSTAGRAM_USERNAME")
    password = os.getenv("INSTAGRAM_PASSWORD")
    if not username or not password:
        raise EnvironmentError(
            "INSTAGRAM_USERNAME / INSTAGRAM_PASSWORD are not set."
        )

    session_file = Path(
        cfg.get("instagram", {}).get("session_file", "output/ig_session.json")
    )
    if not session_file.is_absolute():
        session_file = ROOT / session_file
    session_file.parent.mkdir(parents=True, exist_ok=True)

    client = Client()
    if session_file.exists():
        try:
            client.load_settings(session_file)
            client.login(username, password)
        except Exception:  # noqa: BLE001 - stale session, log in fresh
            client = Client()
            client.login(username, password)
    else:
        client.login(username, password)
    client.dump_settings(session_file)
    _client = client
    return client


def build_caption(topic, content, cfg):
    """Compose subtext + hashtags into a post caption."""
    from . import generators

    subtext = generators.generate_subtext(topic, content, cfg)
    tags = generators.generate_hashtags(topic, content, cfg).replace(",", " ")
    return f"{subtext}\n\n{tags}"


def post_media(cfg, media_path, caption, kind="photo"):
    """Upload media to Instagram. kind: photo | reel | album."""
    client = get_client(cfg)
    if kind == "reel":
        media = client.clip_upload(str(media_path), caption=caption)
    elif kind == "album":
        paths = media_path if isinstance(media_path, (list, tuple)) else [media_path]
        media = client.album_upload([str(p) for p in paths], caption=caption)
    else:
        media = client.photo_upload(str(media_path), caption=caption)
    return {"id": getattr(media, "pk", None), "code": getattr(media, "code", None)}
