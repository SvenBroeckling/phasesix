from django.template import Library
from django.template.defaultfilters import truncatewords_html
from django.utils.html import conditional_escape

from apps.worlds.wiki_links import WikiLinks
from phasesix.utils import markup_html, plain_text

register = Library()

# A world's description (``World.description_1/2/3``, Markdown with
# ``[[slug|Label]]`` links to its wiki) outside the world page (WD1): where a
# link fits, the links go to the world's own active wiki pages (``WikiLinks``:
# only a listed, active world, which its viewer sees already); where none can
# go (inside a card that is a link, a meta tag), the labels alone
# (``plain_text``). Never the raw markup.
register.filter("plain_text", plain_text)


@register.simple_tag
def world_description(world, field="description_1", words=None):
    """The description as HTML with its wiki links, cut after ``words``
    words (``truncatewords_html``) if given."""
    value = getattr(world, field, None)
    if not value:
        return ""
    html = WikiLinks(world).replace(markup_html(value))
    return truncatewords_html(html, words) if words else html


@register.simple_tag
def world_description_inline(world, field="description_1"):
    """The description as one run of text with its wiki links, for a
    paragraph of its own (the start page's hero): escaped, no Markdown."""
    value = getattr(world, field, None)
    if not value:
        return ""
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
