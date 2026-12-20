# Content Automation Suite — Setup & User Guide

This guide walks through everything in order: get the app running, use the timeline
editor (the part that needs **no API keys at all**), then optionally plug in keys for
the AI generation features.

Total time: **about 10 minutes** for the editor-only setup.

---

## 0. What you get

Two surfaces, one backend:

| Surface | URL | Needs keys? |
|---|---|---|
| **Timeline Editor** — upload clips, trim, reorder, burn styled captions, filter, watermark, music, export one MP4 | `http://127.0.0.1:5000/editor` | **No** — only Python + ffmpeg |
| **Studio** — beat-synced reels, AI image posts, text-to-video, hashtags, Instagram publishing | `http://127.0.0.1:5000/` | Yes, per feature |

Everything renders locally. Uploaded media is written to `output/uploads/`,
finished files to `output/exports/`, and nothing leaves the machine unless a key-backed
feature (AI image, stock footage, publish) calls out.

---

## 1. Prerequisites

You need exactly two things before running anything:

1. **Python 3.10 or newer** — check with `python3 --version`
2. **ffmpeg on your PATH** — check with `ffmpeg -version`

ffmpeg does all video work (normalise, concat, captions, encode). Without it the app
still starts, but export fails and the editor shows a red `ffmpeg` badge.

Installation:

- **macOS**: `brew install ffmpeg`
- **Ubuntu/Debian**: `sudo apt update && sudo apt install -y ffmpeg`
- **Windows**: `winget install Gyan.FFmpeg` (then reopen the terminal)

---

## 2. Install the app

From the project folder:

```bash
bash setup.sh
```

That script:

1. creates `.venv/`
2. installs the **editor** dependencies from `requirements-editor.txt` (fast — no
   torch, no whisper, no librosa compile)
3. copies `.env.example` → `.env` if it does not exist yet
4. prints the start command

Manual equivalent if you prefer:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-editor.txt   # Windows: .venv\Scripts\python
```

---

## 3. Start it

```bash
.venv/bin/python app.py          # Windows: .venv\Scripts\python app.py
```

You should see:

```
 * Running on http://127.0.0.1:5000
