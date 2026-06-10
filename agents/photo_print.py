"""Photo processing pipeline — crop, enhance, dither, and print an image.

Tunable parameters are at the top of this file. Adjust them to control
how the output looks before committing to a style.
"""
from __future__ import annotations

import io

from PIL import Image, ImageEnhance
from loguru import logger

# ── Tunable parameters ────────────────────────────────────────────────────────

# Output square side in pixels.
# 576 = full 80mm printable width at 203dpi. Drop to e.g. 384 for a smaller print.
OUTPUT_PX: int = 576

# Contrast multiplier. 1.0 = unchanged, 2.0 = punchy, 3.0 = harsh.
CONTRAST: float = 1.8

# Sharpness multiplier. 1.0 = unchanged, 2.0 = crisp edges.
SHARPNESS: float = 1.4

# Dithering algorithm for 1-bit conversion.
# Image.Dither.FLOYDSTEINBERG — error diffusion, smooth gradients, photographic feel.
# Image.Dither.ORDERED        — Bayer matrix, crosshatch pattern, more "mechanical".
# Image.Dither.NONE           — hard threshold only, maximum contrast / graphic look.
DITHER: Image.Dither = Image.Dither.FLOYDSTEINBERG

# ── Processing ────────────────────────────────────────────────────────────────


def process(img_bytes: bytes) -> Image.Image:
    """Return a 1-bit PIL Image ready to send to the thermal printer."""
    img = Image.open(io.BytesIO(img_bytes)).convert('L')

    # Center-crop to square
    w, h = img.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    img = img.crop((left, top, left + side, top + side))

    img = img.resize((OUTPUT_PX, OUTPUT_PX), Image.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(CONTRAST)
    img = ImageEnhance.Sharpness(img).enhance(SHARPNESS)

    return img.convert('1', dither=DITHER)


def print_photo(img_bytes: bytes) -> bool:
    """Process img_bytes and send to the thermal printer. Returns True on success."""
    from agents.printer import print_image
    try:
        img = process(img_bytes)
    except Exception as exc:
        logger.error(f'photo_print: image processing failed: {exc}')
        return False
    return print_image(img)
