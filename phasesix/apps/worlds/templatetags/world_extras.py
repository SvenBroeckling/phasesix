from django.template import Library
from django.template.defaultfilters import truncatewords_html
from django.utils.html import conditional_escape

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
def breadcrumbs(page):
    bc = [(page.world.name, page.world.get_absolute_url())]

    if page:
        pages = [(page.name, page.get_absolute_url())]

        parent = page.parent
        while parent:
            pages.append((parent.name, parent.get_absolute_url()))
            parent = parent.parent

        bc += pages[::-1]

    return bc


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
