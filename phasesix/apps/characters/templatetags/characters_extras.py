import re

from django.contrib.auth.models import AnonymousUser
from django.template import Library
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext

from apps.armory.models import WeaponModificationType
from apps.characters.models import CIVIC_SCORE_PER_STAR, CIVIC_STARS, civic_stars_for
from apps.rules.models import filter_for_extensions
from apps.rules.templatetags.rules_extras import viewer
from apps.worlds import resolve
from apps.worlds.models import World
from apps.worlds.wiki_links import WikiLinks

register = Library()

#: The tabs of the character panel (characters/includes/character_panel_sections.html), in their order:
#: key, sheet fragment (also its refresh event, ``refresh-character-<fragment>``), label, icon classes and
#: the ``sheet_section_context`` flag that shows the tab (None: always). The vehicles tab takes the
#: character's icon instead (``vehicle_tab_icon``).
PANEL_TABS = (
    ("combat", "combat", _("Combat"), "gi gi-lorc-crossed-swords", None),
    ("sheet", "character", _("Sheet"), "gi gi-delapouite-person", None),
    ("gear", "gear", _("Gear"), "gi gi-lorc-battle-gear", None),
    ("magic", "magic", _("Magic"), "gi gi-lorc-fairy-wand", "show_magic"),
    ("pantheon", "pantheon", _("Belief"), "gi gi-lorc-ankh", "show_pantheon"),
    (
        "body_modifications",
        "body_modifications",
        _("Body Modifications"),
        "gi gi-delapouite-cyber-eye",
        "show_body_modifications",
    ),
    ("horror", "horror", _("Horror"), "gi gi-lorc-monster-grasp", "show_horror"),
    (
        "vehicles",
        "vehicles",
        _("Vehicles"),
        "gi gi-delapouite-city-car",
        "show_vehicles",
    ),
    ("recipes", "recipes", _("Recipes"), "gi gi-lorc-potion-ball", "show_recipes"),
    ("notes", "notes", _("Notes"), "gi gi-delapouite-bookshelf", None),
)


@register.simple_tag
def vehicle_tab_icon(character):
    """The vehicle tab's icon classes: the character's world's or epoch's
    (``apps.vehicles.icons.vehicle_icon``)."""
    from apps.vehicles.icons import vehicle_icon

    return vehicle_icon(character)


@register.simple_tag(takes_context=True)
def panel_tabs(context, default="combat"):
    """The character panel's tabs the character's extensions enable, ``default``
    (a key of ``PANEL_TABS``) active: the table opens on combat, the campaign
    page on the sheet. Each a dict with key, fragment, label, icon, active."""
    tabs = [
        {"key": key, "fragment": fragment, "label": label, "icon": icon}
        for key, fragment, label, icon, flag in PANEL_TABS
        if flag is None or context.get(flag)
    ]
    character = context.get("object")
    for tab in tabs:
        if tab["key"] == "vehicles" and character is not None:
            tab["icon"] = vehicle_tab_icon(character)
    keys = {tab["key"] for tab in tabs}
    active = default if default in keys else tabs[0]["key"]
    for tab in tabs:
        tab["active"] = tab["key"] == active
    return tabs


@register.inclusion_tag("characters/_arcana_display.html")
def arcana_display(character):
    return {"character": character}


@register.inclusion_tag("characters/_dice_display.html")
def dice_display(character):
    return {"character": character}


@register.inclusion_tag("characters/_wound_display.html")
def wound_display(character):
    return {"character": character}


