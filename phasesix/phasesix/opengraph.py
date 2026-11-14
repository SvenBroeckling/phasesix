"""Share previews (OpenGraph): a page's summary text and image.

Pages build an ``OpenGraph`` in Python and hand its fields to
``shared/opengraph.html``, which makes ``image`` absolute on the brand domain.
The text is always what players may read; callers pick the sources.
"""

import logging
import re
from dataclasses import dataclass

from django.utils.text import Truncator
from sorl.thumbnail import get_thumbnail

from phasesix.utils import plain_text

logger = logging.getLogger(__name__)

# The size share previews show (Facebook, Mastodon, Discord, ...).
IMAGE_GEOMETRY = "1200x630"
DESCRIPTION_CHARACTERS = 200
HEADING_LINE = re.compile(r"^\s*#")


@dataclass(frozen=True)
class OpenGraph:
    description: str = ""
    # A thumbnail URL, relative or absolute; None: the brand's default image.
    image: str | None = None
    image_alt: str = ""


def summary(text, limit=DESCRIPTION_CHARACTERS):
    """The first paragraph of the Markdown ``text`` that holds more than
    headings, as plain text (wiki links become their labels), cut at a word
    within ``limit`` characters; "" when there is none."""
    for block in re.split(r"\n\s*\n", text or ""):
        lines = [line for line in block.splitlines() if not HEADING_LINE.match(line)]
        plain = plain_text("\n".join(lines))
        if plain:
            return Truncator(plain).chars(limit)
    return ""


def image_url(obj, field_name="image"):
    """The share-sized thumbnail of ``obj``'s image ``field_name`` (cropped at
    its focal point if it has one), or None without one or if it can't be read."""
    image = getattr(obj, field_name, None)
    if not image:
        return None
    crop = "center"
    if hasattr(obj, "get_image_crop"):
        crop = obj.get_image_crop(crop, field_name)
    try:
        return get_thumbnail(image, IMAGE_GEOMETRY, crop=crop, quality=90).url or None
    except (OSError, ValueError):
        logger.warning("No share image for %s %s", type(obj).__name__, obj.pk)
        return None


def first_image(candidates):
    """``(url, alt)`` of the first ``(object, field_name, alt)`` with a usable
    image, else ``(None, "")``."""
    for obj, field_name, alt in candidates:
        url = image_url(obj, field_name)
        if url:
            return url, str(alt)
    return None, ""
