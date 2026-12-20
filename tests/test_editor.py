"""Fast, browser-free tests for the timeline editor engine.

Run:  .venv/bin/python -m pytest -q
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import editor  # noqa: E402

HAS_FFMPEG = bool(shutil.which("ffmpeg"))


# ---------------------------------------------------------------- captions
def test_ass_colors_are_bgr():
    assert editor._ass_color("#FFE500") == "&H0000E5FF"
    assert editor._ass_color("#000000") == "&H00000000"


def test_ass_time_format():
    assert editor._ass_time(0) == "0:00:00.00"
    assert editor._ass_time(61.5) == "0:01:01.50"
    assert editor._ass_time(-3) == "0:00:00.00"


def test_ass_escapes_braces():
    seg = [{"start": 0, "end": 1, "text": "a {b} c\\d"}]
    out = editor.build_ass(seg, "minimal", 720, 1280)
    assert "\\{b\\}" in out and "\\\\d" in out


def test_karaoke_words_emit_kf_tags():
    seg = [{"start": 0.2, "end": 1.8, "words": [
        {"w": "THIS", "start": 0.2, "end": 0.7},
        {"w": "IS", "start": 0.7, "end": 0.95},
    ]}]
    out = editor.build_ass(seg, "hormozi", 720, 1280)
    assert "\\kf50" in out and "\\kf25" in out
    assert "Dialogue: 0,0:00:00.20,0:00:01.80,Cap" in out
    assert "this" not in out          # caps preset upper-cases


def test_no_karaoke_without_words():
    out = editor.build_ass([{"start": 0, "end": 1, "text": "hello"}],
                           "minimal", 720, 1280)
    assert "\\kf" not in out and "Dialogue: 0" in out


# ----------------------------------------------------------------- filters
def test_filter_preset_and_overrides():
    warm = editor._filter_chain({"preset": "warm"})
    assert "colorbalance=" in warm and "saturation=1.15" in warm
    tuned = editor._filter_chain({"preset": "warm", "contrast": 1.4,
                                  "saturation": 0.25, "brightness": -0.1})
    assert "contrast=1.4" in tuned and "saturation=0.25" in tuned
    assert "brightness=-0.1" in tuned


def test_unknown_filter_falls_back_to_none():
    assert editor._filter_chain({"preset": "does-not-exist"}) == ""


def test_target_size():
    assert editor._target_size("9:16", 1080) == (1080, 1920)
    assert editor._target_size("16:9", 720) == (1280, 720)
    assert editor._target_size("1:1", 1080) == (1080, 1080)


# ---------------------------------------------------------------- projects
def test_project_roundtrip(tmp_path):
    cfg = {"output_dir": str(tmp_path)}
    state = {"clips": [{"src": "/media/output/uploads/x.mp4", "in": 0, "out": 2}],
             "captionPreset": "hormozi", "captions": {"segments": []}}
    saved = editor.save_project("My Short!", state, cfg)
    assert Path(saved["path"]).is_file()
    listed = editor.list_projects(cfg)
    assert [p["name"] for p in listed] == ["My Short!"]
    loaded = editor.load_project("My Short!", cfg)
    assert loaded["state"]["clips"][0]["out"] == 2


def test_empty_timeline_refused(tmp_path):
    with pytest.raises(ValueError):
        editor.save_project("x", {"clips": []}, {"output_dir": str(tmp_path)})


def test_bad_project_name_refused(tmp_path):
    with pytest.raises(ValueError):
        editor.save_project("///", {"clips": [1]}, {"output_dir": str(tmp_path)})


# ------------------------------------------------------------- render smoke
@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_render_burns_captions():
    work = ROOT / "output" / "pytest-tmp"
    work.mkdir(parents=True, exist_ok=True)
    src = work / "src.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
                    "-i", "color=c=0x203040:s=360x640:d=1.2:r=24",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    str(src)], check=True)
    job = {
        "clips": [{"src": str(src), "in": 0, "out": 1.0}],
        "aspect": "9:16", "resolution": 360, "fps": 24,
        "captions": {"enabled": True, "preset": "hormozi",
                     "segments": [{"start": 0.05, "end": 0.9, "text": "PROOF"}]},
    }
    seen = []
    out = editor.render(job, {"output_dir": str(work)}, progress=lambda p, v: seen.append((p, v)))
    assert Path(out["path"]).is_file()
    assert out["width"] == 360 and out["height"] == 640
    assert seen and seen[-1][1] == 100          # progress reported up to 100

    frame = work / "f.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0.4", "-i", out["path"],
                    "-frames:v", "1", str(frame)], check=True)
    from PIL import Image
    import numpy as np
    a = np.asarray(Image.open(frame).convert("RGB")).astype(int)
    H = a.shape[0]
    band = a[int(H * 0.70):int(H * 0.97), :, :]
    yellow = int(((band[..., 0] > 200) & (band[..., 1] > 170) & (band[..., 2] < 90)).sum())
    assert yellow > 50, f"expected karaoke yellow text, found {yellow} px"
    shutil.rmtree(work, ignore_errors=True)


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_render_rejects_empty_job():
    with pytest.raises(ValueError):
        editor.render({"clips": []}, {})