@register.inclusion_tag("characters/_civic_display.html")
def civic_display(character, large=False, compact=False):
    """The civic score's stars over a meter of five segments, one per star: a
    segment fills with its 20 points, and a star lights as soon as its
    segment holds any (``Character.civic_stars`` rounds up). ``compact``
    leaves the meter out (the page header's chip)."""
    score = character.civic_score
    per_star = CIVIC_SCORE_PER_STAR
    segments = [
        {
            "lit": score > number * per_star,
            "fill": min(per_star, max(0, score - number * per_star)) * 100 // per_star,
        }
        for number in range(CIVIC_STARS)
    ]
    return {
        "score": score,
        "stars": civic_stars_for(score),
        "max_stars": CIVIC_STARS,
        "segments": segments,
        "large": large,
        "compact": compact,
    }


def _use_protection_icons(context):
    request = context.get("request")
    user = getattr(request, "user", None) if request else None
    if user and getattr(user, "is_authenticated", False):
        try:
            return user.profile.settings_protection_display == "G"
        except Exception:
            return False
    return False


def _render_protection_symbol(show_icon, icon_class, color_class, letter, title, size):
    """One protection token: its icon or its letter, named by ``title``. Every
    part is escaped, the kind's name and letter come from the database."""
    base_classes = f"{size} {color_class}".strip()
    if show_icon:
        return format_html(
            '<i class="{} {}" title="{}"></i>', base_classes, icon_class, title
        )
    return format_html(
        '<span class="{} fw-bold align-middle" title="{}">{}</span>',
        base_classes,
        title,
        letter,
    )


@register.simple_tag(takes_context=True)
def protection_type_symbol(
    context, protection_type, size_class="fs-2", color_class=None
):
    show_icon = _use_protection_icons(context)
    letter = (protection_type.letter or protection_type.name[:1]).upper()
    return _render_protection_symbol(
        show_icon,
        protection_type.icon_class,
        color_class or protection_type.color_class,
        letter,
        protection_type.name,
        size_class,
    )


@register.simple_tag
def innate_protection_letter():
    """The letter of the innate (base) protection's shields: one no protection
    type uses (B is Blutungsschutz, bleeding protection; RB4)."""
    return pgettext("innate protection letter", "I")


@register.simple_tag(takes_context=True)
def protection_symbol(
    context, icon_class, color_class, letter="P", title="", size_class="fs-2"
):
    """
    Generic symbol renderer for protection that does not come from ProtectionType (e.g., base protection).
    """
    show_icon = _use_protection_icons(context)
    return _render_protection_symbol(
        show_icon, icon_class, color_class, letter.upper(), title, size_class
    )


def protection_counts(character):
    """The character's protection tokens counted per kind: ``{"base": n, "kinds":
    [{"type": protection type, "available": n, "used": n}, ...]}``, the kinds in
    the order of ``total_protection_available``, and the number of all tokens."""
    kinds = {}
    for row in character.total_protection_available:
        protection_type = row["riot_gear_protection"].protection_type
        kind = kinds.setdefault(
            protection_type.pk, {"type": protection_type, "available": 0, "used": 0}
        )
        kind["available"] += row["available_protection"]
        kind["used"] += row["used_protection"]
    base = character.base_protection
    total = base + sum(kind["available"] + kind["used"] for kind in kinds.values())
    return {"base": base, "kinds": list(kinds.values())}, total


@register.inclusion_tag("characters/_protection_display.html", takes_context=True)
def protection_display(context, character, count_beyond=None):
    """The character's protection tokens. With more than ``count_beyond`` of them,
    one token per kind with its count instead (the status row's protection tile:
    a heavily armoured character would make the whole row tall)."""
    counts = None
    if count_beyond is not None:
        counts, total = protection_counts(character)
        if total <= count_beyond:
            counts = None
    context.update({"character": character, "protection_counts": counts})
    return context


