import re
from urllib.parse import urlencode, urlsplit

from django.template import Library, TemplateSyntaxError
from django.urls import reverse
from django.utils.html import format_html, format_html_join
from django.utils.text import capfirst
from django.utils.translation import get_language
from sorl.thumbnail import get_thumbnail
from transmeta import fallback_language, get_real_fieldname

from apps.characters.utils import phasesix_character_creation_url
from apps.portal.credits import credited_users, shows_credit
from apps.portal.navigation import (
    MAIN_NAV_SECTIONS,
    MATERIAL_TABS,
    main_nav_section,
    material_tab_state,
)

register = Library()


@register.filter
def credited(user):
    """Whether the page names ``user`` as a creator ("Made by …"):
    ``portal.credits.shows_credit``, the one rule every credit uses."""
    return shows_credit(user)


@register.filter
def credited_only(users):
    """``users`` without those who hide their credits (a world's authors)."""
    return credited_users(users)


@register.filter
def public_username(user):
    """The name public pages (profile, WrapUp) show for ``user``: the username,
    capitalised. A username that looks like an e-mail address shows only its
    part before the "@", since these pages are public and their links get
    shared."""
    local_part, at, _domain = user.username.partition("@")
    return capfirst(local_part if at and local_part else user.username)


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


# The tags that render a picture cropped to its focal point, as a focal source
# ("thumbnail 800x450"): after the focal point changes, the page asks the
# server for the new URL of each source it shows (focal_source_url).
FOCAL_SOURCE_TAGS = ("thumbnail", "image_url", "backdrop_image_url")


@register.simple_tag(takes_context=True)
def focal_image_attrs(
    context, obj, field_name="image", unset=None, editor=True, **source
):
    """Attributes for staff that tie a rendered picture to its focal point.

    With ``editor`` the picture gets the focal point editor. A picture cropped
    on the server names the tag and geometry that rendered it, e.g.
    ``thumbnail="800x450"`` for ``{% thumbnail obj.image "800x450"
    crop=<focal_crop> %}``, ``image_url="120x120"`` or
    ``backdrop_image_url="1900x600"``, so a saved focal point updates it in
    place. ``editor=False`` marks a picture for that update only.
    """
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
    if set(source) - set(FOCAL_SOURCE_TAGS) or len(source) > 1:
        raise TemplateSyntaxError(
            f"focal_image_attrs takes one of {', '.join(FOCAL_SOURCE_TAGS)}."
        )
    attrs = [
        ("data-focal-app", obj._meta.app_label),
        ("data-focal-model", obj._meta.model_name),
        ("data-focal-pk", obj.pk),
        ("data-focal-field", field_name),
    ]
    if editor:
        attrs = [
            ("data-focal-editor", "true"),
            *attrs,
            ("data-focal-src", image.url),
            ("data-focal-x", x),
            ("data-focal-y", y),
        ]
    for tag, geometry in source.items():
        attrs.append(("data-focal-source", f"{tag} {geometry}"))
    if unset:
        attrs.append(("data-focal-unset", unset))
    return format_html_join(" ", '{}="{}"', attrs)


FOCAL_SOURCE = re.compile(
    r"(?P<tag>thumbnail|image_url|backdrop_image_url)"
    r" (?P<geometry>[1-9]\d{0,3}(?:x[1-9]\d{0,3})?|x[1-9]\d{0,3})"
    r"(?: (?P<unset>\d{1,3}% \d{1,3}%))?"
)
# No page renders a focal picture larger than this; a source can't ask for more.
FOCAL_SOURCE_MAX_SIDE = 2000


def parse_focal_source(source):
    """The (tag, geometry, unset) of a ``data-focal-source`` value with its
    optional ``data-focal-unset``, or None if it isn't one."""
    match = FOCAL_SOURCE.fullmatch(source)
    if not match:
        return None
    sides = [int(side) for side in match["geometry"].split("x") if side]
    if any(side > FOCAL_SOURCE_MAX_SIDE for side in sides):
        return None
    unset = match["unset"]
    if unset and any(int(value.rstrip("%")) > 100 for value in unset.split()):
        return None
    return match["tag"], match["geometry"], unset


