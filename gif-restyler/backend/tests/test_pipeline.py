from app.gif_io import decode_gif
from app.jobs import Job
from app.pipeline import run_job
from app.providers import MockProvider


def test_run_job_end_to_end(tmp_path, monkeypatch, tiny_gif):
    from app.config import settings

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)

    job = Job(id="testjob", prompt="make it look realistic")
    job.dir.mkdir(parents=True)
    (job.dir / "original.gif").write_bytes(tiny_gif)

    run_job(job, MockProvider())

    assert job.state == "done", job.error
    assert job.frames_done == job.total_frames == 6
    assert (job.dir / "preview.png").exists()

    result = decode_gif((job.dir / "result.gif").read_bytes())
    original = decode_gif(tiny_gif)
    # Same frame count, timing, size and loop — only pixels change.
    assert len(result.frames) == len(original.frames)
    assert result.durations == original.durations
    assert result.loop == original.loop
    assert result.frames[0].size == original.frames[0].size
    # And pixels did change (the mock provider tints + posterizes).
    assert result.frames[0].tobytes() != original.frames[0].tobytes()


def test_run_job_records_provider_failure(tmp_path, monkeypatch, tiny_gif):
    from app.config import settings

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)

    class ExplodingProvider:
        def stylize(self, frame_png, prompt, prev_png):
            raise RuntimeError("quota exceeded")

    job = Job(id="failjob", prompt="anything")
    job.dir.mkdir(parents=True)
    (job.dir / "original.gif").write_bytes(tiny_gif)

    run_job(job, ExplodingProvider())

    assert job.state == "error"
    assert "quota exceeded" in job.error


def test_mock_provider_is_deterministic(tiny_gif):
    import io

    from PIL import Image

    provider = MockProvider()
    gif = decode_gif(tiny_gif)
    buf = io.BytesIO()
    gif.frames[0].save(buf, format="PNG")
    a = provider.stylize(buf.getvalue(), "realistic", None)
    b = provider.stylize(buf.getvalue(), "realistic", None)
    assert a == b
    out = Image.open(io.BytesIO(a))
    assert out.size == gif.frames[0].size
