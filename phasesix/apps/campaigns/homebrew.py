"""The campaign's homebrew, grouped by object type for the homebrew tab."""

from django.core.exceptions import FieldDoesNotExist
from django.http import Http404
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext_lazy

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


#: Rows outside the characters app that deleting a homebrew object deletes or
#: empties, by ``(model label, field pointing at it)``, with what the delete
#: modal says about them. The object's own parts (a foe's actions, a weapon's
#: keywords, a template's own requirements, ...) go with it unmentioned.
DELETE_EFFECTS = {
    ("plots.PlotElementFoe", "foe"): ngettext_lazy(
        "It is taken out of %(count)s plot part.",
        "It is taken out of %(count)s plot parts.",
        "count",
    ),
    ("plots.PlotFoe", "foe"): ngettext_lazy(
        "It is taken out of %(count)s plot.",
        "It is taken out of %(count)s plots.",
        "count",
    ),
    ("table.TableObject", "foe"): ngettext_lazy(
        "%(count)s table token is no longer linked to it.",
        "%(count)s table tokens are no longer linked to it.",
        "count",
    ),
    ("potions.RecipeIngredient", "ingredient"): ngettext_lazy(
        "%(count)s recipe loses it as an ingredient.",
        "%(count)s recipes lose it as an ingredient.",
        "count",
    ),
    ("vehicles.VehicleMachinery", "item"): ngettext_lazy(
        "%(count)s piece of vehicle machinery loses it.",
        "%(count)s pieces of vehicle machinery lose it.",
        "count",
    ),
    ("vehicles.VehicleMachinery", "weapon"): ngettext_lazy(
        "%(count)s piece of vehicle machinery loses it as its weapon.",
        "%(count)s pieces of vehicle machinery lose it as their weapon.",
        "count",
    ),
    ("rules.TemplateRequirement", "required_template"): ngettext_lazy(
        "%(count)s other template no longer requires it.",
        "%(count)s other templates no longer require it.",
        "count",
    ),
    ("rules.Lineage", "template"): ngettext_lazy(
        "%(count)s lineage loses it as its template.",
        "%(count)s lineages lose it as their template.",
        "count",
    ),
    ("campaigns.Campaign", "forbidden_templates"): ngettext_lazy(
        "It leaves the forbidden templates of %(count)s campaign.",
        "It leaves the forbidden templates of %(count)s campaigns.",
        "count",
    ),
}


def delete_effects(obj):
    """What deleting ``obj`` changes elsewhere, as sentences for the modal.

    Only the ``DELETE_EFFECTS`` that apply: each counts the rows that point
    at ``obj`` and is left out without any.
    """
    effects = []
    for relation in obj._meta.related_objects:
        model = relation.related_model
        text = DELETE_EFFECTS.get((model._meta.label, relation.field.name))
        if text is None:
            continue
        count = model.objects.filter(**{relation.field.name: obj}).count()
        if count:
            effects.append(text % {"count": count})
    return effects