@register.simple_tag
def color_value_span(value, max_value, invert=False, algebraic_sign=False):
    try:
        value = int(value)
        max_value = int(max_value)
    except (TypeError, ValueError):
        return mark_safe(value)
    color_classes = [80, 60, 40, 20, 0, -20, -40, -60]
    display_value = value

    if invert:
        value = max_value - value

    try:
        p = (value * 100) / max_value
    except ZeroDivisionError:  # max_value == 0
        p = 0

    p = 100 if p > 100 else p

    for color_class in color_classes:
        if p >= color_class:
            break
    else:
        color_class = 0
    color_class = f"p{color_class}" if p >= 0 else f"n{abs(color_class)}"

    if algebraic_sign and value > 0:
        display_value = f"+{display_value}"

    return mark_safe(f'<span class="color-{color_class}">{display_value}</span>')


@register.filter
def value_for_attack_mode(character_weapon, attack_mode):
    return character_weapon.value_for_attack_mode(attack_mode)


@register.simple_tag
def display_modifications(character_weapon, identifier):
    if isinstance(character_weapon, FillProxyModel):
        return ""
    res = ""
    try:
        keyword = character_weapon.modified_keywords[identifier]
        res += "<span title='{}' class='text-success'>{}</span>".format(
            keyword["name"],
            keyword["value"],
        )
    except KeyError:
        return mark_safe(res)
    return mark_safe(res)


@register.simple_tag
def has_extensions(template, extensions):
    for e in template.extensions.all():
        if e in extensions or e.is_mandatory:
            return True
    return False


@register.filter
def for_extensions(queryset, extension_queryset):
    return filter_for_extensions(queryset, extension_queryset)


@register.simple_tag
def weaponmodification_type_valid_for_weapon(wmt, weapon):
    for wm in wmt.weaponmodification_set.all():
        if weapon.type in wm.available_for_weapon_types.all():
            return True
    return False


@register.simple_tag
def has_valid_weaponmodifications(weapon, character):
    for wmt in WeaponModificationType.objects.for_extensions(character.extensions):
        for wm in wmt.weaponmodification_set.all():
            if weapon.type in wm.available_for_weapon_types.all():
                return True
    return False


@register.simple_tag
def template_category_string(character, template_category, end="<br>"):
    """The character's three cheapest templates of a category. Reads them from
    ``Character.objects.for_list_widget(template_category)`` when loaded."""
    tc = getattr(character, f"templates_of_category_{template_category}", None)
    if tc is None:
        tc = (
            character.charactertemplate_set.filter(
                template__category__id=template_category
            )
            .select_related("template")
            .order_by("template__cost", "template_id")
        )
    tc = list(tc[:3])
    if tc:
        return format_html(
            "<small><span>{}</span></small>{}",
            ", ".join(str(t.template) for t in tc),
            mark_safe(end),
        )
    return ""


@register.filter
def to_range(value):
    if value:
        return range(int(value))
    return []


@register.filter
def open_slots(maximum, used):
    """Range over the unused slots, e.g. contacts still available to a character."""
    try:
        return range(max(int(maximum) - int(used), 0))
    except (TypeError, ValueError):
        return []


@register.filter
def status_effect_value(status_effect, character):
    from apps.characters.models import CharacterStatusEffect

    try:
        obj = CharacterStatusEffect.objects.get(
            character=character, status_effect=status_effect
        )
        return obj.value
    except CharacterStatusEffect.DoesNotExist:
        return 0


@register.simple_tag
def character_knowledge_skill_value(character, knowledge):
    from apps.characters.models import CharacterSkill

    try:
        return character.characterskill_set.get(skill=knowledge.skill).value
    except (CharacterSkill.DoesNotExist, AttributeError):
        return 0


@register.simple_tag
def character_knowledge_value(character, knowledge):
    """The knowledge's dice (``Character.knowledge_breakdown``), None when no
    source gives the character this knowledge."""
    if knowledge not in character.knowledge_dict():
        return None
    return character.knowledge_breakdown(knowledge).total


@register.simple_tag
def character_attribute_value(character, attribute):
    return character.characterattribute_set.get(attribute=attribute).value


@register.simple_tag
def character_skill_value(character, skill):
    return character.characterskill_set.get(skill=skill).value


