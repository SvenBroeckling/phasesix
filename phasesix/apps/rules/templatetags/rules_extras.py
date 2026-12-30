import re

from django.contrib.auth.models import AnonymousUser
from django.template import Library
from django.urls import reverse
from django.utils.html import conditional_escape, format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from sorl.thumbnail import get_thumbnail

from apps.characters.models import Character
from apps.homebrew.visibility import shows_motives
from apps.rules.models import Foe, modifiers_for_qs
from apps.rules.protection import states as protection_states
from apps.worlds.models import WikiPage, WikiPageImage, World
from apps.worlds.shown import NO_VIEWER, Reader, shown_image_owner
from apps.worlds.wiki_links import WikiLinks, object_worlds
from phasesix.utils import WIKI_IMAGE_RE, markup_html, strip_wiki_tags

register = Library()

CSS_CLASS_RE = re.compile(r"^[A-Za-z0-9_-]+$")


@register.inclusion_tag("rules/_modifier_widget.html")
def modifier_widget(qs):
    return {"modifiers": modifiers_for_qs(qs)}


@register.simple_tag
def object_modifiers(qs):
    """What an object's modifier rows give, as ``modifier_widget`` shows it; empty
    when nothing is left after zero sums and rows without a value are dropped.

    ``{% object_modifiers qs as modifiers %}{% if modifiers %}…{% include
    "rules/_modifier_widget.html" %}{% endif %}`` shows a heading only above a
    list that has rows.
    """
    return modifiers_for_qs(qs)


@register.simple_tag
def foe_attributes(foe):
    """A foe's three attributes for ``rules/_foe_attributes.html``: key, label,
    game icon and value, in the order of the stat block."""
    return [
        {
            "key": "strength",
            "label": _("Strength"),
            "icon": "gi-lorc-muscle-up",
            "value": foe.strength,
        },
        {
            "key": "dexterity",
            "label": _("Dexterity"),
            "icon": "gi-lorc-feather",
            "value": foe.dexterity,
        },
        {"key": "mind", "label": _("Mind"), "icon": "gi-lorc-brain", "value": foe.mind},
    ]


#: A game icon per foe role (``Foe.Role``), shown in front of the role's name.
FOE_ROLE_ICONS = {
    "minion": "gi-lorc-pawn",
    "horde": "gi-lorc-minions",
    "standard": "gi-lorc-crossed-swords",
    "bruiser": "gi-delapouite-brute",
    "ranged": "gi-lorc-bowman",
    "skulk": "gi-lorc-cloak-dagger",
    "support": "gi-delapouite-healing-shield",
    "leader": "gi-delapouite-knight-banner",
    "solo": "gi-lorc-dragon-head",
    "social": "gi-lorc-conversation",
}

#: A game icon per kind of foe feature (``FoeFeature.Kind``): always on, on its
#: turn, in answer to something.
FOE_FEATURE_ICONS = {
    "passive": "gi-various-artists-infinity",
    "action": "gi-lorc-power-lightning",
    "reaction": "gi-lorc-return-arrow",
}


@register.filter
def foe_role_icon(role):
    """The game icon class of a foe role's value; a generic one for an unknown role."""
    return FOE_ROLE_ICONS.get(role, "gi-lorc-monster-grasp")


@register.filter
def foe_feature_icon(kind):
    """The game icon class of a foe feature's kind."""
    return FOE_FEATURE_ICONS.get(kind, FOE_FEATURE_ICONS["passive"])


@register.simple_tag
def tier_steps(tier):
    """The steps of a tier meter: one bool per tier from ``Foe.TIER_MIN`` to
    ``Foe.TIER_MAX``, True up to ``tier`` (a number or its text, "" or None
    for none). The badges and the tier filter (portal/_card_filters.html)
    draw it alike."""
    try:
        tier = int(tier or 0)
    except (TypeError, ValueError):
        tier = 0
    return [step <= tier for step in range(Foe.TIER_MIN, Foe.TIER_MAX + 1)]


@register.simple_tag
def foe_tier_steps(foe):
    """The steps of the tier meter in ``rules/_foe_badges.html`` (``tier_steps``)."""
    return tier_steps(foe.tier)


def viewer(context):
    """The user a template renders for: the request's, else (a context
    without a request, such as ``object_widget``'s own) its ``user``, else
    None (an anonymous reader). The request comes first, so a context that
    carries another ``user`` never widens what the viewer sees."""
    request = context.get("request")
    if request is not None:
        return request.user
    return context.get("user")


