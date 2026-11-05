"""Checking images uploaded through the LLM access (MCP tool and mirror).

Also signs the single-use upload URLs of the ``image_upload_url`` and
``table_upload_url`` tools, which let an agent upload a large file with curl
without knowing its bearer token. Each tool signs with its own salt, so a URL
works only at its own endpoint.
"""

import io
import secrets
import warnings
from pathlib import PurePosixPath

from django.conf import settings
from django.core import signing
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
UPLOAD_URL_SALT = "apps.knowledge.upload-url"
TABLE_UPLOAD_URL_SALT = "apps.knowledge.table-upload-url"
UPLOAD_URL_MAX_AGE = 15 * 60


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


def sign_upload(access_token, path, options, salt=UPLOAD_URL_SALT):
    """The signed part of an upload URL for ``options`` at the doc at ``path``.

    It is bound to the access token the request authenticated with, so
    revoking that token makes the URL useless; the user's other tokens
    don't matter. A random nonce makes every URL distinct, so each
    can be used once.
    """
    return signing.dumps(
        {
            "user": access_token.user_id,
            "token": access_token.pk,
            "path": path,
            "options": options,
            "nonce": secrets.token_urlsafe(8),
        },
        salt=salt,
        compress=True,
    )


def unsign_upload(signed, salt=UPLOAD_URL_SALT):
    """The payload of ``sign_upload`` with the same ``salt``.

    Raises ``signing.SignatureExpired`` after ``UPLOAD_URL_MAX_AGE`` seconds
    and ``signing.BadSignature`` for anything not signed by ``sign_upload``.
    """
    return signing.loads(signed, salt=salt, max_age=UPLOAD_URL_MAX_AGE)
