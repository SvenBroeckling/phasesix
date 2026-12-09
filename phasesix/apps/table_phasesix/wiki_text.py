"""Wiki links in the texts PhaseSix puts on a table.

Taflor renders a note's or GM info's text as Markdown and knows no wiki links, so
``[[slug|Label]]`` would show as it is written. PhaseSix writes such texts with each link
as its link text and without gallery images (``{{slug|css}}``): the world library's page
notes (``providers.world``), the adventure library's GM info and notes
(``providers.adventure``) and the notes and GM info written through the MCP
(``docs.plain_table_texts``).

Texts already on a table keep their links in ``data.text``. From Taflor 1.1.0 on, the
host's ``note_text`` (``host.PhaseSixHost``) turns them into Markdown links to the wiki
pages when the table shows them (``linked_wiki_text``); the stored text stays as it is.
"""

import re

#: ``[[slug]]`` or ``[[slug|text]]`` link another page; ``{{slug|css}}`` shows a gallery
#: image.
WIKI_LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")
WIKI_IMAGE_RE = re.compile(r"\{\{[^{}]*\}\}")


def plain_wiki_text(text, world=None):
    """``text`` with wiki links as their link text and gallery images left out.

    A link without its own text becomes the linked page's link text in ``world`` (a
    ``World``, or a function returning one or None, asked only when such a link comes up),
    else its slug."""
    if not isinstance(text, str) or ("[[" not in text and "{{" not in text):
        return text
    names = {}
    lookup = {}

    def pages():
        if "world" not in lookup:
            lookup["world"] = world() if callable(world) else world
        found = lookup["world"]
        if found is None:
            return None
        from apps.worlds.models import WikiPage

        return WikiPage.objects.filter(world=found, is_active=True)

    def link(match):
        slug, label = match.group(1).strip(), match.group(2)
        if label and label.strip():
            return label.strip()
        if slug not in names:
            candidates = pages()
            target = (
                candidates.filter(slug=slug).first() if candidates is not None else None
            )
            names[slug] = target.get_wiki_link_text() if target else slug
        return names[slug]

    return WIKI_LINK_RE.sub(link, WIKI_IMAGE_RE.sub("", text))


#: What a page's own name needs escaped to stay plain text in Markdown.
MARKDOWN_SPECIAL_RE = re.compile(r"([\\`*_\[\]<>#!|~])")


def linked_wiki_text(text, world):
    """``text`` as Markdown with each wiki link a link to its page in ``world`` (a
    ``World`` or None), gallery images left out.

    The link keeps its own text, a link without one gets the page's link text. A link to
    a page ``world`` has no active page of, and every link without a world, becomes its
    text (or its slug). The links are paths (``/worlds/<world>/<page>``), so they work on
    every domain that serves the table. One query, for the slugs the text names."""
    if not isinstance(text, str) or ("[[" not in text and "{{" not in text):
        return text
    text = WIKI_IMAGE_RE.sub("", text)
    slugs = {match.group(1).strip() for match in WIKI_LINK_RE.finditer(text)}
    pages = {}
    if slugs and world is not None and world.slug and world.is_active:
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