@register.simple_tag(takes_context=True)
def foe_motives_shown(context, foe, hide=False):
    """Whether a template prints ``foe``'s motives and tactics: it has some,
    the caller does not hide them (``hide``, a stricter caller such as the
    game master's player preview) and the viewer may read them
    (``apps.homebrew.visibility.shows_motives``: anyone for a canon foe, only
    its writers and its campaign's game master for homebrew). Every partial
    that prints them asks this, so the text never reaches the page of a
    reader who may not have it."""
    if hide or not foe.motives_and_tactics:
        return False
    return shows_motives(foe, viewer(context))


@register.simple_tag
def foe_protection(foe, companion=None, used=None):
    """A foe's protection as ``ProtectionState`` rows (kind, value, spent and
    available points) for ``rules/_foe_protection.html``.

    - ``companion`` (a ``CharacterFoe`` of this foe): its own spent points;
    - ``used``: a spent mapping such as a table token's
      ``data["protection_used"]`` (``apps.rules.protection``);
    - neither: the foe's full protection, nothing spent.

    A list that prefetches ``foeprotection_set__protection_type`` (as
    ``Foe.AS_DICT_PREFETCH`` does) costs no queries; otherwise it is one query
    with the kinds joined.
    """
    # A name missing from the template's context arrives as "".
    if companion:
        return companion.protection_rows()
    if "foeprotection_set" in getattr(foe, "_prefetched_objects_cache", {}):
        protections = foe.foeprotection_set.all()
    else:
        protections = foe.foeprotection_set.select_related("protection_type")
    return protection_states(protections, used or {})


@register.filter
def protection_spent(rows):
    """The points spent over all ``ProtectionState`` rows of a foe (0: "Restore all"
    has nothing to do)."""
    return sum(row.used for row in rows or ())


def site_world_id(context):
    """The id of the world extension of the site (``request.world``), or None."""
    world = getattr(context.get("request"), "world", None)
    return getattr(world, "extension_id", None)


@register.simple_tag(takes_context=True)
def template_figure(context, template, world_id=None):
    """What holds the image of ``template`` (``Template.image_for``) in the world
    extension ``world_id``, by default the site's; None without an image."""
    return template.image_for(site_world_id(context) if world_id is None else world_id)


@register.inclusion_tag("rules/_template_widget.html", takes_context=True)
def template_widget(
    context,
    template,
    character=None,
    add_button=False,
    link_to_detail=False,
    image_world_id=None,
):
    """``image_world_id``: the world extension whose image the card shows
    (``Template.image_for``), by default that of ``character``, without one
    that of the site."""
    if image_world_id is None:
        image_world_id = (
            character.image_world_id if character else site_world_id(context)
        )
    context.update(
        {
            "template": template,
            "figure": template.image_for(image_world_id),
            "character": character,
            "add_button": add_button,
            "link_to_detail": link_to_detail,
        }
    )
    return context


@register.inclusion_tag("rules/_foe_widget.html", takes_context=True)
def foe_widget(
    context,
    foe,
    character=None,
    add_button=False,
    link_to_detail=False,
    hide_motives=False,
):
    context.update(
        {
            "foe": foe,
            "character": character,
            "add_button": add_button,
            "link_to_detail": link_to_detail,
            "hide_motives": hide_motives,
        }
    )
    return context


@register.inclusion_tag("magic/_basespell_widget.html", takes_context=True)
def basespell_widget(context, basespell, character=None):
    context.update(
        {
            "basespell": basespell,
            "character": character,
        }
    )
    return context


@register.filter
def to_first_linebreak(value):
    lines = (value or "").splitlines()
    return lines[0] if lines else ""


@register.filter
def phasesix_markup(value, safe_mode=True):
    if value is None:
        return ""
    return mark_safe(markup_html(value, sanitize=safe_mode))


def _wiki_page_slugs(world):
    """The slugs of ``world``'s active wiki pages, with one query per world instance.

    A card list links the same pages from hundreds of texts. The instance is
    the request's (``request.world``, fetched per request by the middleware)
    or a freshly fetched one, so the slugs live as long as a request.
    """
    slugs = getattr(world, "_wiki_page_slugs", None)
    if slugs is None:
        pages = WikiPage.objects.filter(world=world, is_active=True)
        slugs = set(pages.values_list("slug", flat=True))
        world._wiki_page_slugs = slugs
    return slugs


