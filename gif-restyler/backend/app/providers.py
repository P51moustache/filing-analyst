"""Frame-styling providers.

A provider takes one frame (PNG bytes), the user's style prompt, and
optionally the previously stylized frame, and returns the restyled frame
as image bytes. The previous frame is passed as a style reference so the
look stays consistent across the animation.
"""

import io
import time
import zlib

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


class GeminiProvider:
    """Styles frames with Google's Gemini image-editing model."""

    def __init__(self) -> None:
        if not settings.GEMINI_API_KEY:
            raise ProviderError(
                "GEMINI_API_KEY is not set. Add it to backend/.env "
                "(or set STYLE_PROVIDER=mock for a keyless local demo)."
            )
        from google import genai  # imported lazily so tests don't need the SDK

        self._genai = genai
        self._client = genai.Client(api_key=settings.GEMINI_API_KEY)

    def stylize(self, frame_png: bytes, prompt: str, prev_png: bytes | None) -> bytes:
        from google.genai import types

        text = FRAME_PROMPT.format(prompt=prompt)
        parts: list = []
        if prev_png is not None:
            text += CONSISTENCY_NOTE
            parts.append(types.Part.from_bytes(data=prev_png, mime_type="image/png"))
        parts.append(types.Part.from_bytes(data=frame_png, mime_type="image/png"))
        parts.append(text)

        last_error: Exception | None = None
        for attempt in range(settings.PROVIDER_RETRIES + 1):
            try:
                response = self._client.models.generate_content(
                    model=settings.GEMINI_MODEL, contents=parts
                )
                image = self._extract_image(response)
                if image is not None:
                    return image
                last_error = ProviderError("model response contained no image")
            except Exception as exc:  # network, quota, safety blocks
                last_error = exc
            if attempt < settings.PROVIDER_RETRIES:
                time.sleep(2**attempt)
        raise ProviderError(f"frame styling failed after retries: {last_error}")

    @staticmethod
    def _extract_image(response) -> bytes | None:
        for candidate in response.candidates or []:
            if candidate.content is None:
                continue
            for part in candidate.content.parts or []:
                inline = getattr(part, "inline_data", None)
                if inline is not None and inline.data:
                    return inline.data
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
    if name == "gemini":
        return GeminiProvider()
    raise ProviderError(f"unknown STYLE_PROVIDER: {settings.STYLE_PROVIDER!r}")
