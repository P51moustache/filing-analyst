"""Frame-styling providers.

A provider takes one frame (PNG bytes), the user's style prompt, and
optionally the previously stylized frame, and returns the restyled frame
as image bytes. The previous frame is passed as a style reference so the
look stays consistent across the animation.
"""

import base64
import io
import time
import zlib

import httpx
from PIL import Image, ImageOps

from .config import settings


class ProviderError(RuntimeError):
    """Raised when a provider permanently fails to style a frame."""


FRAME_PROMPT = (
    "You are restyling a single frame of an animated GIF.\n"
    "Style transformation requested by the user: {prompt}\n\n"
    "CRITICAL RULES:\n"
    "- Preserve the EXACT composition of the input frame: subject poses, positions, "
    "proportions, facial expressions, camera angle, and framing must not change. "
    "The animation's motion depends on it.\n"
    "- Change only what the style transformation requires: rendering style, textures, "
    "lighting, materials, and background treatment.\n"
    "- Keep the same aspect ratio as the input frame.\n"
    "- Output only the transformed image, no text."
)

CONSISTENCY_NOTE = (
    "\n\nThe FIRST attached image is the previous frame of this GIF, already "
    "transformed. Match its style, color palette, and character/object designs "
    "exactly so the animation stays temporally consistent. The SECOND attached "
    "image is the frame you must transform now."
)


def _png_data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


class OpenRouterProvider:
    """Styles frames via OpenRouter's chat completions API.

    Works with any OpenRouter model that supports image output
    (``modalities: ["image", "text"]``), e.g. google/gemini-2.5-flash-image.
    """

    API_URL = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(self) -> None:
        if not settings.OPENROUTER_API_KEY:
            raise ProviderError(
                "OPENROUTER_API_KEY is not set. Add it to backend/.env "
                "(or set STYLE_PROVIDER=mock for a keyless local demo)."
            )
        self._client = httpx.Client(
            timeout=httpx.Timeout(180.0, connect=15.0),
            headers={
                "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
                # Optional attribution headers recommended by OpenRouter.
                "HTTP-Referer": "https://github.com/p51moustache/filing-analyst",
                "X-Title": "GIF Restyler",
            },
        )

    def stylize(self, frame_png: bytes, prompt: str, prev_png: bytes | None) -> bytes:
        text = FRAME_PROMPT.format(prompt=prompt)
        content: list[dict] = []
        if prev_png is not None:
            text += CONSISTENCY_NOTE
            content.append(
                {"type": "image_url", "image_url": {"url": _png_data_url(prev_png)}}
            )
        content.append(
            {"type": "image_url", "image_url": {"url": _png_data_url(frame_png)}}
        )
        content.append({"type": "text", "text": text})

        body = {
            "model": settings.OPENROUTER_MODEL,
            "messages": [{"role": "user", "content": content}],
            "modalities": ["image", "text"],
        }

        last_error: Exception | None = None
        for attempt in range(settings.PROVIDER_RETRIES + 1):
            try:
                response = self._client.post(self.API_URL, json=body)
                if response.status_code == 200:
                    image = self._extract_image(response.json())
                    if image is not None:
                        return image
                    last_error = ProviderError("model response contained no image")
                elif response.status_code in (401, 403):
                    # Auth problems won't fix themselves — fail immediately.
                    raise ProviderError(
                        f"OpenRouter rejected the API key ({response.status_code}): "
                        f"{response.text[:300]}"
                    )
                else:
                    last_error = ProviderError(
                        f"OpenRouter returned {response.status_code}: {response.text[:300]}"
                    )
            except ProviderError:
                raise
            except Exception as exc:  # network errors, malformed responses
                last_error = exc
            if attempt < settings.PROVIDER_RETRIES:
                time.sleep(2**attempt)
        raise ProviderError(f"frame styling failed after retries: {last_error}")

    @staticmethod
    def _extract_image(payload: dict) -> bytes | None:
        """Pull the first generated image out of a chat completion response.

        OpenRouter returns generated images as data URLs under
        ``choices[*].message.images[*].image_url.url``.
        """
        for choice in payload.get("choices") or []:
            message = choice.get("message") or {}
            for image in message.get("images") or []:
                url = ((image.get("image_url") or {}).get("url")) or ""
                if url.startswith("data:"):
                    try:
                        return base64.b64decode(url.split(",", 1)[1])
                    except (IndexError, ValueError):
                        continue
        return None


class MockProvider:
    """Keyless provider for development and tests.

    Applies a deterministic posterize + tint derived from the prompt, so
    the full upload -> frames -> restyle -> reassemble pipeline can run
    without any API key and produces a visibly 'restyled' GIF.
    """

    def stylize(self, frame_png: bytes, prompt: str, prev_png: bytes | None) -> bytes:
        seed = zlib.crc32(prompt.encode("utf-8"))
        tint = ((seed >> 16) & 0xFF, (seed >> 8) & 0xFF, seed & 0xFF)
        with Image.open(io.BytesIO(frame_png)) as im:
            out = ImageOps.posterize(im.convert("RGB"), 3)
            overlay = Image.new("RGB", out.size, tint)
            out = Image.blend(out, overlay, 0.25)
        buf = io.BytesIO()
        out.save(buf, format="PNG")
        return buf.getvalue()


def get_provider():
    name = settings.STYLE_PROVIDER.lower()
    if name == "mock":
        return MockProvider()
    if name == "openrouter":
        return OpenRouterProvider()
    raise ProviderError(f"unknown STYLE_PROVIDER: {settings.STYLE_PROVIDER!r}")
