# GIF Restyler

Upload a GIF, describe how you want it to look — *"make it realistic"*, *"turn it into claymation"* — and an AI image model repaints it **frame by frame**. The motion, timing, and loop behavior stay exactly the same; only the style changes.

```
Upload GIF + style prompt
        |  Pillow: decode frames + per-frame delays
        v
(resample long GIFs to a frame budget, preserving total duration)
        v
For each frame:  image-editing model via OpenRouter
        |  prompt = user's style + "preserve exact composition"
        |  + previous stylized frame as a style reference
        |    (this chain keeps the animation temporally consistent)
        v
Reassemble GIF with the original delays + loop count
        v
Side-by-side compare + download
```

## Run it

You need an OpenRouter API key ([get one here](https://openrouter.ai/keys)). Styling defaults to `google/gemini-2.5-flash-image` through OpenRouter, and any OpenRouter model with image output works via `OPENROUTER_MODEL`.

```bash
cd gif-restyler/backend
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
echo "OPENROUTER_API_KEY=your-key-here" > .env
uvicorn main:app --reload
```

Then open **http://localhost:8000** — the frontend is served by the same process.

**No API key?** Try the pipeline end-to-end with the built-in mock styler (a deterministic local filter — useful for seeing the UX, not for real restyling):

```bash
echo "STYLE_PROVIDER=mock" > .env
uvicorn main:app --reload
```

## How consistency is kept

Naively styling each frame independently makes the output flicker — every frame drifts to a slightly different interpretation of the style. Two things prevent that here:

1. **Strict composition prompt** — the model is told to keep poses, positions, proportions, and framing identical, changing only rendering style/textures/lighting.
2. **Previous-frame chaining** — each request attaches the *previously stylized* frame as a reference and instructs the model to match its palette and designs exactly. Frames are therefore processed sequentially per job (multiple jobs still run in parallel).

## Configuration

Backend environment variables (`backend/.env`):

| Variable | Default | Purpose |
|---|---|---|
| `OPENROUTER_API_KEY` | _(required for real styling)_ | OpenRouter key |
| `STYLE_PROVIDER` | `openrouter` | `openrouter` or `mock` (keyless local demo) |
| `OPENROUTER_MODEL` | `google/gemini-2.5-flash-image` | Any OpenRouter model that supports image output |
| `MAX_FILE_SIZE` | `15728640` | Upload limit in bytes (15 MB) |
| `MAX_FRAMES` | `60` | Longer GIFs are evenly resampled to this many frames; total animation duration is preserved |
| `MAX_DIMENSION` | `1024` | Frames larger than this are scaled down first |
| `WORKERS` | `2` | Concurrent jobs (frames within a job are sequential by design) |
| `RETENTION_HOURS` | `24` | Job artifacts older than this are pruned at startup |
| `DATA_DIR` | `./data` | Where job artifacts are stored |

## API

- `POST /api/jobs` — multipart `gif` + `prompt`; returns the job
- `GET /api/jobs/{id}` — status: `queued | processing | done | error`, plus `frames_done / total_frames`
- `GET /api/jobs/{id}/preview.png` — latest stylized frame (live progress preview)
- `GET /api/jobs/{id}/original.gif` / `GET /api/jobs/{id}/result.gif`

## Tests

```bash
cd gif-restyler/backend
pip install -r requirements-dev.txt
pytest
```

Tests cover GIF decode/encode round-trips, frame resampling (duration-preserving), the full pipeline with the mock provider, and the upload → poll → download API flow. No API key or network needed.

## Notes

- Each frame is one image-model call, so a 60-frame GIF costs 60 generations — that's why long GIFs are resampled and there's a size cap. Both are configurable.
- GIF output is quantized to 256 colors per frame (the format's limit); photorealistic styles will look slightly dithered, as any GIF does.
- Jobs are held in memory with artifacts on disk: a server restart forgets in-flight jobs. Fine for a personal tool; swap `jobs.py` for a persistent store if you deploy it.