@register.filter
def replace_wiki_tags(value, world, page=None):
    """Resolve ``[[slug|Label]]`` links and ``{{image-slug|classes}}`` images.

    ``value`` must already be safe HTML (``phasesix_markup`` or escaped
    text); link labels are kept as they are, everything else is escaped. An inactive
    page is not linked and its images don't show, except on ``page`` itself, the
    wiki page the text is from.
    """
    if value is None or value == "":
        return ""

    def _repl_tags(match_object):
        text = ""
        tag = match_object.group(0).strip("[]")
        if "|" in tag:
            try:
                tag, text = tag.split("|")
            except ValueError:
                tag = text = tag

        if not world:
            return text

        if tag not in _wiki_page_slugs(world):
            return text

        # The label is part of the already safe ``value``.
        url = reverse(
            "worlds:wiki_page", kwargs={"world_slug": world.slug, "slug": tag}
        )
        return format_html('<a href="{}">{}</a>', url, mark_safe(text))

    def _repl_image_tags(match_object):
        tag, _, formatters = match_object.group(0).strip("{}").partition("|")
        css = " ".join(
            name
            for name in formatters.replace(",", " ").split()
            if CSS_CLASS_RE.match(name)
        )

        try:
            obj = WikiPageImage.objects.select_related("wiki_page").get(
                wiki_page__world=world, slug=tag
            )
        except WikiPageImage.DoesNotExist:
            return ""
        if not obj.wiki_page.is_active and obj.wiki_page != page:
            return ""
        if not obj.image:  # a row without a file, e.g. from an upload without one
            return ""

        image = get_thumbnail(obj.image, "800", crop="center", quality=99, format="PNG")

        return format_html(
            """
        <a
            data-gallery="{}"
            class="invisible-link toggle-lightbox"
            href="{}">
            <img class="img-fluid {}" src="{}" alt="{}" />
        </a>
        """,
            obj.wiki_page.slug,
            obj.image.url,
            css,
            image.url,
            obj.caption,
        )

    tags_re = re.compile(r"\[\[([^\[])+\]\]", flags=re.UNICODE)

    value = re.sub(tags_re, _repl_tags, value)
    value = re.sub(WIKI_IMAGE_RE, _repl_image_tags, value)

    return mark_safe(value)


# Labels instead of wiki links, for plain-text previews.
register.filter("strip_wiki_tags", strip_wiki_tags)


@register.filter
def resolve_wiki_links(value, wiki_links):
    """Link ``[[slug|Label]]`` in safe HTML through the view's ``WikiLinks``.

    Without one, the links show their labels.
    """
    if not isinstance(wiki_links, WikiLinks):
        wiki_links = WikiLinks()
    return wiki_links.replace(value)


def wiki_links_cache(context):
    """The ``WikiLinks`` of a request, by their worlds: on the request, else
    handed on as ``wiki_links_cache`` (the cards of ``object_widget`` render
    in contexts of their own), else for this render."""
    request = context.get("request")
    cache = getattr(request, "_wiki_links_by_worlds", None)
    if cache is None:
        cache = context.get("wiki_links_cache")
    if cache is None:
        cache = context.render_context.setdefault("_wiki_links_by_worlds", {})
    if request is not None:
        request._wiki_links_by_worlds = cache
    return cache


def _viewer(context):
    """The user the page is for: ``user`` (also in the cards' contexts), else
    the request's, else anyone."""
    user = context.get("user") or getattr(context.get("request"), "user", None)
    return user if user is not None else AnonymousUser()


def _wiki_links_for(context, obj, world):
    """``WikiLinks.for_object(obj, world)``, one per set of worlds per request
    (a card list renders hundreds of texts); the active worlds are read once."""
    cache = wiki_links_cache(context)
    if "worlds" not in cache:
        # Only the worlds the viewer may see: a private world's pages stay
        # labels for everyone else. The context's world is visible already.
        cache["worlds"] = list(
            World.objects.visible_to(_viewer(context)).filter(
                is_active=True, extension__isnull=False
            )
        )
    worlds = object_worlds(obj, world, worlds=cache["worlds"])
    key = tuple(w.pk for w in worlds)
    if key not in cache:
        cache[key] = WikiLinks(worlds=worlds)
    return cache[key]


@register.simple_tag(takes_context=True)
def wiki_markup(context, value, obj):
    """``value`` as Markdown (``phasesix_markup``) with its wiki tags linked
    across the context's world and ``obj``'s own worlds (WL1): the description
    of canon content such as an item."""
    if not value:
        return ""
    links = _wiki_links_for(context, obj, _context_world(context))
    return replace_wiki_tags(links.replace(phasesix_markup(value)), links.world)