```

Two checks that prove the backend is healthy:

```bash
curl -s http://127.0.0.1:5000/api/health
```

Look for `"ffmpeg": "ffmpeg version 6.x…"` — if it is `null`, ffmpeg is not on PATH.
Then open <http://127.0.0.1:5000/editor>. The `ffmpeg` badge in the header must be
green before exporting.

You do **not** need `.env` or any keys for the editor. Keep `.env` empty and the studio
panels will report their integrations as disconnected while the editor keeps working.

---

## 4. The editor, step by step

### 4.1 Empty state

![Empty editor](screenshots/01-empty.png)

Three zones: **Media** (left), **preview + transport** (centre), **inspector** (right,
four tabs), and the **timeline strip** along the bottom. Header has the ffmpeg/save
status and **Export MP4**.

### 4.2 Add media

![Uploaded media](screenshots/02-uploaded.png)

Drag files onto the dashed drop zone, or click it. Accepted: MP4, MOV, WebM, MKV, AVI,
M4V, JPG, PNG, WebP, MP3, WAV, M4A, OGG. Uploads are capped at **512 MB per request**;
each file is copied into `output/uploads/` and probed for duration/size/audio.

### 4.3 Build the timeline

![Timeline with clips](screenshots/03-timeline.png)

Click the **+** on an asset to append it as a clip. On the timeline you can:

- **Drag** a clip left/right to reorder it
- click a clip to select it, then **Remove** (`×`) or **Duplicate**
- **Reverse** the whole order
- click an **audio** asset's **+** to use it as the music bed instead of a clip

Each clip block shows the first frame, its index, name and trimmed length.

### 4.4 Trim

Select a clip → **Clip** tab:

- type `In` / `Out` in seconds, or drag the in-point slider
- the preview loops only the trimmed range; playback stops at `Out`
- still images default to 3 s and can be lengthened by raising `Out`

Trims are non-destructive — the source file is never modified.

### 4.5 Captions

![Captions tab](screenshots/04-captions.png)

Seven capish-style presets (Hormozi, Karaoke, Neon, Gradient Pop, Bounce, Minimal,
Classic). The preview approximates font, stroke, shadow and the karaoke colour sweep;
the export uses ffmpeg's ASS renderer with word-level timing.

Three ways to fill them:

1. **+ At playhead** — adds a 2.2 s segment at the current time, then type the text.
2. **Split text…** — paste a script; it is split into ~3-word chunks spread evenly
   across the selected clip. Fastest path for a talking-head video.
3. Type start/end/text per segment in the list — exact control.

Then choose **Position** (bottom/middle/top) and **Size** (small → huge).

Auto-transcription from audio needs Whisper (`requirements.txt` plus the transcribe
tool); manual captions always work and need nothing.

### 4.6 Look

![Look tab](screenshots/05-look.png)

Pick a filter preset (Warm, Cool, B&W, Vivid, Cinematic, Vintage) then fine-tune
brightness ±50, contrast 50–180, saturation 0–200. Preset and sliders combine, and the
preview applies the same maths so what you see is what gets encoded.

### 4.7 Output

![Output tab](screenshots/06-output.png)

- **Aspect**: 9:16, 16:9, 1:1, 4:5
- **Resolution**: 720p / 1080p / 1440p (short side scales from the 1080 base)
- **FPS**: 24 / 30 / 60
- **Watermark**: any handle, drawn bottom-centre at 50 % opacity
- **Music bed**: choose an uploaded audio file, set its level 0–100 %

### 4.8 Export

Press **Export MP4** (header or Output tab). Rendering runs in the background —
the modal shows the live phase and percentage (`normalising clips`, `joining clips`,
`encoding`) read from ffmpeg itself, so a long render never looks frozen. One ffmpeg
pass per clip normalises, one concat, one final pass burns captions + watermark + audio:

1. every clip is scaled/padded to the target size, fps and SAR, with silent audio
   added when the source has none
2. clips are concatenated in timeline order
3. captions (ASS), watermark (drawtext) and music (amix) are burned in
4. output is H.264 / AAC, `+faststart`, in `output/exports/`

When it finishes the modal shows an inline player, a **Download MP4** button, and the
file path. Rendering is CPU-bound: on a normal laptop a 30 s 1080p export takes roughly
30–90 s; 4K-length timelines take proportionally longer. Pick **360p (fast preview)**
to test cuts cheaply before a real export.

### 4.9 Save and resume

- Your timeline **restores automatically after a refresh** (or a crash) — clips,
  trims, captions, filters and output settings are kept in the browser session.
- **Projects** (header) saves named timelines as JSON under `output/projects/` and
  loads them on any later run. Projects are portable: copy the file between machines.

### 4.10 Auto-captions from audio

**Captions → Auto** transcribes the selected clip with Whisper and fills the segments
with real timings, trimmed to the clip's in/out range. It needs the full dependency
set once (`pip install -r requirements.txt`); without it the button reports that
Whisper is missing and manual captions keep working. Silent or music-only clips
return “No speech detected”.

---

## 5. Mobile

![Mobile layout](screenshots/07-mobile.png)

Below 980 px the layout stacks: preview on top, inspector below, timeline strips
stick to the bottom of the screen. Everything except drag-reorder (use **◀ Move /
Move ▶** instead) is reachable by touch.

---

## 6. Optional: API keys for the studio features

Copy the template and fill only what you need:

```bash
cp .env.example .env
```

| Key | Unlocks | Where to get it |
|---|---|---|
| `OPENAI_API_KEY` | script, hashtag, subtext, search-query generation | platform.openai.com → API keys |
| `HF_TOKEN` | AI image posts (FLUX.1-schnell / SD 3.5 / SDXL) | huggingface.co → Settings → Access Tokens |
| `PEXELS_API_KEY` | stock footage for text-to-video | pexels.com/api |
| `INSTAGRAM_USERNAME` + `INSTAGRAM_PASSWORD` | publishing posts/reels | your account (2FA-free login recommended) |

After editing `.env`, restart `app.py` and reload the page — the status dots in the
studio header turn green per configured service. `.env` is git-ignored; never commit it.

For those features install the full dependency set once:

```bash
.venv/bin/python -m pip install -r requirements.txt
```

(That pulls librosa, openai-whisper and MoviePy — the slow install.)

Instagram caveat: `instagrapi` caches a session in the project after the first login;
if you get repeated login challenges, delete the cached session file and log in from
the same network/VPN the account normally uses.

---

## 7. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ffmpeg` badge red, export fails | ffmpeg not on PATH | install ffmpeg, restart the terminal and `app.py` |
| `Address already in use` | port 5000 taken | `FLASK_PORT=5050 .venv/bin/python app.py`, then use that port |
| Upload rejected | file > 512 MB or unsupported extension | transcode first, or raise `MAX_CONTENT_LENGTH` in `app.py` |
| Export hangs at "Rendering…" | long timeline, low-core machine | wait; check the terminal for the ffmpeg progress lines |
| Captions missing from the MP4 | `Segments` list empty, or the toggle off | add segments, keep **Burn captions** checked |
| Non-Latin caption glyphs render as boxes | the bundled caption fonts are Latin-only | use the **Classic** preset (system font) or add a font to `assets/fonts/captions/` |
| Music bed silent | level at 0 % or the file has no audio stream | raise the slider; check the file with `ffprobe` |
| Preview black but export fine | browser cannot play that codec inline | the export is unaffected; open the result in a player |

---

## 8. File map

```
app.py                     Flask API + static serving
static/index.html          studio (generation panels)
static/editor.html         timeline editor UI
core/editor.py             probe, upload, ASS captions, filters, render
core/video.py              beat-synced reels, text-to-video
core/images.py             AI images, quote cards
core/instagram.py          posting
core/config.py             YAML config + env overrides
assets/fonts/captions/     caption typefaces (Anton, Bebas Neue, Montserrat XB, Archivo Black)
output/uploads/            uploaded source media
output/exports/            rendered MP4s
setup.sh                   one-command editor install
requirements-editor.txt    fast editor-only deps
requirements.txt           full deps incl. AI/whisper
```

Editor API, if you want to script it:

```bash
curl -F file=@clip.mp4 http://127.0.0.1:5000/api/editor/upload
curl -X POST http://127.0.0.1:5000/api/editor/export -H 'Content-Type: application/json' -d '{
  "clips": [{"src": "/media/output/uploads/clip.mp4", "in": 0, "out": 5}],
  "aspect": "9:16", "resolution": 1080, "fps": 30,
  "captions": {"enabled": true, "preset": "hormozi", "segments": [
    {"start": 0.2, "end": 2.0, "text": "YOUR HOOK GOES HERE"}
  ]}
}'
```
