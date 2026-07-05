import base64
import io

import httpx
import pytest
from PIL import Image

from app.providers import OpenRouterProvider, ProviderError


def _fake_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 50, 50)).save(buf, format="PNG")
    return buf.getvalue()


def _completion_with_image(png: bytes) -> dict:
    data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    return {
        "choices": [
            {"message": {"content": "", "images": [{"type": "image_url", "image_url": {"url": data_url}}]}}
        ]
    }


@pytest.fixture
def provider(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(settings, "PROVIDER_RETRIES", 1)
    return OpenRouterProvider()


def _mount(provider, handler):
    """Replace the provider's HTTP client with one served by `handler`."""
    provider._client = httpx.Client(
        transport=httpx.MockTransport(handler),
        headers={"Authorization": "Bearer test-key"},
    )


def test_requires_api_key(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
    with pytest.raises(ProviderError, match="OPENROUTER_API_KEY"):
        OpenRouterProvider()


def test_stylize_parses_data_url_image(provider):
    png = _fake_png()
    requests_seen = []

    def handler(request):
        requests_seen.append(request)
        return httpx.Response(200, json=_completion_with_image(png))

    _mount(provider, handler)
    result = provider.stylize(png, "make it realistic", None)
    assert result == png

    import json

    body = json.loads(requests_seen[0].content)
    assert body["modalities"] == ["image", "text"]
    content = body["messages"][0]["content"]
    # No previous frame: exactly one image + the instruction text.
    assert [part["type"] for part in content] == ["image_url", "text"]
    assert "previous frame" not in content[-1]["text"]


def test_stylize_chains_previous_frame(provider):
    png = _fake_png()
    requests_seen = []

    def handler(request):
        requests_seen.append(request)
        return httpx.Response(200, json=_completion_with_image(png))

    _mount(provider, handler)
    provider.stylize(png, "make it realistic", prev_png=png)

    import json

    content = json.loads(requests_seen[0].content)["messages"][0]["content"]
    assert [part["type"] for part in content] == ["image_url", "image_url", "text"]
    assert "previous frame" in content[-1]["text"]


def test_retries_then_fails_on_server_errors(provider, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500, text="boom")

    _mount(provider, handler)
    with pytest.raises(ProviderError, match="500"):
        provider.stylize(_fake_png(), "x", None)
    assert len(calls) == 2  # initial + 1 retry (PROVIDER_RETRIES=1)


def test_auth_error_fails_immediately(provider):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(401, text="bad key")

    _mount(provider, handler)
    with pytest.raises(ProviderError, match="rejected the API key"):
        provider.stylize(_fake_png(), "x", None)
    assert len(calls) == 1


def test_missing_key_returns_503_from_api(tmp_path, monkeypatch, tiny_gif):
    from app.config import settings

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "STYLE_PROVIDER", "openrouter")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")

    from fastapi.testclient import TestClient

    import main

    client = TestClient(main.app)
    res = client.post(
        "/api/jobs",
        files={"gif": ("x.gif", tiny_gif, "image/gif")},
        data={"prompt": "realistic"},
    )
    assert res.status_code == 503
    assert "OPENROUTER_API_KEY" in res.json()["detail"]
