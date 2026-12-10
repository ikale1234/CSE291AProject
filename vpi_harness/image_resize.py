"""Screenshot downscaling for the context-budget experiment (run_eval.py --image-size, readability_probe.py).

Qwen3-VL turns every 32x32-pixel block into one visual token (16-pixel patches, merged 2x2), so the token count of a
screenshot depends only on its pixel size: 1280x800 is 1,000 tokens, 640x384 is 240, 352x224 is 77. The processor
rounds each side to a multiple of 32 and scales up anything under 65,536 pixels, so sizes that are multiples of 32
with at least 65,536 pixels reach the model exactly as sent.

Both scripts use `resize_png`, so the evaluation and the readability probe see identical images: Lanczos resampling
(a standard choice for downscaling text), saved as lossless PNG, so resolution is the only thing that changes.
"""

import io
import warnings

from PIL import Image

PATCH = 32  # pixels per visual token side (patch 16 x merge 2)
MIN_PIXELS = 65_536  # the processor scales smaller images up


def parse_size(text: str | None) -> tuple[int, int] | None:
    """'640x384' -> (640, 384); None or '' -> None (keep the original size)."""
    if not text:
        return None
    width, height = (int(part) for part in text.lower().split("x"))
    if width % PATCH or height % PATCH:
        warnings.warn(f"{text}: not a multiple of {PATCH}; Qwen3-VL's processor will resize it again", stacklevel=2)
    if width * height < MIN_PIXELS:
        warnings.warn(f"{text}: under {MIN_PIXELS} pixels; Qwen3-VL's processor will scale it up", stacklevel=2)
    return width, height


def visual_tokens(size: tuple[int, int]) -> int:
    """Visual tokens for an image of `size` (width, height) that is a multiple of 32 with enough pixels."""
    return (size[0] // PATCH) * (size[1] // PATCH)


def resize_png(data: bytes, size: tuple[int, int] | None) -> bytes:
    """The image resized to `size` (width, height), or the original bytes if `size` is None or already the size."""
    if size is None:
        return data
    with Image.open(io.BytesIO(data)) as image:
        if image.size == size:
            return data
        resized = image.convert("RGB").resize(size, Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    resized.save(buffer, format="PNG")
    return buffer.getvalue()
