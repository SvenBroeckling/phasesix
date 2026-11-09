from urllib.parse import urlsplit

from django.template import Library
from django.utils.html import format_html

from apps.characters.utils import phasesix_character_creation_url

register = Library()


def unset_focal_point(obj, field_name, unset):
    """The (x, y) of ``unset`` while obj's focal point is still the default.

    ``unset`` is a crop in percent ("50% 20%") for pictures nobody has focused
    yet; a focal point set to exactly 50% 50% counts as not set.
    """
    if not unset:
        return None
    x = getattr(obj, f"{field_name}_focal_x", None)
    y = getattr(obj, f"{field_name}_focal_y", None)
    if (x, y) != (50, 50):
        return None
    return tuple(int(value.rstrip("%")) for value in unset.split())


@register.simple_tag
def focal_crop(obj, crop="center", field_name="image", unset=None):
    if unset_focal_point(obj, field_name, unset):
        return unset
    if hasattr(obj, "get_image_crop"):
        return obj.get_image_crop(crop, field_name)
    return crop


@register.simple_tag
def focal_position(obj, field_name="image"):
    if hasattr(obj, "get_image_focal_point"):
        return obj.get_image_focal_point(field_name)
    return "50% 50%"


@register.simple_tag(takes_context=True)
def focal_image_attrs(context, obj, field_name="image", unset=None):
    user = context.get("user")
    if not user or not user.is_staff or not getattr(obj, "pk", None):
        return ""
    image = getattr(obj, field_name, None)
    if not image:
        return ""
    # The editor starts where the picture is cropped, as focal_crop with the same unset.
    x, y = unset_focal_point(obj, field_name, unset) or (
        getattr(obj, f"{field_name}_focal_x", None),
        getattr(obj, f"{field_name}_focal_y", None),
    )
    if x is None or y is None:
        return ""
    return format_html(
        'data-focal-editor="true" data-focal-app="{}" data-focal-model="{}" '
        'data-focal-pk="{}" data-focal-field="{}" data-focal-src="{}" '
        'data-focal-x="{}" data-focal-y="{}"',
        obj._meta.app_label,
        obj._meta.model_name,
        obj.pk,
        field_name,
        image.url,
        x,
        y,
    )


@register.simple_tag
def image_url(obj, geometry="100x100", crop="center"):
    if hasattr(obj, "get_image_url"):
        if hasattr(obj, "get_image_crop") and getattr(obj, "image", None):
            crop = obj.get_image_crop(crop)
        return obj.get_image_url(geometry, crop)


@register.filter
def image_size_attrs(image):
    """``width`` and ``height`` attributes of an image file, so the browser
    reserves its space before it loads; empty if the file can't be read."""
    if not image:
        return ""
    try:
        width, height = image.width, image.height
    except (OSError, ValueError, TypeError):
        return ""
    if not width or not height:
        return ""
    return format_html(' width="{}" height="{}"', width, height)


@register.filter
def absolute_url(url, domain_name):
    """Prefix relative URLs with the brand domain, keep absolute URLs as they are.

    MEDIA_URL and STATIC_URL may already be absolute (for example on a separate media
    host), so blindly prepending the domain would double it.
    """
    if not url:
        return url
    url = str(url)
    if url.startswith("//"):
        return f"https:{url}"
    if urlsplit(url).scheme:
        return url
    return f"https://{domain_name}/{url.lstrip('/')}"


@register.simple_tag
def backdrop_image_url(obj, geometry="100x100", crop="center"):
    if hasattr(obj, "get_backdrop_image_url"):
        if hasattr(obj, "get_image_crop") and getattr(obj, "backdrop_image", None):
            crop = obj.get_image_crop(crop, "backdrop_image")
        return obj.get_backdrop_image_url(geometry, crop)


@register.filter
def genitive_ending(value):
    if not isinstance(value, str):
        return value
    if value.endswith("s") or value.endswith("x"):
        return f"{value}’"
    return f"{value}s"


@register.simple_tag(takes_context=True)
def active_if_url_name_matches(context, url_name_list, **kwargs):
    resolver_match = context["request"].resolver_match

    for url_name in url_name_list.split(","):
        try:
            app_name, name = url_name.split(":")
        except ValueError:
            if resolver_match.url_name == url_name:
                if kwargs is not None and resolver_match.kwargs != kwargs:
                    return ""
                return "active"
        else:
            if app_name in resolver_match.app_name and resolver_match.url_name == name:
                if kwargs and resolver_match.kwargs != kwargs:
                    return ""
                return "active"
    return ""


@register.simple_tag(takes_context=True)
def create_character_url(context):
    try:
        world = context["request"].world
    except AttributeError:
        world = None

    return phasesix_character_creation_url(world)


@register.filter
def subtract(value, arg):
    return value - arg
