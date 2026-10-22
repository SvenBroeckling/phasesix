"""Small helpers shared by several apps."""

import os
import re

import bleach
import markdown
from django.conf import settings
from django.contrib.staticfiles import finders
from PIL import Image


def websocket_url(request, path):
    """``path`` as a websocket URL on the host and scheme the page came from.

    The site runs on several domains (one per world brand); a socket on another
    host would be cross-site, and the browser would not send the session cookie.
    """
    scheme = "wss" if request.is_secure() else "ws"
    return f"{scheme}://{request.get_host()}{path}"


def strip_newlines(value):
    if value is not None:
        return value.replace("\n", "").replace("\r", "")
    return value


MARKUP_TAGS = frozenset(
    {
        "a",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "abbr",
        "acronym",
        "b",
        "br",
        "blockquote",
        "code",
        "em",
        "i",
        "img",
        "li",
        "ol",
        "strong",
        "ul",
        "p",
        "pre",
        "table",
        "thead",
        "tbody",
        "th",
        "td",
        "tr",
    }
)
MARKUP_ATTRIBUTES = {"a": ["href", "title"], "img": ["src", "alt"]}


def markup_html(
    value,
    sanitize=True,
    tags=MARKUP_TAGS,
    attributes=MARKUP_ATTRIBUTES,
    strip=False,
    extensions=("tables",),
):
    """Markdown ``value`` as HTML, reduced to ``tags`` and ``attributes`` when sanitized.

    Without ``strip``, other tags stay visible as escaped text; with it, they go.
    """
    # Insert two line breaks after a line that starts with a > and is followed by a line that doesn't start with a >
    # Markdown doesn't handle this case well, so we need to add the line breaks manually
    value = re.sub(r"(^>.*)(\n)([^>\n])", r"\1\n\n\3", value, flags=re.MULTILINE)

    html = markdown.markdown(value, extensions=list(extensions))
    if sanitize:
        html = bleach.clean(html, tags=tags, attributes=attributes, strip=strip)
    return html


WIKI_LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")
WIKI_IMAGE_RE = re.compile(r"\{\{[^{}]*\}\}")


def strip_wiki_tags(value):
    """Replace wiki links with their label and drop wiki image tags.

    Plain-text consumers such as the rulebook dump cannot resolve
    ``[[slug|Label]]`` or ``{{image-slug|css}}``.
    """
    if not isinstance(value, str):
        return value
    value = WIKI_LINK_RE.sub(lambda m: m.group(2) or m.group(1), value)
    return WIKI_IMAGE_RE.sub("", value)


def static_thumbnail(image_file, geometry_string, crop="center", quality=99):
    """
    Create a thumbnail of an image using Pillow library.

    Parameters:
    - image_file (str): Path to the input image file.
    - geometry_string (str): Desired size and geometry for the thumbnail (e.g., '300x200').
    - crop (str): Crop method, default is 'center'.
    - quality (int): JPEG quality, default is 99.

    Returns:
    - Image object: The created thumbnail image.
    """

    if "x" not in geometry_string:
        geometry_string = f"{geometry_string}x{geometry_string}"

    path = os.path.join(settings.MEDIA_ROOT, "static_thumbnails")
    os.makedirs(path, exist_ok=True)
    target_file_parts = os.path.basename(image_file).split(".")
    target_file_parts.insert(-1, geometry_string)
    target_file_name = ".".join(target_file_parts)
    target_path = os.path.join(path, target_file_name)
    target_url = f"{settings.MEDIA_URL}/static_thumbnails/{target_file_name}"

    if os.path.exists(target_path):
        return target_url

    with Image.open(finders.find(image_file)) as img:
        width, height = map(int, geometry_string.split("x"))
        aspect_ratio = img.width / img.height

        if aspect_ratio > width / height:
            new_width = width
            new_height = int(width / aspect_ratio)
        else:
            new_height = height
            new_width = int(height * aspect_ratio)

        img = img.resize((new_width, new_height), Image.Resampling.BICUBIC)

        if crop == "center":
            left = (new_width - width) // 2
            top = (new_height - height) // 2
            right = (new_width + width) // 2
            bottom = (new_height + height) // 2
            img = img.crop((left, top, right, bottom))
        elif crop == "top-left":
            img = img.crop((0, 0, width, height))

        img = img.convert("RGB")
        img.save(target_path, format="JPEG", quality=quality)
        return target_url
