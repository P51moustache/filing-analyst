"""Decode and re-encode animated GIFs while preserving timing.

All frames are flattened to RGB. Durations are kept per-frame in
milliseconds so the output animates exactly like the input, even when
frames are resampled to fit a frame budget.
"""

import io
from dataclasses import dataclass

from PIL import Image, ImageSequence

DEFAULT_DURATION_MS = 100  # browsers treat 0/missing delays as ~100 ms


@dataclass
class DecodedGif:
    frames: list[Image.Image]  # RGB frames, all the same size
    durations: list[int]  # per-frame delay in ms
    loop: int  # 0 = loop forever (GIF convention)


def decode_gif(data: bytes) -> DecodedGif:
    """Decode GIF bytes into flattened RGB frames plus timing metadata."""
    with Image.open(io.BytesIO(data)) as im:
        if im.format != "GIF":
            raise ValueError(f"expected a GIF, got {im.format or 'unknown format'}")
        loop = im.info.get("loop", 0)
        frames: list[Image.Image] = []
        durations: list[int] = []
        # ImageSequence handles GIF frame disposal/compositing internally.
        for frame in ImageSequence.Iterator(im):
            duration = frame.info.get("duration", DEFAULT_DURATION_MS)
            if not isinstance(duration, int) or duration <= 0:
                duration = DEFAULT_DURATION_MS
            durations.append(duration)
            frames.append(frame.convert("RGB"))
    if not frames:
        raise ValueError("GIF contains no frames")
    return DecodedGif(frames=frames, durations=durations, loop=loop)


def resample_frames(gif: DecodedGif, max_frames: int) -> DecodedGif:
    """Drop frames evenly to fit `max_frames`, preserving total duration.

    Each kept frame absorbs the delay of the dropped frames that followed
    it, so the animation plays for the same wall-clock time at the same
    points in the motion — it just has fewer in-between frames.
    """
    total = len(gif.frames)
    if total <= max_frames:
        return gif
    # Evenly spaced indices, always including frame 0.
    kept = sorted({round(i * (total - 1) / (max_frames - 1)) for i in range(max_frames)})
    frames = [gif.frames[i] for i in kept]
    durations = []
    for pos, idx in enumerate(kept):
        end = kept[pos + 1] if pos + 1 < len(kept) else total
        durations.append(sum(gif.durations[idx:end]))
    return DecodedGif(frames=frames, durations=durations, loop=gif.loop)


def fit_dimensions(gif: DecodedGif, max_dimension: int) -> DecodedGif:
    """Scale frames down so neither side exceeds `max_dimension`."""
    w, h = gif.frames[0].size
    if max(w, h) <= max_dimension:
        return gif
    scale = max_dimension / max(w, h)
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    frames = [f.resize(size, Image.LANCZOS) for f in gif.frames]
    return DecodedGif(frames=frames, durations=gif.durations, loop=gif.loop)


def encode_gif(gif: DecodedGif) -> bytes:
    """Encode RGB frames back into an animated GIF."""
    buf = io.BytesIO()
    first, rest = gif.frames[0], gif.frames[1:]
    first.save(
        buf,
        format="GIF",
        save_all=True,
        append_images=rest,
        duration=gif.durations,
        loop=gif.loop,
        disposal=2,
        optimize=False,
    )
    return buf.getvalue()