def _context_world(context):
    """The context's world: ``world``, a ``campaign``'s world (its sidebars),
    else the brand's."""
    from apps.campaigns.models import Campaign
    from apps.worlds import resolve

    world = context.get("world")
    campaign = context.get("campaign")
    if world is None and isinstance(campaign, Campaign):
        world = resolve.campaign_world(campaign)
    if world is None:
        world = getattr(context.get("request"), "world", None)
    return world


@register.simple_tag(takes_context=True)
def wiki_text(context, value, obj=None):
    """Escape plain text and link its wiki tags for the world in the context.

    With ``obj`` (canon content such as a foe), the links resolve across the
    context's world and ``obj``'s own worlds, the context's first
    (``apps.worlds.wiki_links``, WL1). Widgets rendered through
    ``object_widget`` get ``world`` but no ``request``.
    """
    value = conditional_escape(value)
    if obj is None:
        world = context.get("world")
        if world is None:
            world = getattr(context.get("request"), "world", None)
    else:
        world = _context_world(context)
        links = _wiki_links_for(context, obj, world)
        value = links.replace(value)
        world = links.world
    return replace_wiki_tags(value, world)


def page_reader(context):
    """Who reads this render, for ``apps.worlds.shown``: its ``viewer``, a
    visitor without one, and nobody in particular (``NO_VIEWER``) where the
    context knows neither a request nor a user, such as the rulebook's PDF.
    One per request, so a list looks up each private world once."""
    cache = wiki_links_cache(context)
    if "reader" not in cache:
        if context.get("request") is None and "user" not in context:
            cache["reader"] = Reader(NO_VIEWER)
        else:
            cache["reader"] = Reader(viewer(context) or AnonymousUser())
    return cache["reader"]


@register.simple_tag(takes_context=True)
def shown_text(context, obj, wiki_links=None):
    """The text ``obj`` shows here as HTML with its wiki links: its own, else the
    opening of its wiki page, whose links resolve in the page's world. ``""``
    without any (``apps.worlds.shown``).

    A foe's own text is plain (``wiki_text``). A character's is Markdown: its
    template passes the ``wiki_links`` that resolve it."""
    text = obj.shown_text(page_reader(context))
    if text.page is None:
        if wiki_links is not None:
            return resolve_wiki_links(phasesix_markup(text.linked), wiki_links)
        return wiki_text(context, text.linked, obj)
    cache = wiki_links_cache(context)
    key = (text.page.world_id,)
    if key not in cache:
        cache[key] = WikiLinks(text.page.world)
    return cache[key].replace(conditional_escape(text.linked))


@register.simple_tag(takes_context=True)
def shown_unlinked_text(context, obj):
    """The text ``obj`` (a character) shows here as HTML, its wiki links as their
    labels: for print."""
    text = obj.shown_text(page_reader(context))
    if text.page is None:
        return phasesix_markup(strip_wiki_tags(text.plain))
    return conditional_escape(text.plain)


@register.simple_tag(takes_context=True)
def shown_plain_text(context, obj):
    """The text ``obj`` shows here for a page description: its own as it is
    stored, else the opening of its wiki page without markup. Not marked safe."""
    return obj.shown_text(page_reader(context)).plain


@register.simple_tag(takes_context=True)
def shown_image(context, obj, players_of=None):
    """The object whose image ``obj`` (a foe, a pet, an entity) shows here:
    itself, its wiki page or None. Use its ``image`` and focal point.

    ``players_of``, a campaign, asks for what all its players may see instead
    of the reader."""
    if obj is None or obj == "":
        return None
    reader = (
        Reader(NO_VIEWER, campaign=players_of) if players_of else page_reader(context)
    )
    return shown_image_owner(obj, reader)


@register.simple_tag
def latest_user_image(user):
    try:
        return (
            Character.objects.filter(created_by=user, image__isnull=False)
            .exclude(image="")
            .latest("id")
            .image
        )
    except Character.DoesNotExist:
        return None


@register.filter
def templates_for_world(qs, world):
    return qs.for_world(world) if world else qs


@register.filter
def multiply(value, arg):
    return value * arg


@register.simple_tag(takes_context=True)
def foe_page_url(context, foe):
    """The URL of ``foe``'s page (``rules:foe_detail``) if the reader can open it
    here: a canon foe of this brand's extensions, as the page shows them
    (``MaterialDetailView``). Homebrew foes have no page: ``""``."""
    from apps.rules.models import Extension

    if foe is None or foe.is_homebrew:
        return ""
    request = context.get("request")
    world = getattr(request, "world", None)
    visible = (
        Foe.objects.without_homebrew()
        .for_extensions(Extension.objects.for_world(world))
        .filter(pk=foe.pk)
        .exists()
    )
    return foe.get_absolute_url() if visible else ""
