"""Video pipelines built on MoviePy (pinned to the 1.x API).

- build_reel: beat-synced image reel (InstaPoster build_reel, consolidated).
- build_text_to_video: script -> TTS -> whisper captions -> Pexels stock
  footage -> rendered video (PostMaker pipeline, consolidated).
"""
import os
import random
import tempfile
import time
import uuid
from pathlib import Path

from . import audio, beats, generators, images
from .config import output_dir


# --------------------------------------------------------------------------
# Whisper timed captions (PostMaker timed_captions_generator, consolidated)
# --------------------------------------------------------------------------

def generate_timed_captions(audio_path, model_size="base", max_caption_size=15):
    """Return [((start, end), caption_text), ...] for an audio file.

    Prefers whisper_timestamped (word-level timing); falls back to
    openai-whisper segment timing when it is not installed.
    """
    try:
        import whisper_timestamped

        model = whisper_timestamped.load_model(model_size)
        analysis = whisper_timestamped.transcribe_timestamped(
            model, str(audio_path), verbose=False, fp16=False
        )
        return _captions_from_words(analysis, max_caption_size)
    except ImportError:
        import whisper

        model = whisper.load_model(model_size)
        analysis = model.transcribe(str(audio_path), fp16=False)
        pairs = []
        for seg in analysis.get("segments", []):
            text = seg.get("text", "").strip()
            if text:
                pairs.append(((float(seg["start"]), float(seg["end"])), text))
        return pairs


def _split_words_by_size(words, max_size):
    half = max_size / 2
    captions = []
    while words:
        caption = words[0]
        words = words[1:]
        while words and len(caption + " " + words[0]) <= max_size:
            caption += " " + words[0]
            words = words[1:]
            if len(caption) >= half and words:
                break
        captions.append(caption)
    return captions


def _captions_from_words(analysis, max_caption_size):
    """Map word-level whisper timestamps onto size-limited caption chunks."""
    import re

    index = 0
    location_to_time = {}
    for segment in analysis.get("segments", []):
        for word in segment.get("words", []):
            new_index = index + len(word["text"]) + 1
            location_to_time[(index, new_index)] = word["end"]
            index = new_index

    words = analysis.get("text", "").split()
    words = [
        re.sub(r"[^\w\s\-_\"']", "", w)
        for w in _split_words_by_size(words, max_caption_size)
    ]
    pairs, position, start_time = [], 0, 0.0
    for word in words:
        position += len(word) + 1
        end_time = next(
            (t for (a, b), t in location_to_time.items() if a <= position <= b),
            None,
        )
        if end_time is not None and word:
            pairs.append(((start_time, end_time), word))
            start_time = end_time
    return pairs


# --------------------------------------------------------------------------
# Pexels background footage (PostMaker background_video_generator)
# --------------------------------------------------------------------------

