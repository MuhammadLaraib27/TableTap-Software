import asyncio
import secrets
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import settings
from app.core.errors import AppException

ALLOWED = {"image/jpeg", "image/png", "image/webp"}
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


def _bad(msg: str) -> AppException:
    return AppException(422, "VALIDATION_ERROR", "Invalid image", {"fields": [{"field": "file", "message": msg}]})


def save_image(file_bytes: bytes) -> str:
    """Validate by *content* (not the client's header), fix phone-photo rotation, resize,
    re-encode to WebP. Returns the relative URL '/media/<name>'."""
    try:
        img = Image.open(BytesIO(file_bytes))
        fmt = img.format
        if fmt not in ALLOWED_FORMATS:
            raise _bad("jpeg/png/webp only")
        if img.width * img.height > settings.MAX_IMAGE_PIXELS:
            raise _bad("image dimensions too large")
        img.load()
    except AppException:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise _bad("not a valid image")

    img = ImageOps.exif_transpose(img)  # phone photos store rotation in EXIF, which we strip
    if img.width > 800:
        img = img.resize((800, int(img.height * 800 / img.width)), Image.Resampling.LANCZOS)
    if img.mode not in ("RGB", "RGBA"):
        has_alpha = "A" in img.getbands() or "transparency" in img.info
        img = img.convert("RGBA" if has_alpha else "RGB")
    media = Path(settings.MEDIA_DIR); media.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(16)}.webp"
    img.save(media / name, "WEBP", quality=85)
    return f"/media/{name}"


async def save_image_async(file_bytes: bytes) -> str:
    return await asyncio.to_thread(save_image, file_bytes)
