"""GIF Restyler — upload a GIF, describe a style, get it repainted frame by frame."""

import logging
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.gif_io import decode_gif
from app.jobs import JobStore
from app.pipeline import run_job
from app.providers import ProviderError, get_provider

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="GIF Restyler")
store = JobStore()

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@app.post("/api/jobs")
async def create_job(gif: UploadFile = File(...), prompt: str = Form(...)):
    prompt = prompt.strip()
    if not prompt:
        raise HTTPException(status_code=422, detail="A style prompt is required.")
    if len(prompt) > 2000:
        raise HTTPException(status_code=422, detail="Style prompt is too long (max 2000 chars).")

    data = await gif.read()
    if len(data) > settings.MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.MAX_FILE_SIZE // (1024 * 1024)} MB limit.",
        )
    try:
        decoded = decode_gif(data)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Not a valid GIF: {exc}") from exc

    # Fail fast on misconfiguration (e.g. missing API key) instead of
    # accepting a job that is doomed to error out.
    try:
        provider = get_provider()
    except ProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    job = store.create(prompt)
    (job.dir / "original.gif").write_bytes(data)
    job.total_frames = min(len(decoded.frames), settings.MAX_FRAMES)
    store.submit(run_job, job, provider)
    return job.to_dict()


@app.get("/api/jobs/{job_id}")
async def job_status(job_id: str):
    job = store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job.to_dict()


def _job_file(job_id: str, filename: str, media_type: str) -> FileResponse:
    job = store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    path = job.dir / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"{filename} not available yet.")
    return FileResponse(path, media_type=media_type)


@app.get("/api/jobs/{job_id}/original.gif")
async def job_original(job_id: str):
    return _job_file(job_id, "original.gif", "image/gif")


@app.get("/api/jobs/{job_id}/preview.png")
async def job_preview(job_id: str):
    """Latest stylized frame — lets the UI show frames as they finish."""
    return _job_file(job_id, "preview.png", "image/png")


@app.get("/api/jobs/{job_id}/result.gif")
async def job_result(job_id: str):
    return _job_file(job_id, "result.gif", "image/gif")


# Serve the static frontend at / (registered last so /api keeps priority).
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
