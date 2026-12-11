"""Wiki links in the texts PhaseSix puts on a table.

Notes and GM info keep ``[[slug|Label]]`` as typed in ``data.text``: the world library's
page notes (``providers.world``), the adventure library's GM info and notes
(``providers.adventure``) and the notes and GM info written through the MCP. The host's
``note_text`` (``host.PhaseSixHost``, Taflor 1.1.0) turns them into Markdown links to the
wiki pages when the table shows them (``linked_wiki_text``). Gallery images
(``{{slug|css}}``) never show on a table: the libraries leave them out of the texts they
add (``without_wiki_images``), and ``linked_wiki_text`` drops those of other texts.
"""

import re

#: ``[[slug]]`` or ``[[slug|text]]`` link another page; ``{{slug|css}}`` shows a gallery
#: image.
WIKI_LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")
WIKI_IMAGE_RE = re.compile(r"\{\{[^{}]*\}\}")

#: What a page's own name needs escaped to stay plain text in Markdown.
MARKDOWN_SPECIAL_RE = re.compile(r"([\\`*_\[\]<>#!|~])")


def without_wiki_images(text):
    """``text`` without its gallery images; wiki links stay."""
    if not isinstance(text, str) or "{{" not in text:
        return text
    return WIKI_IMAGE_RE.sub("", text)


def linked_wiki_text(text, world):
    """``text`` as Markdown with each wiki link a link to its page in ``world``, gallery
    images left out. ``world`` is a ``World``, None, or a function returning one or None,
    asked only when a link comes up.

    The link keeps its own text, a link without one gets the page's link text. A link to
    a page ``world`` has no active page of, and every link without a world, becomes its
    text (or its slug). The links are paths (``/world/<world>/<page>``), so they work on
    every domain that serves the table. One query, for the slugs the text names."""
    if not isinstance(text, str) or ("[[" not in text and "{{" not in text):
        return text
    text = WIKI_IMAGE_RE.sub("", text)
    slugs = {match.group(1).strip() for match in WIKI_LINK_RE.finditer(text)}
    if not slugs:
        return text
    if callable(world):
        world = world()
    pages = {}
    if world is not None and world.slug and world.is_active:
        from apps.worlds.models import WikiPage

        found = WikiPage.objects.filter(
            world=world, is_active=True, slug__in=slugs
        ).select_related("world")
        pages = {page.slug: page for page in found}

    def link(match):
        slug, label = match.group(1).strip(), (match.group(2) or "").strip()
        page = pages.get(slug)
        if page is None:
            return label or slug
        if not label:
            label = MARKDOWN_SPECIAL_RE.sub(r"\\\1", page.get_wiki_link_text())
        return f"[{label}]({page.get_absolute_url()})"

    return WIKI_LINK_RE.sub(link, text)
