import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "STYLE_PROVIDER", "mock")

    import main

    return TestClient(main.app)


def _wait_for_done(client, job_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["state"] in ("done", "error"):
            return job
        time.sleep(0.1)
    raise TimeoutError("job did not finish in time")


def test_full_flow(client, tiny_gif):
    res = client.post(
        "/api/jobs",
        files={"gif": ("dance.gif", tiny_gif, "image/gif")},
        data={"prompt": "make it a watercolor painting"},
    )
    assert res.status_code == 200, res.text
    job_id = res.json()["id"]

    job = _wait_for_done(client, job_id)
    assert job["state"] == "done", job["error"]
    assert job["frames_done"] == job["total_frames"] == 6

    result = client.get(f"/api/jobs/{job_id}/result.gif")
    assert result.status_code == 200
    assert result.headers["content-type"] == "image/gif"
    assert result.content[:6] in (b"GIF87a", b"GIF89a")

    original = client.get(f"/api/jobs/{job_id}/original.gif")
    assert original.status_code == 200

    preview = client.get(f"/api/jobs/{job_id}/preview.png")
    assert preview.status_code == 200


def test_rejects_empty_prompt(client, tiny_gif):
    res = client.post(
        "/api/jobs",
        files={"gif": ("x.gif", tiny_gif, "image/gif")},
        data={"prompt": "   "},
    )
    assert res.status_code == 422


def test_rejects_non_gif(client):
    res = client.post(
        "/api/jobs",
        files={"gif": ("x.gif", b"not a gif at all", "image/gif")},
        data={"prompt": "realistic"},
    )
    assert res.status_code == 422


def test_unknown_job_is_404(client):
    assert client.get("/api/jobs/nope").status_code == 404
    assert client.get("/api/jobs/nope/result.gif").status_code == 404


def test_result_not_ready_is_404(client, tiny_gif, monkeypatch):
    # Slow the provider so we can observe the in-flight state.
    import main
    from app.providers import MockProvider

    class SlowMock(MockProvider):
        def stylize(self, frame_png, prompt, prev_png):
            time.sleep(0.2)
            return super().stylize(frame_png, prompt, prev_png)

    monkeypatch.setattr(main, "get_provider", lambda: SlowMock())
    res = client.post(
        "/api/jobs",
        files={"gif": ("x.gif", tiny_gif, "image/gif")},
        data={"prompt": "realistic"},
    )
    job_id = res.json()["id"]
    assert client.get(f"/api/jobs/{job_id}/result.gif").status_code == 404
    _wait_for_done(client, job_id)  # let the worker finish before teardown
