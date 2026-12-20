# Content Automation Suite

**Cross-platform Electron + Flask video automation desktop app using MoviePy, Librosa beat-sync.**

One desktop control panel for the whole short-form content pipeline: generate a
script, voice it with edge-tts, cut images on the music's detected beats, render
with MoviePy, add Whisper-timed captions, and optionally publish straight to
Instagram.

## Features

- **Timeline editor** — upload your own clips, trim, drag-reorder, burn
  capish-style word-karaoke captions (7 presets), colour filters, watermark and a
  music bed, then export one MP4. Needs **only Python + ffmpeg** — no API keys.
  Full walkthrough: **[GUIDE.md](GUIDE.md)**.
- **Beat-synced reels** — Librosa BPM/beat detection drives image cuts
  (`beats_per_image`), with fades, subtle zoom, mixed narration + music, and a
  watermark. Falls back to slow cross-fades when no music is available.
- **AI image posts** — HuggingFace InferenceClient rotating FLUX.1-schnell /
  Stable Diffusion 3.5 / SDXL models, or offline Pillow quote cards.
- **Text-to-video** — script → edge-tts → Whisper timed captions → GPT-generated
  visual search queries → Pexels stock footage → MoviePy render.
- **Hashtags & captions** — topic-aware hashtag sets and short subtext.
- **Instagram posting** — instagrapi wrapper with cached login sessions
  (photo / reel / carousel).
- **YAML-driven config** — voices, topic→style mappings, reel geometry, model
  lists, fonts, and paths all live in `config.yaml`.
- **Desktop wrapper** — Electron starts the Flask backend, waits for
  `/api/health`, and loads the control panel (Windows / macOS / Linux).

## Architecture

```
Electron (electron/main.js)
   └── spawns python app.py, loads http://127.0.0.1:5000
Flask (app.py) ── JSON API + static/index.html control panel
   └── core/
       ├── config.py      YAML config + env overrides
       ├── generators.py  scripts / hashtags / subtext / search queries (OpenAI)
       ├── audio.py       edge-tts voices + prosody, trim/loop (pydub)
       ├── beats.py       librosa BPM + beat times → image-cut intervals
       ├── images.py      HF FLUX/SD generation, Picsum fetch, filters, quote cards
       ├── video.py       MoviePy reel + text-to-video render, Whisper captions, Pexels
       └── instagram.py   instagrapi login/session cache + uploads
```

## Setup

### Fast path — timeline editor only (no keys, no AI deps)

```bash
bash setup.sh        # venv + requirements-editor.txt + .env from template
.venv/bin/python app.py
```

Open <http://127.0.0.1:5000/editor>. Full walkthrough: [GUIDE.md](GUIDE.md).

### Full path — AI generation + publishing

### 1. Backend

```bash
pip install -r requirements.txt
cp config.yaml.example config.yaml   # edit topics, voices, paths
cp .env.example .env                 # fill in your keys
python app.py                        # control panel at http://127.0.0.1:5000
```

FFmpeg is required by MoviePy/pydub (e.g. `apt install ffmpeg`,
`brew install ffmpeg`, or the bundled imageio-ffmpeg). For caption rendering,
ImageMagick may be needed by MoviePy's `TextClip`.

### 2. Desktop app (Electron)

```bash
npm install
npm start
```

Electron launches the Flask backend automatically and opens the desktop
window. `PYTHON_BIN` can override the Python executable; `FLASK_HOST` /
`FLASK_PORT` override the backend address.

### Environment variables (`.env`)

| Variable | Used for |
| --- | --- |
| `INSTAGRAM_USERNAME` / `INSTAGRAM_PASSWORD` | Instagram login (instagrapi) |
| `HF_TOKEN` | HuggingFace FLUX / SD image generation |
| `OPENAI_API_KEY` | Script, hashtag, caption, search-query generation |
| `PEXELS_API_KEY` | Background stock footage for text-to-video |

Everything except Instagram posting degrades gracefully without keys
(template scripts/tags, quote-card mode, reels from local images). Drop
`.mp3`/`.wav` tracks into `assets/music/` for beat-synced reels, or pass a
`music_path` per request.

## API

### Editor endpoints

| Endpoint | Body | Returns |
|---|---|---|
| `GET /api/editor/presets` | — | caption presets, filter presets, aspects, fonts |
| `POST /api/editor/upload` | multipart `file` | `{path, media_url, type, duration, width, height, has_audio}` |
| `POST /api/editor/transcribe` | `{src, model?}` | word/segment captions via Whisper (optional) |
| `POST /api/editor/export` | job (clips, aspect, resolution, fps, filter, captions, watermark, music) | `{path, media_url, duration, width, height}` |
| `POST /api/editor/export/async` | same job | `{job_id}` — render in a worker thread |
| `GET /api/editor/export/status/<id>` | — | `{status, phase, progress, result?, error?}` |
| `GET /api/editor/projects` | — | saved timelines under `output/projects/` |
| `POST /api/editor/project` | `{name, state}` | writes `<name>.json` |
| `GET /api/editor/project/<name>` | — | `{name, saved_at, state}` |

`GET /media/<path>` serves anything under the project root for preview/download.

### `GET /api/health`
Liveness plus which credentials are configured.

### `POST /api/reel`
```json
{"topic": "human psychology", "text": "optional script", "music_path": "optional.mp3", "image_paths": ["optional.jpg"], "publish": false}
```
→ `{"ok": true, "path": "output/reels/reel_….mp4", "script": "…", "bpm": 92.0, "beats": 74, "duration": 38.2}`

### `POST /api/image-post`
```json
{"topic": "motivation", "mode": "ai", "prompt": "optional", "count": 1, "publish": false}
```
`mode`: `ai` (HF FLUX/SD, needs `HF_TOKEN`) or `quote` (offline Pillow card).
→ `{"ok": true, "mode": "ai", "path": "output/images/ai_….png", "text": "…"}`

### `POST /api/video`
```json
{"topic": "shocking facts about the ocean", "script": "optional", "publish": false}
```
→ `{"ok": true, "path": "output/videos/video_….mp4", "script": "…", "captions": 24}`

### `POST /api/hashtags`
```json
{"topic": "self improvement", "content": "optional post text"}
```
→ `{"ok": true, "hashtags": "#selfimprovement, #…", "tags": ["#…"], "subtext": "…"}`

Set `"publish": true` on reel/image/video requests to upload to Instagram with
an auto-generated caption (requires Instagram credentials). Errors return
`{"ok": false, "error": "…"}` with HTTP 400.

## Tests

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

13 browser-free tests cover ASS caption construction (karaoke `\kf`, escaping, BGR
colours), the filter chain, target sizes, project save/load, and one real 360p render
that asserts captions actually burned into the frame.

## Notes

- MoviePy is pinned to the 1.x API (`moviepy==1.0.3`).
- Whisper captions prefer `whisper-timestamped` (word-level) and fall back to
  `openai-whisper` segments.
- Sessions, generated media, and secrets are gitignored — never commit `.env`,
  `cookies.txt`, or session JSON files.
