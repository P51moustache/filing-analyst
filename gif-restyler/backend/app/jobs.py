"""In-memory job store backed by on-disk artifacts.

Each job gets a directory under DATA_DIR containing the original GIF,
per-frame preview PNGs (written as they finish, for the live preview),
and the final result GIF. Job metadata lives in memory; artifacts of old
jobs are pruned at startup.
"""

import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .config import settings


@dataclass
class Job:
    id: str
    prompt: str
    state: str = "queued"  # queued | processing | done | error
    total_frames: int = 0
    frames_done: int = 0
    error: str | None = None
    created_at: float = field(default_factory=time.time)

    @property
    def dir(self) -> Path:
        return settings.DATA_DIR / self.id

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "state": self.state,
            "prompt": self.prompt,
            "total_frames": self.total_frames,
            "frames_done": self.frames_done,
            "error": self.error,
        }


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=settings.WORKERS)
        settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self._prune_old_artifacts()

    def create(self, prompt: str) -> Job:
        job = Job(id=uuid.uuid4().hex, prompt=prompt)
        job.dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def submit(self, fn, *args) -> None:
        self._executor.submit(fn, *args)

    def _prune_old_artifacts(self) -> None:
        cutoff = time.time() - settings.RETENTION_HOURS * 3600
        for path in settings.DATA_DIR.iterdir():
            if path.is_dir() and path.stat().st_mtime < cutoff:
                shutil.rmtree(path, ignore_errors=True)
