"""Image generation and processing.

- HuggingFace FLUX / Stable Diffusion generation (from CreativeAutoPost).
- Picsum stock fetching + PIL filters (from InstaPoster/tools.py).
- Quote-card static post rendering (from InstaPoster make_image_post).
"""
import os
import random
import time
import uuid
from pathlib import Path

from .config import output_dir


def generate_ai_images(prompt, cfg, count=1, models=None):
    """Generate `count` images with HF InferenceClient, rotating models.

    Returns a list of saved PNG paths. Requires HF_TOKEN.
    """
    from huggingface_hub import InferenceClient

    token = os.getenv("HF_TOKEN")
    if not token:
        raise EnvironmentError("HF_TOKEN is not set; cannot generate AI images.")
    model_pool = list(models or cfg.get("images", {}).get("hf_models", []))
    if not model_pool:
        raise ValueError("No HuggingFace models configured (images.hf_models).")

    out_dir = output_dir(cfg, "images")
    paths, errors = [], []
    pool = model_pool[:]
    for idx in range(count):
        if not pool:
            pool = model_pool[:]
        model = random.choice(pool)
        pool.remove(model)
        try:
            client = InferenceClient(model, token=token)
            image = client.text_to_image(prompt)
            path = out_dir / f"ai_{uuid.uuid4().hex[:10]}.png"
            image.save(str(path))
            paths.append(str(path))
            time.sleep(1)
        except Exception as exc:  # noqa: BLE001 - try next model
            errors.append(f"{model}: {exc}")
    if not paths:
        raise RuntimeError(f"All image models failed: {'; '.join(errors)}")
    return paths


def fetch_images(cfg, count=1, grayscale=None, out_dir=None):
    """Download `count` random stock images from Picsum; returns paths."""
    import requests

    img_cfg = cfg.get("images", {})
    base_url = img_cfg.get("picsum_url", "https://picsum.photos/1080/1920")
    if grayscale is None:
        grayscale = bool(img_cfg.get("grayscale", False))
    out_dir = out_dir or output_dir(cfg, "images")
    paths = []
    for _ in range(count):
        url = base_url + ("?grayscale" if grayscale else "")
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()
        path = out_dir / f"img_{uuid.uuid4().hex[:10]}.jpg"
        path.write_bytes(resp.content)
        paths.append(str(path))
    return paths


def filter_image(path, dark=False, gritty=False):
    """Apply mood filters (blur for dark/gritty topics); returns new path."""
    from PIL import Image, ImageFilter

    img = Image.open(path).convert("RGB")
    if dark or gritty:
        img = img.filter(ImageFilter.GaussianBlur(2 if gritty else 1))
    src = Path(path)
    out = src.with_name(f"{src.stem}_f.jpg")
    img.save(str(out), format="JPEG")
    return str(out)


def _load_font(font_path, size):
    from PIL import ImageFont

    if font_path:
        try:
            return ImageFont.truetype(font_path, size)
        except OSError:
            pass
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except OSError:
        return ImageFont.load_default()


def make_image_post(text, cfg, image_path=None, out_path=None):
    """Render a quote-card static post (Pillow) and return its path."""
    from PIL import Image, ImageDraw

    size = (1080, 1080)
    if image_path:
        img = Image.open(image_path).convert("RGB").resize(size)
    else:
        img = Image.new("RGB", size, (18, 18, 24))
    draw = ImageDraw.Draw(img)

    fonts_cfg = cfg.get("fonts", {})
    quote_font = _load_font(fonts_cfg.get("main"), int(fonts_cfg.get("quote_size", 60)))
    wm_font = _load_font(
        fonts_cfg.get("watermark"), int(fonts_cfg.get("watermark_size", 30))
    )

    # Word-wrap the text to the card width.
    max_width = size[0] - 120
    lines = []
    for paragraph in text.split("\n"):
        current = ""
        for word in paragraph.split():
            trial = f"{current} {word}".strip()
            if draw.textlength(trial, font=quote_font) <= max_width:
                current = trial
            else:
                if current:
                    lines.append(current)
                current = word
        lines.append(current)

    line_height = int(fonts_cfg.get("quote_size", 60)) + 14
    total_height = line_height * len(lines)
    y = max(60, (size[1] - total_height) // 2)
    for line in lines:
        width = draw.textlength(line, font=quote_font)
        x = (size[0] - width) / 2
        draw.rectangle(
            [(x - 12, y - 6), (x + width + 12, y + line_height - 8)],
            fill=(30, 30, 30),
        )
        draw.text((x, y), line, font=quote_font, fill=(255, 255, 255))
        y += line_height

    handle = cfg.get("instagram", {}).get("watermark_handle")
    if handle:
        wm = f"@{handle}"
        bbox = draw.textbbox((0, 0), wm, font=wm_font)
        ww, wh = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text(
            (size[0] - ww - 20, size[1] - wh - 24),
            wm,
            font=wm_font,
            fill=(220, 220, 220),
        )

    if out_path is None:
        out_path = output_dir(cfg, "posts") / f"post_{uuid.uuid4().hex[:10]}.jpg"
    else:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_path), format="JPEG", quality=92)
    return str(out_path)
