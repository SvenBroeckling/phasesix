"""Content checks and preparation of files uploaded to a table."""

import contextvars
import io
import logging
import warnings
from contextlib import contextmanager

from django.conf import settings
from django.core.files.base import ContentFile
from django.utils.translation import gettext as _
from PIL import Image, ImageOps
from PIL.ExifTags import Base

logger = logging.getLogger(__name__)

# Files saved inside ``remove_files_on_error``; None outside of it.
_saved_files = contextvars.ContextVar("table_saved_files", default=None)

IMAGE_FORMATS = {"PNG": "png", "JPEG": "jpg", "GIF": "gif", "WEBP": "webp"}
MEDIA_EXTENSIONS = {
    "video/mp4": "mp4",
    "video/webm": "webm",
    "video/ogg": "ogv",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/webm": "weba",
    "audio/mp4": "m4a",
    "audio/aac": "aac",
    "audio/flac": "flac",
}


class UploadError(Exception):
    """An upload that can't be stored; the message is shown to the GM."""


def _is_iso_media(head):
    # MP4/M4A: a box size, then the "ftyp" box type.
    return head[4:8] == b"ftyp"


def _is_matroska(head):
    # WebM is Matroska, which starts with an EBML header.
    return head.startswith(b"\x1a\x45\xdf\xa3")


def _is_ogg(head):
    return head.startswith(b"OggS")


def _is_mp3(head):
    # An ID3 tag, or an MPEG audio frame sync whose layer bits are not 00
    # (00 is AAC's ADTS).
    if head.startswith(b"ID3"):
        return True
    return (
        len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0 and head[1] & 0x06
    )


def _is_wav(head):
    return head.startswith(b"RIFF") and head[8:12] == b"WAVE"


def _is_flac(head):
    return head.startswith(b"fLaC")


def _is_aac(head):
    # ADTS frame sync with layer 00, or an ADIF header.
    if head.startswith(b"ADIF"):
        return True
    return len(head) > 1 and head[0] == 0xFF and head[1] & 0xF6 == 0xF0


MEDIA_SIGNATURES = {
    "video/mp4": _is_iso_media,
    "audio/mp4": _is_iso_media,
    "video/webm": _is_matroska,
    "audio/webm": _is_matroska,
    "video/ogg": _is_ogg,
    "audio/ogg": _is_ogg,
    "audio/mpeg": _is_mp3,
    "audio/mp3": _is_mp3,
    "audio/wav": _is_wav,
    "audio/x-wav": _is_wav,
    "audio/flac": _is_flac,
    "audio/aac": _is_aac,
}


def media_matches_type(upload, content_type):
    """Whether the first bytes of ``upload`` fit the declared media type.

    The browser's content type alone would let any bytes be stored as media.
    """
    upload.seek(0)
    head = upload.read(16)
    upload.seek(0)
    return bool(MEDIA_SIGNATURES[content_type](head))


def prepare_image(upload):
    """Check an uploaded image and return ``(extension, width, height, content)``.

    ``content`` is the upload itself, or a re-encoded file when the image had
    to be turned upright (EXIF orientation) or was larger than
    ``TABLE_MAX_IMAGE_PX`` on its longest side. Animated images are kept as
    they are. Raises ``UploadError`` for files Pillow can't read, formats
    that are not allowed and images with more than ``TABLE_MAX_IMAGE_PIXELS``
    pixels, which are refused before any pixel is decoded.
    """
    unsupported = _("Unsupported image format.")
    try:
        with warnings.catch_warnings():
            # The pixel limit below is stricter than Pillow's bomb warning.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(upload)
        image_format = image.format
        if image_format not in IMAGE_FORMATS:
            raise UploadError(unsupported)
        width, height = image.size
        if width * height > settings.TABLE_MAX_IMAGE_PIXELS:
            raise UploadError(
                _("The image has more than %(megapixels)s megapixels.")
                % {"megapixels": settings.TABLE_MAX_IMAGE_PIXELS // 1_000_000}
            )
        if getattr(image, "is_animated", False):
            upload.seek(0)
            return IMAGE_FORMATS[image_format], *image.size, upload
        orientation = image.getexif().get(Base.Orientation, 1)
        upright = orientation in (None, 1)
        limit = settings.TABLE_MAX_IMAGE_PX
        if upright and max(image.size) <= limit:
            upload.seek(0)
            return IMAGE_FORMATS[image_format], *image.size, upload
        if image_format == "JPEG":
            # Let the decoder skip detail the downscale would drop anyway.
            image.draft(image.mode, (limit, limit))
        if not upright:
            # Transposing copies the whole image, so only when needed.
            image = ImageOps.exif_transpose(image)
        if image.mode == "P":
            image = image.convert("RGBA" if "transparency" in image.info else "RGB")
        image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        options = {"JPEG": {"quality": 90}, "WEBP": {"quality": 90}}.get(
            image_format, {}
        )
        image.save(buffer, format=image_format, **options)
    except UploadError:
        raise
    except Exception as error:
        raise UploadError(unsupported) from error
    return IMAGE_FORMATS[image_format], *image.size, ContentFile(buffer.getvalue())


@contextmanager
def remove_files_on_error():
    """Delete the files ``save_file`` stored inside this block if it fails.

    Wrap it tightly around the ``transaction.atomic()`` block whose rows
    refer to the files: an exception that rolls the rows back also removes
    the files, so no file is left without its row. Nested in another one,
    a block that succeeds hands its files to the outer block, whose
    transaction may still roll their rows back.
    """
    saved = []
    outer = _saved_files.get()
    token = _saved_files.set(saved)
    try:
        yield
    except BaseException:
        for storage, name in saved:
            try:
                storage.delete(name)
            except OSError:
                logger.warning("Could not remove %s after a failed save", name)
        raise
    else:
        if outer is not None:
            outer.extend(saved)
    finally:
        _saved_files.reset(token)


def save_file(field_file, name, content, save=True):
    """Store ``content`` in ``field_file`` and remember it for a rollback.

    The file is registered before the row is saved, so a failing save of
    the row still removes it.
    """
    field_file.save(name, content, save=False)
    saved = _saved_files.get()
    if saved is not None:
        saved.append((field_file.storage, field_file.name))
    if save:
        field_file.instance.save()
