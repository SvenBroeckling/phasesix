"""The campaign's homebrew, grouped by object type for the homebrew tab."""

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