def search_pexels_videos(query, cfg, orientation="portrait"):
    import requests

    api_key = os.getenv("PEXELS_API_KEY")
    if not api_key:
        raise EnvironmentError("PEXELS_API_KEY is not set.")
    resp = requests.get(
        "https://api.pexels.com/videos/search",
        headers={"Authorization": api_key},
        params={"query": query, "orientation": orientation, "per_page": 15},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def get_best_video(query, cfg, orientation="portrait", used_links=None):
    """Pick the best-resolution stock clip URL for a query (or None)."""
    used_links = used_links or []
    data = search_pexels_videos(query, cfg, orientation)
    videos = data.get("videos", [])
    if orientation == "landscape":
        want_w, want_h = 1920, 1080
        filtered = [
            v for v in videos
            if v["width"] >= want_w and v["height"] >= want_h
        ]
    else:
        want_w, want_h = 1080, 1920
        filtered = [
            v for v in videos
            if v["width"] >= want_w and v["height"] >= want_h
        ]
    ranked = sorted(filtered, key=lambda v: abs(15 - int(v["duration"])))
    for video in ranked:
        for vf in video.get("video_files", []):
            if vf.get("width") == want_w and vf.get("height") == want_h:
                link = vf["link"]
                if link.split(".hd")[0] not in used_links:
                    return link
    return None


def generate_video_urls(timed_searches, cfg, orientation="portrait"):
    """Resolve timed keyword searches to stock clip URLs."""
    used, timed_urls = [], []
    for (t1, t2), keywords in timed_searches:
        url = None
        for query in keywords:
            url = get_best_video(query, cfg, orientation, used)
            if url:
                used.append(url.split(".hd")[0])
                break
        timed_urls.append([[t1, t2], url])
    return timed_urls


def merge_empty_intervals(segments):
    """Extend the previous clip over gaps where no footage was found."""
    merged = []
    i = 0
    while i < len(segments):
        interval, url = segments[i]
        if url is None:
            j = i + 1
            while j < len(segments) and segments[j][1] is None:
                j += 1
            if merged and merged[-1][1] is not None and merged[-1][0][1] == interval[0]:
                merged[-1] = [
                    [merged[-1][0][0], segments[j - 1][0][1]], merged[-1][1]
                ]
            else:
                merged.append([interval, merged[-1][1] if merged else None])
            i = j
        else:
            merged.append([interval, url])
            i += 1
    return merged


def _download(url, suffix=".mp4"):
    import requests

    resp = requests.get(url, timeout=120, headers={"User-Agent": "Mozilla/5.0"})
    resp.raise_for_status()
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    tmp.write(resp.content)
    tmp.close()
    return tmp.name


# --------------------------------------------------------------------------
# Text-to-video render (PostMaker render_engine, consolidated + cleanup fix)
# --------------------------------------------------------------------------

def render_text_to_video(audio_path, timed_captions, background_data, cfg,
                         out_path=None):
    """Composite stock footage + timed captions + narration into an mp4."""
    from moviepy.editor import (
        AudioFileClip, CompositeVideoClip, TextClip, VideoFileClip,
    )

    video_cfg = cfg.get("video", {})
    size = (int(video_cfg.get("width", 1080)), int(video_cfg.get("height", 1920)))
    fps = int(video_cfg.get("fps", 25))
    fonts_cfg = cfg.get("fonts", {})

    downloads, visual_clips = [], []
    try:
        for (t1, t2), url in background_data:
            if not url:
                continue
            local = _download(url)
            downloads.append(local)
            clip = (
                VideoFileClip(local)
                .set_start(t1)
                .set_end(t2)
                .resize(size)
            )
            visual_clips.append(clip)

        audio_clip = AudioFileClip(str(audio_path))
        for (t1, t2), text in timed_captions:
            kwargs = dict(
                txt=text,
                fontsize=int(fonts_cfg.get("caption_size", 72)),
                color="white",
                stroke_color="black",
                stroke_width=3,
                method="label",
            )
            if fonts_cfg.get("caption"):
                kwargs["font"] = fonts_cfg["caption"]
            caption = (
                TextClip(**kwargs)
                .set_start(t1)
                .set_end(t2)
                .set_position(("center", int(size[1] * 0.72)))
            )
            visual_clips.append(caption)

        video = CompositeVideoClip(visual_clips, size=size)
        video = video.set_audio(audio_clip).set_duration(audio_clip.duration)

        if out_path is None:
            out_path = output_dir(cfg, "videos") / f"video_{uuid.uuid4().hex[:10]}.mp4"
        else:
            out_path = Path(out_path)
            out_path.parent.mkdir(parents=True, exist_ok=True)
        video.write_videofile(
            str(out_path), codec="libx264", audio_codec="aac",
            fps=fps, preset="veryfast",
        )
        return str(out_path)
    finally:
        for local in downloads:
            try:
                os.remove(local)
            except OSError:
                pass


def build_text_to_video(topic, cfg, script=None):
    """Full text-to-video pipeline: script -> TTS -> captions -> stock -> mp4."""
    script = script or generators.generate_script(topic, cfg)
    tts_path = audio.generate_tts(script, cfg)
    captions = generate_timed_captions(
        tts_path, cfg.get("captions", {}).get("whisper_model", "base"),
        cfg.get("captions", {}).get("max_caption_size", 15),
    )
    orientation = cfg.get("video", {}).get("orientation", "portrait")
    queries = generators.generate_video_search_queries(script, captions, cfg)
    background = merge_empty_intervals(generate_video_urls(queries, cfg, orientation))
    if not any(url for _, url in background):
        raise RuntimeError(
            "No background footage found on Pexels for this topic; "
            "check PEXELS_API_KEY and try a more visual topic."
        )
    out = render_text_to_video(tts_path, captions, background, cfg)
    return {"path": out, "script": script, "captions": len(captions)}


# --------------------------------------------------------------------------
# Beat-synced reel (InstaPoster build_reel, consolidated)
# --------------------------------------------------------------------------

def _pick_music(cfg, music_path=None):
    """Use an explicit music file, else a random track from the local dir."""
    if music_path:
        if not Path(music_path).exists():
            raise FileNotFoundError(f"Music file not found: {music_path}")
        return str(music_path)
    local_dir = Path(cfg.get("music", {}).get("local_dir", "assets/music"))
    if not local_dir.is_absolute():
        from .config import ROOT
        local_dir = ROOT / local_dir
    if local_dir.exists():
        tracks = [
            p for p in local_dir.iterdir()
            if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg")
        ]
        if tracks:
            return str(random.choice(tracks))
    return None


def build_reel(topic, cfg, text=None, music_path=None, image_paths=None,
               out_path=None):
    """Render a beat-synced reel: TTS narration + music + image cuts on beats.

    Returns dict with the mp4 path plus beat metadata.
    """
    import numpy as np
    from moviepy.editor import (
        AudioFileClip, CompositeAudioClip, CompositeVideoClip, ImageClip,
        TextClip, concatenate_videoclips, vfx,
    )
    import moviepy.audio.fx.all as afx

    reel_cfg = cfg.get("reel", {})
    size = (int(reel_cfg.get("width", 1080)), int(reel_cfg.get("height", 1920)))
    fps = int(reel_cfg.get("fps", 24))
    fonts_cfg = cfg.get("fonts", {})

    # 1. Script + voice-over
    text = text or generators.generate_script(topic, cfg)
    profile = audio.voice_profile_for_topic(topic, cfg)
    tts_path = audio.generate_tts(
        text, cfg, voice=profile.get("voice"), prosody=profile
    )
    tts_clip = AudioFileClip(tts_path)
    duration = min(tts_clip.duration, float(reel_cfg.get("max_duration", 60)))

    # 2. Background music + beat detection
    music_file = _pick_music(cfg, music_path)
    music_clip, beat_times, bpm = None, [], None
    if music_file:
        try:
            music_file = audio.trim_audio_to_duration(music_file, duration)
            bpm, beat_times = beats.get_bpm_and_beat_times(music_file)
            beat_times = [b for b in beat_times if b < duration]
            music_clip = AudioFileClip(music_file).volumex(
                float(reel_cfg.get("music_volume", 0.06))
            )
        except Exception as exc:  # noqa: BLE001 - music is optional
            print(f"[WARN] Music/beat detection failed: {exc}")
            music_clip, beat_times, bpm = None, [], None

    if music_clip:
        if music_clip.duration < duration:
            music_clip = music_clip.fx(afx.audio_loop, duration=duration)
        else:
            music_clip = music_clip.subclip(0, duration)
        mixed = CompositeAudioClip(
            [tts_clip.volumex(float(reel_cfg.get("tts_volume", 1.0))), music_clip]
        )
    else:
        mixed = tts_clip.volumex(float(reel_cfg.get("tts_volume", 1.0)))

    # 3. Images
    if not image_paths:
        image_paths = images.fetch_images(
            cfg, count=int(reel_cfg.get("image_count", 40))
        )
    gritty = (topic or "").lower() in (
        "sigma", "manipulation techniques", "dark truths", "depressed quotes",
    )

    # 4. Cut images on the beat (or slow fades when no music/beats)
    clips = []
    if beat_times:
        intervals = beats.beat_intervals(
            beat_times, duration, int(reel_cfg.get("beats_per_image", 4))
        )
        for start, end in intervals:
            path = images.filter_image(random.choice(image_paths),
                                       dark=gritty, gritty=gritty)
            span = end - start
            clip = (
                ImageClip(path)
                .set_start(start)
                .set_duration(span)
                .fx(vfx.fadein, min(span / 4, 0.3))
                .fx(vfx.fadeout, min(span / 4, 0.3))
                .fx(vfx.resize, lambda t, s=span: 1 + 0.02 * np.sin(2 * np.pi * t / s))
                .resize(size)
            )
            clips.append(clip)
    else:
        count = max(1, int(reel_cfg.get("fallback_images", 5)))
        span = duration / count
        chosen = (
            random.sample(image_paths, count)
            if len(image_paths) >= count
            else [random.choice(image_paths) for _ in range(count)]
        )
        for idx, path in enumerate(chosen):
            path = images.filter_image(path, dark=gritty, gritty=gritty)
            clip = ImageClip(path).set_duration(span)
            if idx % 2 == 0:
                clip = clip.fx(vfx.fadein, 0.5).fx(vfx.fadeout, 0.5)
            else:
                clip = clip.fx(vfx.colorx, 1.1 + 0.1 * random.random())
            clips.append(clip.resize(size))

    background = concatenate_videoclips(clips, method="compose")

    # 5. Timed captions from the narration
    layers = [background]
    try:
        captions = generate_timed_captions(
            tts_path, cfg.get("captions", {}).get("whisper_model", "base")
        )
        for (start, end), caption in captions:
            if end <= start or start >= duration:
                continue
            kwargs = dict(
                txt=caption,
                fontsize=int(fonts_cfg.get("caption_size", 72)),
                color="white",
                stroke_color="black",
                stroke_width=2,
                method="caption",
                size=(size[0] - 80, None),
            )
            if fonts_cfg.get("caption"):
                kwargs["font"] = fonts_cfg["caption"]
            layers.append(
                TextClip(**kwargs)
                .set_start(start)
                .set_duration(min(end, duration) - start)
                .set_position(("center", int(size[1] * 0.70)))
            )
    except Exception as exc:  # noqa: BLE001 - captions are optional
        print(f"[WARN] Caption generation skipped: {exc}")

    # 6. Watermark
    handle = cfg.get("instagram", {}).get("watermark_handle")
    if handle:
        wm_kwargs = dict(
            txt=f"@{handle}",
            fontsize=int(fonts_cfg.get("watermark_size", 30)),
            color="white", stroke_color="black", stroke_width=1, method="label",
        )
        if fonts_cfg.get("watermark"):
            wm_kwargs["font"] = fonts_cfg["watermark"]
        layers.append(
            TextClip(**wm_kwargs)
            .set_opacity(0.35)
            .set_start(0)
            .set_duration(duration)
            .set_position(("center", size[1] - 220))
        )

    final = (
        CompositeVideoClip(layers, size=size)
        .set_audio(mixed)
        .set_duration(duration)
    )
    if out_path is None:
        slug = "".join(c for c in (topic or "reel").lower() if c.isalnum())[:24]
        out_path = output_dir(cfg, "reels") / f"reel_{slug}_{int(time.time())}.mp4"
    else:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
    final.write_videofile(str(out_path), fps=fps, audio_codec="aac")
    return {
        "path": str(out_path),
        "script": text,
        "bpm": bpm,
        "beats": len(beat_times),
        "duration": duration,
    }
