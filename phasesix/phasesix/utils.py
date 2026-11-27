"""Small helpers shared by several apps."""

import html
import os
import re
import threading
import unicodedata
from functools import lru_cache

import bleach
import markdown
from django.conf import settings
from django.contrib import messages
from django.contrib.staticfiles import finders
from django.http import HttpResponseRedirect
from django.utils.html import strip_tags
from django.utils.translation import get_language
from django_htmx.http import trigger_client_event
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


#: ``markup_html`` caches the HTML of texts up to MARKUP_CACHED_CHARACTERS in
#: a per-process LRU of MARKUP_CACHED_TEXTS entries. A plot's spine renders
#: about a hundred such texts (p99 about 6000 characters in dev), so this holds
#: two or three big spines. Worst case per entry, measured: one 4-byte
#: character (so the strings take 4 bytes per character) followed by "&",
#: which escapes to "&amp;": 32 kB text + 160 kB HTML, about 47 MB for the
#: whole cache. Ordinary prose takes 16 kB per entry, about 4 MB. Anyone who
#: writes markup can fill the cache, so keep both limits small.
MARKUP_CACHED_CHARACTERS = 8000
MARKUP_CACHED_TEXTS = 256
#: Short texts up to MARKUP_SHORT_CHARACTERS have an LRU of their own with
#: MARKUP_CACHED_SHORT_TEXTS entries: the card lists (``searchable_object_card_list``)
#: render a thousand of them per page (the foe list: 1044 texts, p99 300
#: characters), which would push everything else out of the LRU above and miss
#: on every render. Same worst case as above, scaled: 2 kB text + 10 kB HTML
#: per entry, about 49 MB; card texts take about 1 kB per entry, about 4 MB.
MARKUP_SHORT_CHARACTERS = 500
MARKUP_CACHED_SHORT_TEXTS = 4096

# Markdown and bleach parsers are not thread-safe but costly to build: one per
# thread and configuration.
_markup_tools = threading.local()


def _markdown(extensions):
    parsers = _markup_tools.__dict__.setdefault("markdown", {})
    if extensions not in parsers:
        parsers[extensions] = markdown.Markdown(extensions=list(extensions))
    return parsers[extensions].reset()


def _cleaner_key(tags, attributes, strip):
    """The configuration as a hashable value, or None for one that isn't."""
    try:
        if isinstance(attributes, dict):
            attributes = tuple(
                sorted(
                    (name, value if callable(value) else tuple(value))
                    for name, value in attributes.items()
                )
            )
        elif not callable(attributes):
            attributes = tuple(attributes)
        key = (frozenset(tags), attributes, strip)
        hash(key)
    except TypeError:
        return None
    return key


def _clean(html, tags, attributes, strip):
    key = _cleaner_key(tags, attributes, strip)
    if key is None:
        return bleach.clean(html, tags=tags, attributes=attributes, strip=strip)
    cleaners = _markup_tools.__dict__.setdefault("cleaners", {})
    if key not in cleaners:
        cleaners[key] = bleach.Cleaner(tags=tags, attributes=attributes, strip=strip)
    return cleaners[key].clean(html)


def _markup_html(value, sanitize, tags, attributes, strip, extensions):
    # Insert two line breaks after a line that starts with a > and is followed by a line that doesn't start with a >
    # Markdown doesn't handle this case well, so we need to add the line breaks manually
    value = re.sub(r"(^>.*)(\n)([^>\n])", r"\1\n\n\3", value, flags=re.MULTILINE)

    html = _markdown(tuple(extensions)).convert(value)
    if sanitize:
        html = _clean(html, tags, attributes, strip)
    return html


@lru_cache(maxsize=MARKUP_CACHED_TEXTS)
def _cached_markup_html(value, sanitize, strip, extensions):
    return _markup_html(
        value, sanitize, MARKUP_TAGS, MARKUP_ATTRIBUTES, strip, extensions
    )


@lru_cache(maxsize=MARKUP_CACHED_SHORT_TEXTS)
def _cached_short_markup_html(value, sanitize, strip, extensions):
    return _markup_html(
        value, sanitize, MARKUP_TAGS, MARKUP_ATTRIBUTES, strip, extensions
    )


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
    With the default tags and attributes, the HTML of texts up to
    ``MARKUP_CACHED_CHARACTERS`` is cached: a page shows the same texts on
    every render (a plot's spine renders about a hundred, a card list a
    thousand short ones, which have a cache of their own).
    """
    if (
        tags is MARKUP_TAGS
        and attributes is MARKUP_ATTRIBUTES
        and isinstance(extensions, tuple)
    ):
        if len(value) <= MARKUP_SHORT_CHARACTERS:
            return _cached_short_markup_html(value, sanitize, strip, extensions)
        if len(value) <= MARKUP_CACHED_CHARACTERS:
            return _cached_markup_html(value, sanitize, strip, extensions)
    return _markup_html(value, sanitize, tags, attributes, strip, extensions)


WIKI_LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")
WIKI_IMAGE_RE = re.compile(r"\{\{[^{}]*\}\}")


def translated_value(obj, field):
    """The transmeta-translated ``field`` of ``obj`` in the active language.

    With no language active (``translation.override(None)``, as the admin
    uses for its change messages) transmeta's getter fails on an empty
    English text, so this reads the default language's column then.
    """
    if get_language() is None:
        return getattr(obj, f"{field}_{settings.LANGUAGE_CODE}")
    return getattr(obj, field)


def name_sort_key(value):
    """A sort key for names, case and accents ignored: "Ärger" sorts after "Affe".

    The database's C collation puts umlauts after "z" and lower case after
    upper case.
    """
    decomposed = unicodedata.normalize("NFKD", value or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def strip_wiki_tags(value):
    """Replace wiki links with their label and drop wiki image tags.

    Plain-text consumers such as the rulebook dump cannot resolve
    ``[[slug|Label]]`` or ``{{image-slug|css}}``.
    """
    if not isinstance(value, str):
        return value
    value = WIKI_LINK_RE.sub(lambda m: m.group(2) or m.group(1), value)
    return WIKI_IMAGE_RE.sub("", value)


def plain_text(value):
    """Markdown with wiki tags as plain text, for search and other plain-text consumers.

    Wiki links become their labels, wiki images and all markup go, entities are
    decoded and whitespace is collapsed to single spaces.
    """
    if not value:
        return ""
    html_text = markup_html(strip_wiki_tags(value), strip=True)
    return " ".join(html.unescape(strip_tags(html_text)).split())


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


def archive_response(request, response, title, message, fallback_url):
    """The answer of an archive toggle: ``response`` (the swapped markup) with
    a toast of ``title`` and ``message`` (``archive-done``, see
    ``js/archive.js``) for htmx; otherwise the message on ``fallback_url``."""
    if not request.htmx:
        messages.success(request, message)
        return HttpResponseRedirect(fallback_url)
    return trigger_client_event(
        response, "archive-done", {"title": str(title), "message": str(message)}
    )
