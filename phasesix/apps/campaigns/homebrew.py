"""The campaign's homebrew, grouped by object type for the homebrew tab."""

from django.core.exceptions import FieldDoesNotExist
from django.http import Http404
from django.utils.translation import gettext_lazy as _

#: (related name on Campaign, character object type, section title, create label, Game Icon)
HOMEBREW_TYPES = (
    ("homebrew_armory_item_set", "item", _("Items"), _("Item"), "gi-lorc-swap-bag"),
    (
        "homebrew_armory_weapon_set",
        "weapon",
        _("Weapons"),
        _("Weapon"),
        "gi-delapouite-axe-sword",
    ),
    (
        "homebrew_armory_riotgear_set",
        "riot_gear",
        _("Armor"),
        _("Armor"),
        "gi-lorc-breastplate",
    ),
    (
        "homebrew_magic_basespell_set",
        "spell",
        _("Spells"),
        _("Spell"),
        "gi-lorc-fairy-wand",
    ),
    (
        "homebrew_rules_template_set",
        "template",
        _("Templates"),
        _("Template"),
        "gi-lorc-scroll-unfurled",
    ),
    ("homebrew_horror_quirk_set", "quirk", _("Quirks"), _("Quirk"), "gi-lorc-brain"),
    (
        "homebrew_worlds_language_set",
        "language",
        _("Languages"),
        _("Language"),
        "gi-lorc-conversation",
    ),
    ("homebrew_rules_foe_set", "foe", _("Foes"), _("Foe"), "gi-lorc-wolf-head"),
)


#: What each type's card widget reads, loaded up front instead of once per card.
_RELATED = {
    "homebrew_armory_item_set": (("type",), ()),
    "homebrew_armory_weapon_set": (
        ("type",),
        ("weaponkeyword_set__keyword", "attack_modes"),
    ),
    "homebrew_armory_riotgear_set": (
        ("type",),
        ("riotgearprotection_set__protection_type", "riotgearmodifier_set"),
    ),
    "homebrew_magic_basespell_set": (
        ("type__reference_attribute", "variant", "origin", "shape"),
        (),
    ),
    "homebrew_rules_template_set": (("category",), ("templatemodifier_set",)),
    "homebrew_horror_quirk_set": (("category",), ("quirkmodifier_set",)),
    "homebrew_worlds_language_set": (("group",), ()),
    "homebrew_rules_foe_set": (
        ("type",),
        ("resistances", "weaknesses", "foeaction_set"),
    ),
}


def _queryset(campaign, related_name):
    queryset = getattr(campaign, related_name).select_related("homebrew_character")
    fields = {f.name for f in queryset.model._meta.get_fields()}
    if "created_by" in fields:
        queryset = queryset.select_related("created_by__profile")
    if "extensions" in fields:
        queryset = queryset.prefetch_related("extensions")
    select, prefetch = _RELATED[related_name]
    return queryset.select_related(*select).prefetch_related(*prefetch)


def homebrew_sections(campaign):
    """Every homebrew type with the campaign's objects of that type.

    Each section carries ``objects`` (possibly empty), so the game master can
    offer creating any type while readers only see the filled sections.
    """
    sections = []
    for related_name, object_type, title, create_label, icon in HOMEBREW_TYPES:
        sections.append(
            {
                "key": object_type,
                "title": title,
                "create_label": create_label,
                "icon": icon,
                "objects": list(_queryset(campaign, related_name)),
            }
        )
    return sections


def homebrew_model(object_type):
    """The model of the homebrew tab's ``object_type``, or 404."""
    from apps.characters.character_objects import get_character_object_class

    if object_type not in {t[1] for t in HOMEBREW_TYPES}:
        raise Http404("Unknown homebrew type")
    return get_character_object_class(object_type).child_model


def campaign_homebrew(campaign, object_type):
    """The objects of ``object_type`` the game master may edit and delete.

    The campaign's own homebrew, whoever brewed it; canon content that came
    from the campaign and other campaigns' homebrew are not in it.
    """
    return homebrew_model(object_type).objects.homebrew(campaign=campaign)


def characters_using(obj):
    """The characters whose sheet holds ``obj``, by name.

    Every row of the characters app that points at ``obj`` (a carried item,
    a learned spell, a contact's occupation, ...) belongs to a character;
    deleting ``obj`` would delete or empty that row.
    """
    from apps.characters.models import Character

    ids = set()
    for relation in obj._meta.related_objects:
        model = relation.related_model
        if relation.many_to_many or model._meta.app_label != "characters":
            continue
        rows = model.objects.filter(**{relation.field.name: obj})
        if model is Character:
            ids.update(rows.values_list("pk", flat=True))
            continue
        try:
            model._meta.get_field("character")
        except FieldDoesNotExist:
            continue
        ids.update(rows.values_list("character_id", flat=True))
    return Character.objects.filter(pk__in=ids).order_by("name")
