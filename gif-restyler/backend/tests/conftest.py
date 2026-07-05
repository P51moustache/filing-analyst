import io
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def build_gif(n_frames: int = 6, size: tuple[int, int] = (48, 32), duration: int = 80) -> bytes:
    """Build a small animated GIF with a moving square, in memory."""
    frames = []
    for i in range(n_frames):
        im = Image.new("RGB", size, (20, 24, 40))
        x = int(i * (size[0] - 8) / max(1, n_frames - 1))
        for dx in range(8):
            for dy in range(8):
                im.putpixel((x + dx, 12 + dy), (240, 90, 40))
        frames.append(im)
    buf = io.BytesIO()
    frames[0].save(
        buf, format="GIF", save_all=True, append_images=frames[1:],
        duration=duration, loop=0, disposal=2,
    )
    return buf.getvalue()


@pytest.fixture
def tiny_gif() -> bytes:
    return build_gif()
