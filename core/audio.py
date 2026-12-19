"""Text-to-speech via edge-tts (consolidated from InstaPoster/tools.py).

Includes prosody normalization (rate/pitch), topic-driven voice profiles,
and audio trimming/looping to a target duration.
"""
import asyncio
import uuid
from pathlib import Path

from .config import output_dir


def edge_rate(val):
    """Normalize any rate value to a valid edge-tts '+N%' / '-N%' string."""
    if val is None:
        return "+0%"
    sval = str(val).strip()
    if sval in ("0", "0%", "+0%", "default", ""):
        return "+0%"
    if sval.endswith("%"):
        try:
            num = int(sval.replace("%", ""))
            return f"{'+' if num >= 0 else ''}{num}%"
        except ValueError:
            return "+0%"
    if sval.startswith(("+", "-")) and sval[1:].isdigit():
        num = int(sval)
        return f"{'+' if num >= 0 else ''}{num}%"
    try:
        num = int(sval)
        return f"{'+' if num >= 0 else ''}{num}%"
    except ValueError:
        return "+0%"


def edge_pitch(val):
    """Normalize a pitch value to '+NHz'/'-NHz', or None to omit it."""
    if val is None:
        return None
    if isinstance(val, (int, float)) and val == 0:
        return None
    if isinstance(val, str):
        sval = val.strip()
        if sval in ("0", "0Hz", "default", ""):
            return None
        if sval.endswith("Hz") and sval.startswith(("+", "-")):
            try:
                int(sval.replace("Hz", ""))
                return sval
            except ValueError:
                return None
        if sval.startswith(("+", "-")) and sval[1:].isdigit():
            return f"{sval}Hz"
    try:
        num = int(val)
        if num == 0:
            return None
        return f"{'+' if num > 0 else ''}{num}Hz"
    except (TypeError, ValueError):
        return None


def voice_profile_for_topic(topic, cfg):
    """Pick voice + prosody for a topic using config voice/style mappings."""
    tts_cfg = cfg.get("tts", {})
    style = tts_cfg.get("topic_styles", {}).get((topic or "").lower().strip())
    profile = tts_cfg.get("voice_mappings", {}).get(style) if style else None
    if not profile:
        profile = {
            "voice": tts_cfg.get("default_voice", "en-US-AriaNeural"),
            "rate": tts_cfg.get("rate", "+0%"),
            "pitch": tts_cfg.get("pitch"),
        }
    return profile


async def _tts_to_file(text, voice, rate, pitch, out_path):
    import edge_tts

    kwargs = {"text": text, "voice": voice, "rate": rate}
    if pitch:
        kwargs["pitch"] = pitch
    communicate = edge_tts.Communicate(**kwargs)
    await communicate.save(str(out_path))


def generate_tts(text, cfg, voice=None, prosody=None, out_path=None):
    """Synthesize speech to an mp3 file; returns the file path."""
    if not text or not text.strip():
        raise ValueError("Cannot generate TTS from empty text.")
    tts_cfg = cfg.get("tts", {})
    prosody = prosody or {}
    voice = voice or tts_cfg.get("default_voice", "en-US-AriaNeural")
    rate = edge_rate(prosody.get("rate", tts_cfg.get("rate", "+0%")))
    pitch = edge_pitch(prosody.get("pitch", tts_cfg.get("pitch")))
    if out_path is None:
        out_path = output_dir(cfg, "audio") / f"tts_{uuid.uuid4().hex[:12]}.mp3"
    else:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
    asyncio.run(_tts_to_file(text, voice, rate, pitch, out_path))
    return str(out_path)


def trim_audio_to_duration(input_path, target_duration_sec, out_path=None):
    """Trim (or loop) audio to exactly target_duration_sec using pydub."""
    from pathlib import Path

    from pydub import AudioSegment

    audio = AudioSegment.from_file(input_path)
    if len(audio) == 0:
        raise ValueError(f"Audio file is empty: {input_path}")
    duration_ms = int(target_duration_sec * 1000)
    if len(audio) >= duration_ms:
        trimmed = audio[:duration_ms]
    else:
        loops = -(-duration_ms // len(audio))
        trimmed = (audio * loops)[:duration_ms]
    if out_path is None:
        src = Path(input_path)
        out_path = src.with_name(f"{src.stem}_trimmed_{target_duration_sec:.2f}.mp3")
    trimmed.export(str(out_path), format="mp3")
    return str(out_path)
