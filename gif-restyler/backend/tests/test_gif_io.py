from app.gif_io import DecodedGif, decode_gif, encode_gif, fit_dimensions, resample_frames

from .conftest import build_gif


def test_decode_roundtrip(tiny_gif):
    gif = decode_gif(tiny_gif)
    assert len(gif.frames) == 6
    assert gif.durations == [80] * 6
    assert gif.loop == 0
    assert all(f.mode == "RGB" for f in gif.frames)

    reencoded = encode_gif(gif)
    again = decode_gif(reencoded)
    assert len(again.frames) == 6
    assert again.durations == [80] * 6
    assert again.frames[0].size == gif.frames[0].size


def test_decode_rejects_non_gif():
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format="PNG")
    try:
        decode_gif(buf.getvalue())
        raise AssertionError("expected ValueError")
    except ValueError:
        pass


def test_resample_preserves_total_duration():
    gif = decode_gif(build_gif(n_frames=20, duration=50))
    sampled = resample_frames(gif, 8)
    assert len(sampled.frames) == 8
    assert sum(sampled.durations) == sum(gif.durations)
    # First frame is always kept
    assert sampled.frames[0].tobytes() == gif.frames[0].tobytes()


def test_resample_noop_when_under_budget(tiny_gif):
    gif = decode_gif(tiny_gif)
    assert resample_frames(gif, 60) is gif


def test_fit_dimensions_scales_down():
    gif = decode_gif(build_gif(size=(400, 200)))
    small = fit_dimensions(gif, 100)
    assert small.frames[0].size == (100, 50)
    assert small.durations == gif.durations


def test_fit_dimensions_noop_when_small(tiny_gif):
    gif = decode_gif(tiny_gif)
    assert fit_dimensions(gif, 1024) is gif