def focal_source_url(obj, field_name, tag, geometry, unset=None):
    """The URL the tag of a focal source renders for obj's picture now; it
    raises what the tag raises for a picture it can't render."""
    if tag == "image_url":
        return image_url(obj, geometry)
    if tag == "backdrop_image_url":
        return backdrop_image_url(obj, geometry)
    return get_thumbnail(
        getattr(obj, field_name),
        geometry,
        crop=focal_crop(obj, field_name=field_name, unset=unset),
    ).url


@register.simple_tag
def image_url(obj, geometry="100x100", crop="center"):
    if hasattr(obj, "get_image_url"):
        if hasattr(obj, "get_image_crop") and getattr(obj, "image", None):
            crop = obj.get_image_crop(crop)
        return obj.get_image_url(geometry, crop)


@register.simple_tag(takes_context=True)
def og_figure_url(context, image):
    """The Open Graph image of a figure on a transparent background: the whole
    figure on the brand's background colour, as an opaque JPEG."""
    from apps.portal.wrapup.og_image import DEFAULT_STYLE, OG_STYLES

    if not image:
        return None
    world = getattr(context.get("request"), "world", None)
    style = OG_STYLES.get(world.scss_file, DEFAULT_STYLE) if world else DEFAULT_STYLE
    geometry = "1200x630"
    # Via WebP, as sorl keeps the alpha of every kind of PNG only there. Its
    # colorspace step would drop the alpha for a JPEG before the padding.
    figure = get_thumbnail(image, geometry, format="WEBP", quality=95, upscale=False)
    return get_thumbnail(
        figure,
        geometry,
        format="JPEG",
        quality=90,
        upscale=False,
        colorspace=None,
        padding=True,
        padding_color=style.background,
    ).url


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


@register.simple_tag
def backdrop_image_source(obj):
    """The (object, image field) whose picture ``backdrop_image_url`` shows
    for obj, or None for a stock picture.

    A model whose backdrop falls back to another object's picture says so
    with ``get_backdrop_image_source``; any other shows its own backdrop
    image, else its own image (worlds, wiki pages).
    """
    if hasattr(obj, "get_backdrop_image_source"):
        return obj.get_backdrop_image_source()
    if getattr(obj, "backdrop_image", None):
        return obj, "backdrop_image"
    return obj, "image"


@register.filter
def genitive_ending(value):
    if not isinstance(value, str):
        return value
    if value.endswith("s") or value.endswith("x"):
        return f"{value}’"
    return f"{value}s"


@register.simple_tag(takes_context=True)
def main_nav_active(context, section):
    """``"active"`` on every page of ``section`` of the main navigation, see
    ``apps.portal.navigation.MAIN_NAV_SECTIONS``."""
    if section not in MAIN_NAV_SECTIONS:
        raise TemplateSyntaxError(f"main_nav_active: unknown section {section!r}")
    request = context.get("request")
    if request is None:
        return ""
    return "active" if main_nav_section(request) == section else ""


@register.simple_tag(takes_context=True)
def material_tab(context, tab):
    """The state of a Material tab on this page (``url_name``, ``active``,
    ``current``), see ``apps.portal.navigation.MATERIAL_TABS``."""
    if tab not in MATERIAL_TABS:
        raise TemplateSyntaxError(f"material_tab: unknown tab {tab!r}")
    return material_tab_state(context.get("request"), tab)


@register.simple_tag(takes_context=True)
def create_character_url(context):
    try:
        world = context["request"].world
    except AttributeError:
        world = None

    return phasesix_character_creation_url(world)


@register.simple_tag(takes_context=True)
def login_url(context):
    """The login page's URL, with the current page as ``next`` so the login returns
    to it. The account pages (login, sign-up, activation) are no destination: they
    pass on the ``next`` they were given, which the login page checks."""
    url = reverse("login")
    request = context.get("request")
    if request is None:
        return url
    if request.path.startswith("/accounts/"):
        target = request.POST.get("next") or request.GET.get("next")
    else:
        target = request.get_full_path()
    if not target or target == "/":
        return url
    return f"{url}?{urlencode({'next': target}, safe='/')}"


@register.filter
def subtract(value, arg):
    return value - arg


@register.filter
def text_language(obj, field):
    """The language the translated ``field`` of ``obj`` shows: the active one,
    or the default one where that translation is empty (``transmeta``)."""
    language = (get_language() or fallback_language()).split("-")[0]
    if getattr(obj, get_real_fieldname(field, language), None):
        return language
    return fallback_language()
