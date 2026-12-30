import html
import re

from django.template import Library
from django.template.defaultfilters import truncatewords_html
from django.utils.html import conditional_escape, strip_tags
from django.utils.safestring import mark_safe
from django.utils.text import slugify
from django.utils.translation import get_language
from transmeta import fallback_language, get_real_fieldname

from apps.worlds.wiki_links import WikiLinks
from phasesix.utils import markup_html, plain_text, strip_wiki_tags

register = Library()

# A world's description (``World.description_1/2/3``, Markdown with
# ``[[slug|Label]]`` links to its wiki) outside the world page (WD1): where a
# link fits, the links go to the world's own active wiki pages (``WikiLinks``),
# only for a viewer who may see the world (``visible_to``); where none can
# go (inside a card that is a link, a meta tag), the labels alone
# (``plain_text``). Never the raw markup.
register.filter("plain_text", plain_text)


def _viewer_sees(context, world):
    """Whether the page's viewer may see ``world`` (``World.objects.visible_to``),
    so its wiki pages may be linked; once per world and render."""
    from django.contrib.auth.models import AnonymousUser

    from apps.worlds.models import World

    request = context.get("request")
    user = context.get("user") or getattr(request, "user", None) or AnonymousUser()
    cache = context.render_context.setdefault("_world_visible", {})
    if world.pk not in cache:
        cache[world.pk] = World.objects.visible_to(user).filter(pk=world.pk).exists()
    return cache[world.pk]


@register.simple_tag(takes_context=True)
def world_description(context, world, field="description_1", words=None):
    """The description as HTML with its wiki links, cut after ``words``
    words (``truncatewords_html``) if given; for a viewer who may not see
    the world, the links' labels only."""
    value = getattr(world, field, None)
    if not value:
        return ""
    if _viewer_sees(context, world):
        html = WikiLinks(world).replace(markup_html(value))
    else:
        html = markup_html(strip_wiki_tags(value))
    return truncatewords_html(html, words) if words else html


@register.simple_tag(takes_context=True)
def world_description_inline(context, world, field="description_1"):
    """The description as one run of text with its wiki links, for a
    paragraph of its own (the start page's hero): escaped, no Markdown; for
    a viewer who may not see the world, the links' labels only."""
    value = getattr(world, field, None)
    if not value:
        return ""
    if not _viewer_sees(context, world):
        return conditional_escape(strip_wiki_tags(value))
    return WikiLinks(world).replace(conditional_escape(value))


@register.filter
def world_has_extension(world, extension_identifier):
    if world is None:
        return True  # No world configuration - base site
    return world.has_extension(extension_identifier)


@register.filter
def is_subpage_of(page, parent):
    return page.is_subpage_of(parent)


@register.simple_tag
def top_level_pages(world, user):
    """The top-level wiki pages of ``world`` that ``user`` may view."""
    from apps.worlds.models import WikiPage

    pages = WikiPage.objects.visible_to(user).filter(world=world)
    pages = list(pages.get_top_level())
    for page in pages:
        # One instance for all: it remembers the slugs for the links in the openings.
        page.world = world
    return pages


@register.simple_tag(takes_context=True)
def breadcrumbs(context, page):
    """``(name, URL)`` of the world, the parent pages and the page. Inactive parents
    are only there for editors (``may_edit``); for others the path leaves them out."""
    parent_of = "parent" if context.get("may_edit") else "active_parent"
    bc = [(page.world.name, page.world.get_absolute_url())]

    if page:
        pages = [(page.name, page.get_absolute_url())]

        parent = getattr(page, parent_of)
        while parent:
            pages.append((parent.name, parent.get_absolute_url()))
            parent = getattr(parent, parent_of)

        bc += pages[::-1]

    return bc


def text_language(obj, field):
    """The language the translated ``field`` of ``obj`` shows: the active one,
    or the default one where that translation is empty (``transmeta``)."""
    language = (get_language() or fallback_language()).split("-")[0]
    if getattr(obj, get_real_fieldname(field, language), None):
        return language
    return fallback_language()


HEADING_RE = re.compile(r"<h([1-6])((?:\s[^>]*)?)>(.*?)</h\1>", re.DOTALL)


@register.simple_tag
def wiki_article(world, obj, *fields):
    """The texts in ``fields`` of ``obj``, a wiki page or a world, as one HTML
    with their language (a text in another one than the first gets its own
    ``lang``), their headings with an anchor, whether it is long (as ``WikiPage.has_short_text``
    counts), and the table of contents: the two upper heading levels, from
    two headings on."""
    from apps.rules.templatetags.rules_extras import phasesix_markup, replace_wiki_tags
    from apps.worlds.models import WikiPage

    headings, used = [], set()

    def _anchor(match):
        level, attributes, inner = match.groups()
        title = html.unescape(strip_tags(inner)).strip()
        existing = re.search(r"\sid=[\"']([^\"']+)[\"']", attributes)
        if not title:
            return match.group(0)
        if existing:
            anchor = html.unescape(existing.group(1))
        else:
            # The prefix keeps a heading's anchor apart from the ids of the page.
            base = anchor = f"section-{slugify(title) or len(used) + 1}"
            number = 2
            while anchor in used:
                anchor = f"{base}-{number}"
                number += 1
            attributes += f' id="{anchor}"'
        used.add(anchor)
        headings.append({"level": int(level), "id": anchor, "title": title})
        return f"<h{level}{attributes}>{inner}</h{level}>"

    # The replaced value is safe HTML; only slugs are added to it.
    parts, language = [], None
    for field in fields:
        if text := getattr(obj, field):
            part = replace_wiki_tags(
                phasesix_markup(text), world, None if obj == world else obj
            )
            part_language = text_language(obj, field)
            language = language or part_language
            if part_language != language:
                part = f'<div lang="{part_language}">{part}</div>'
            parts.append(part)
    text = "\n".join(parts)
    text = mark_safe(HEADING_RE.sub(_anchor, text))
    levels = sorted({heading["level"] for heading in headings})[:2]
    contents = [
        {**heading, "is_sub": heading["level"] != levels[0]}
        for heading in headings
        if heading["level"] in levels
    ]
    return {
        "html": text,
        "language": language,
        "is_long": len(strip_tags(text)) >= WikiPage.SHORT_TEXT_CHARACTERS,
        "contents": contents if len(contents) > 1 else [],
    }


@register.inclusion_tag("worlds/_language_widget.html", takes_context=True)
def language_widget(context, language, character=None, add_button=False):
    context.update(
        {"language": language, "character": character, "add_button": add_button}
    )
    return context


@register.simple_tag
def has_chronicles(world, user):
    """Whether the world has chronicles ``user`` may read, for its tabs."""
    from apps.plots.chronicle import world_chronicles

    return world_chronicles(world, user).exists()
