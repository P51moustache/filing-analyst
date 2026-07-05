"""The frame-by-frame restyling pipeline.

Frames are processed sequentially because each request includes the
previously stylized frame as a style reference — that chain is what keeps
the output temporally consistent instead of flickering between styles.
"""

import io
import logging

from PIL import Image

from .config import settings
from .gif_io import DecodedGif, decode_gif, encode_gif, fit_dimensions, resample_frames
from .jobs import Job

logger = logging.getLogger("gif-restyler")


def _to_png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _to_frame(data: bytes, size: tuple[int, int]) -> Image.Image:
    image = Image.open(io.BytesIO(data)).convert("RGB")
    # Models may return a different resolution; snap back so the GIF is
    # dimensionally identical frame to frame.
    if image.size != size:
        image = image.resize(size, Image.LANCZOS)
    return image


def prepare_gif(data: bytes) -> DecodedGif:
    gif = decode_gif(data)
    gif = resample_frames(gif, settings.MAX_FRAMES)
    gif = fit_dimensions(gif, settings.MAX_DIMENSION)
    return gif


def run_job(job: Job, provider) -> None:
    """Executed on a worker thread. Reads original.gif, writes result.gif."""
    try:
        job.state = "processing"
        gif = prepare_gif((job.dir / "original.gif").read_bytes())
        job.total_frames = len(gif.frames)
        size = gif.frames[0].size

        styled: list[Image.Image] = []
        prev_png: bytes | None = None
        for index, frame in enumerate(gif.frames):
            result_bytes = provider.stylize(_to_png(frame), job.prompt, prev_png)
            styled_frame = _to_frame(result_bytes, size)
            styled.append(styled_frame)
            prev_png = _to_png(styled_frame)
            (job.dir / "preview.png").write_bytes(prev_png)
            job.frames_done = index + 1

        result = DecodedGif(frames=styled, durations=gif.durations, loop=gif.loop)
        (job.dir / "result.gif").write_bytes(encode_gif(result))
        job.state = "done"
    except Exception as exc:
        logger.exception("job %s failed", job.id)
        job.error = str(exc)
        job.state = "error"
