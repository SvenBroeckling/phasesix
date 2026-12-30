"""Faster stand-ins for tags the plot spine renders hundreds of times.

A big plot's spine (``campaigns/plot/_spine_node_main.html``) shows a chip for
every linked NPC, foe, location and handout, each with an avatar and several
links. ``spine_url`` and ``spine_avatar_url``/``spine_thumbnail_url`` give the
same output as ``{% url %}``, ``{% image_url %}`` and ``{% thumbnail %}``.
"""

from functools import lru_cache

from django import template
from django.urls import get_script_prefix, reverse
from sorl.thumbnail import get_thumbnail

from apps.portal.templatetags.portal_extras import focal_crop, image_url
from apps.rules.templatetags.rules_extras import shown_image

register = template.Library()

# Stands in for each integer argument while reversing a URL pattern once; no
# real URL contains it.
_URL_PLACEHOLDER = 7_919_000_000


@lru_cache(maxsize=512)
def _url_pattern(script_prefix, view_name, int_keys, fixed):
    kwargs = dict(fixed)
    for index, key in enumerate(int_keys):
        kwargs[key] = _URL_PLACEHOLDER + index
    return reverse(view_name, kwargs=kwargs)


@register.simple_tag
def spine_url(view_name, **kwargs):
    """``{% url view_name key=value ... %}``, reversing each pattern only once.

    Integer arguments are put into the pattern reversed with placeholders;
    other arguments (such as a link kind) are part of the cached pattern.
    """
    int_keys = tuple(sorted(key for key, value in kwargs.items() if type(value) is int))
    fixed = tuple(
        sorted((key, value) for key, value in kwargs.items() if key not in int_keys)
    )
    url = _url_pattern(get_script_prefix(), view_name, int_keys, fixed)
    for index, key in enumerate(int_keys):
        url = url.replace(str(_URL_PLACEHOLDER + index), str(kwargs[key]))
    return url


def _memo(context, key, compute):
    # One template render: includes share the context object, so an item
    # linked from many parts gets its avatar looked up once.
    memo = context.__dict__.setdefault("_spine_avatar_urls", {})
    if key not in memo:
        memo[key] = compute()
    return memo[key]


@register.simple_tag(takes_context=True)
def spine_avatar_url(context, item, geometry):
    """``{% image_url item geometry crop="center" %}`` of the picture the item
    shows (``shown_image``), once per item and render."""
    return _memo(
        context,
        (type(item), item.pk, geometry, "image_url"),
        lambda: image_url(shown_image(context, item) or item, geometry, crop="center"),
    )


def _thumbnail_url(item, geometry):
    try:
        return get_thumbnail(item.image, geometry, crop=focal_crop(item)).url
    except Exception:
        # The {% thumbnail %} tag shows nothing for an image it can't read.
        return ""


@register.simple_tag(takes_context=True)
def spine_thumbnail_url(context, item, geometry):
    """The URL ``{% thumbnail item.image geometry crop=<focal crop> %}`` gives,
    once per item and render; empty if the image can't be read."""
    return _memo(
        context,
        (type(item), item.pk, geometry, "thumbnail"),
        lambda: _thumbnail_url(item, geometry),
    )
