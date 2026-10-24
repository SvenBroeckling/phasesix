"""Checking images uploaded through the LLM access (MCP tool and mirror)."""

import io
import warnings
from pathlib import PurePosixPath

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.utils.text import slugify
from PIL import Image

# Pillow format -> file extension; SVG and everything else are refused.
# MPO is the multi-picture JPEG some cameras and phones write.
IMAGE_FORMATS = {
    "JPEG": "jpg",
    "MPO": "jpg",
    "PNG": "png",
    "WEBP": "webp",
    "GIF": "gif",
}
NOT_AN_IMAGE = "The file is not a JPEG, PNG, WebP or GIF image."
TOO_LARGE = "too_large"


def too_large(size=None):
    """The ``ValidationError`` for more than ``KNOWLEDGE_MAX_IMAGE_BYTES``."""
    limit = settings.KNOWLEDGE_MAX_IMAGE_BYTES / 1024 / 1024
    found = f" ({size / 1024 / 1024:.1f} MB)" if size else ""
    return ValidationError(
        f"The image is too large{found}; the limit is {limit:g} MB.", code=TOO_LARGE
    )


def load_image(data, filename=""):
    """``data`` as a file named after ``filename`` with the detected format's suffix.

    Raises a ``ValidationError`` for more than ``KNOWLEDGE_MAX_IMAGE_BYTES``
    (code ``too_large``), for files Pillow can't verify, for formats other
    than JPEG, PNG, WebP and GIF and for more than ``TABLE_MAX_IMAGE_PIXELS``
    pixels, which are refused before any pixel is decoded.
    """
    if len(data) > settings.KNOWLEDGE_MAX_IMAGE_BYTES:
        raise too_large(len(data))
    too_many_pixels = ValidationError(
        "The image has more than "
        f"{settings.TABLE_MAX_IMAGE_PIXELS // 1_000_000} megapixels."
    )
    try:
        with warnings.catch_warnings():
            # The pixel limit below is stricter than Pillow's bomb warning.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
        image_format = image.format
        if image_format not in IMAGE_FORMATS:
            raise ValidationError(NOT_AN_IMAGE)
        width, height = image.size
        if width * height > settings.TABLE_MAX_IMAGE_PIXELS:
            raise too_many_pixels
        image.verify()
    except ValidationError:
        raise
    except Image.DecompressionBombError as error:
        raise too_many_pixels from error
    except Exception as error:
        raise ValidationError(NOT_AN_IMAGE) from error
    stem = slugify(PurePosixPath(str(filename).replace("\\", "/")).stem)[:60]
    return ContentFile(
        data, name=f"{stem.strip('-') or 'image'}.{IMAGE_FORMATS[image_format]}"
    )