@register.simple_tag
def currency_quantities(character):
    """``Character.currency_quantities``: every unit with its quantity."""
    return character.currency_quantities()


@register.filter
def currency_quantity(object, currency_map_unit):
    return object.currency_quantity(currency_map_unit)


@register.simple_tag
def currency_input_value(character, currency_map_unit, typed_quantities=None):
    """What the currency form shows for a unit: the text typed into a refused
    save (``typed_quantities``, unit id -> text), else the stored quantity."""
    if typed_quantities and currency_map_unit.id in typed_quantities:
        return typed_quantities[currency_map_unit.id]
    return character.currency_quantity(currency_map_unit)


@register.simple_tag
def character_notes(character, user):
    if character.may_edit(user):
        return character.characternote_set.all()
    return character.characternote_set.filter(is_private=False)


@register.simple_tag
def viewable_campaign(character, user):
    """``Character.viewable_campaign``: the campaign only for those who may view it."""
    return character.viewable_campaign(user)


@register.simple_tag(takes_context=True)
def character_wiki_links(context, character):
    """The ``WikiLinks`` of the character's world, for its notes, backstory
    and contacts. Only for a viewer who may see the world
    (``World.objects.visible_to``): anyone else gets the labels, so a public
    sheet never names a private world's pages."""
    world = resolve.character_world(character)
    if world is not None:
        user = viewer(context) or AnonymousUser()
        if not World.objects.visible_to(user).filter(pk=world.pk).exists():
            world = None
    return WikiLinks(world)


@register.filter
def has_knowledge(character, knowledge):
    return character.knowledge_dict().get(knowledge, None) is not None


@register.filter
def for_world(qs, world):
    return qs.for_world(world)


# Character Sheet PDF


class FillProxyModel:
    def __getitem__(self, item):
        return "⠀"  # Unicode U+2800 invisible space

    def __getattr__(self, item):
        return "⠀"  # Unicode U+2800 invisible space


@register.filter
def cap_and_fill_queryset_to(qs, max_length):
    result = list(qs)[:max_length]
    while len(result) < max_length:
        result.append(FillProxyModel())
    return result


@register.filter
def fill_queryset_to(qs, max_length):
    result = list(qs)
    while len(result) < max_length:
        result.append(FillProxyModel())
    return result


# Breakdown entries (sidebar/_breakdown.html, _breakdown_group.html): per kind the
# sigil's game icon, the caption and the sidebar of the source row.
BREAKDOWN_KIND_ICONS = {
    "base": "gi-delapouite-cube",
    "lineage": "gi-lorc-dna1",
    "lineage_template": "gi-delapouite-family-tree",
    "template": "gi-lorc-scroll-unfurled",
    "riot_gear": "gi-delapouite-chest-armor",
    "quirk": "gi-lorc-monster-grasp",
    "body_modification": "gi-delapouite-cyber-eye",
    "attribute": "gi-delapouite-muscular-torso",
    "skill": "gi-lorc-brain",
    "manual": "gi-lorc-quill",
    "encumbrance": "gi-delapouite-weight",
}
BREAKDOWN_KIND_LABELS = {
    "base": _("Base value"),
    "lineage": _("Lineage"),
    "lineage_template": _("Lineage template"),
    "template": _("Character template"),
    "riot_gear": _("Riot gear"),
    "quirk": _("Quirk"),
    "body_modification": _("Body modification"),
    "attribute": _("Attribute"),
    "skill": _("Skill"),
    "manual": _("Manual adjustment"),
    "encumbrance": _("Encumbrance"),
}
BREAKDOWN_SOURCE_SIDEBARS = {
    "template": "template",
    "lineage_template": "template",
    "riot_gear": "riot_gear",
    "encumbrance": "riot_gear",
    "quirk": "quirk",
    "body_modification": "body_modification",
    "attribute": "attribute",
    "skill": "skill",
}


