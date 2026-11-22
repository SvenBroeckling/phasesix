import html
import re
from functools import lru_cache
from pathlib import Path

from django.contrib.staticfiles import finders
from django.template import Context, Library, Template
from django.template.loader import render_to_string
from django.utils.html import strip_tags
from django.utils.safestring import mark_safe

from apps.rulebook.appendixes import get_appendix_class
from apps.rulebook.font_utils import get_accumulated_fonts_css
from apps.rulebook.models import WorldBook, heading_anchor
from apps.worlds.models import World

register = Library()


@register.simple_tag
def create_toc_entries(bookmark_tree, indent=0):
    for i, (label, (page, _, _), children, status) in enumerate(bookmark_tree, 1):
        is_appendix = label.startswith("Appendix") or label.startswith("Anhang")
        yield {
            "id": f"toc-{i}",
            "label": label.lstrip("0123456789."),
            "page": page + 1,
            "status": status,
            "indent": indent,
        }
        if children and not is_appendix:
            yield from create_toc_entries(children, indent + 3)


@register.filter
def chapter_label_to_id(label):
    return label.replace(".", "-").replace(" ", "-").lower()


@register.simple_tag
def appendix(world_book, kind):
    template_name = f"rulebook/pdf/appendix/{kind}.html"
    appendix_class = get_appendix_class(kind)

    if appendix_class:
        appendix_instance = appendix_class(world_book)
        if not appendix_instance.included_in_world_book:
            return ""
        return render_to_string(
            template_name,
            {
                "world_book": world_book,
                "object_list": appendix_instance.get_queryset(),
                "appendix_image": appendix_instance.get_linked_chapter().image,
                "title": appendix_instance.title,
                "kind": kind,
            },
        )

    return ""


@register.simple_tag
def rulebook_pdf_link(world, book, language):
    if not world:
        world = World.objects.get(is_default=True)

    world_book = WorldBook.objects.get(world=world, book=book)
    return getattr(world_book, f"pdf_{language}").url


@register.filter
def render_book_as_template(book_text, world):
    if not world:
        world = World.objects.get(is_default=True)

    template = Template(book_text)
    return template.render(Context({"world_book": world.worldbook_set.first()}))


@register.simple_tag
def local_static(path):
    """
    A template tag to return the local path to a static file,
    with behavior similar to Django's built-in {% static %} tag.
    """
    file_path = finders.find(path)
    if file_path:
        return file_path
    else:
        raise ValueError(f"Static file '{path}' could not be found.")


@register.simple_tag
def font_kits():
    return get_accumulated_fonts_css()


GAME_ICONS_FONT_FACE_RE = re.compile(r"@font-face\s*{.*?}", re.DOTALL)


@lru_cache(maxsize=1)
def _game_icons_css():
    css_path = local_static("vendor/game-icons/gameicons.css")
    font_url = Path(local_static("vendor/game-icons/gameicons.ttf")).as_uri()
    with open(css_path, encoding="utf-8") as css_file:
        rules = GAME_ICONS_FONT_FACE_RE.sub("", css_file.read(), count=1)
    font_face = (
        '@font-face { font-family: "gameicons"; '
        f'src: url("{font_url}") format("truetype"); }}'
    )
    return mark_safe(font_face + rules)


@register.simple_tag
def game_icons_css():
    """The game icons (``gi gi-…``) for the PDF: the site's icon rules with the
    font loaded from the local TrueType file, which WeasyPrint reads reliably
    (the stylesheet's own @font-face starts with an EOT file)."""
    return _game_icons_css()


HTML_HEADING_RE = re.compile(r"<h([1-6])([^>]*)>(.*?)</h\1>", re.DOTALL)


@register.filter
def heading_anchors(value):
    """The chapter HTML with an id on every heading, numbered like the search
    index's sections (``heading_anchor``), so search hits link to them."""
    seen = set()

    def add_id(match):
        level, attributes, inner = match.groups()
        title = " ".join(html.unescape(strip_tags(inner)).split())
        anchor = heading_anchor(title, seen)
        if "id=" in attributes:
            return match.group(0)
        return f'<h{level} id="{anchor}"{attributes}>{inner}</h{level}>'

    return mark_safe(HTML_HEADING_RE.sub(add_id, str(value or "")))