@register.filter
def breakdown_kind_icon(kind):
    return BREAKDOWN_KIND_ICONS.get(kind, "gi-lorc-cog")


@register.filter
def breakdown_kind_label(kind):
    return str(BREAKDOWN_KIND_LABELS.get(kind, _("Other")))


@register.filter
def breakdown_source_url(entry):
    """The sidebar of the row an entry comes from, or "" without one."""
    sidebar = BREAKDOWN_SOURCE_SIDEBARS.get(entry.kind)
    if entry.source is None or sidebar is None:
        return ""
    return reverse(
        "characters:xhr_sidebar",
        kwargs={"pk": entry.source.pk, "sidebar_template": sidebar},
    )


@register.filter
def signed_amount(value, unsigned_when_positive=False):
    """``+2``, ``−1`` (a real minus) or ``0``; with the argument a positive
    number has no sign, as the first line of a sum or a total."""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return value
    if value < 0:
        return f"−{-value}"
    if value > 0 and not unsigned_when_positive:
        return f"+{value}"
    return str(value)


@register.filter
def compact_breakdowns(items):
    """The ``BreakdownItem``s with one source or none (they share one card)."""
    return [item for item in items if item.compact]


@register.filter
def full_breakdowns(items):
    """The ``BreakdownItem``s with several sources (a section each)."""
    return [item for item in items if not item.compact]


@register.simple_tag
def max_currency_quantity():
    """The largest quantity of one currency unit the currency form accepts."""
    from apps.characters.views.counters import MAX_CURRENCY_QUANTITY

    return MAX_CURRENCY_QUANTITY


# The numbers of dice the custom roll offers with one tap (sidebar/_custom_roll.html).
CUSTOM_ROLL_PICKS = (2, 3, 4, 5, 6, 8, 10, 12)


@register.simple_tag
def custom_roll_picks():
    return CUSTOM_ROLL_PICKS


@register.simple_tag
def shields_ready(character):
    """The protection points a character can spend now: the innate shields of the
    base protection and the unspent ones of the equipped riot gear."""
    gear = sum(
        total["available_protection"] for total in character.total_protection_available
    )
    return max(character.base_protection, 0) + gear


DICE_NOTATION_RE = re.compile(r"(?<![A-Za-z])(\d*)d(\d+)")


@register.filter
def dice_label(roll):
    """A roll string such as "2d6+1" as the page's language writes it ("2W6+1" in
    German), for the label only: the roll sent to the server keeps its "d"."""
    die = pgettext("dice notation, the d of 2d6", "d")
    return DICE_NOTATION_RE.sub(lambda match: f"{match[1]}{die}{match[2]}", str(roll))


@register.simple_tag
def sheet_shadows(character):
    """The sheet tab's shadows, actives first (``apps.characters.sheet_tab``)."""
    from apps.characters.sheet_tab import sheet_shadows as shadows

    return shadows(character)


@register.simple_tag
def combat_shadows(character):
    """The combat tab's shadows (``apps.characters.sheet_tab``)."""
    from apps.characters.sheet_tab import combat_shadows as shadows

    return shadows(character)


@register.simple_tag
def sheet_knowledge(character):
    """The sheet tab's knowledge rows (``apps.characters.sheet_tab``)."""
    from apps.characters.sheet_tab import sheet_knowledge as knowledge

    return knowledge(character)


@register.filter
def shadow_usage(rules):
    """How often a shadow may be used, read from its rules (``sheet_tab.usage_limit``)."""
    from apps.characters.sheet_tab import usage_limit

    return usage_limit(rules)


@register.filter
def machinery_effects(machinery):
    """``Handling -1, Normaler Schutz +2``: what vehicle machinery changes
    (``apps.characters.vehicle_sheet.machinery_effects``)."""
    from apps.characters.vehicle_sheet import machinery_effects as effects

    return ", ".join(f"{label} {amount:+d}" for label, amount in effects(machinery))
