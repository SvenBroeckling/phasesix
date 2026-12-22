"""The campaign's homebrew, grouped by object type for the homebrew tab."""

from django.core.exceptions import FieldDoesNotExist
from django.db import transaction
from django.http import Http404
from django.urls import reverse
from django.utils.translation import gettext, ngettext_lazy
from django.utils.translation import gettext_lazy as _

from apps.homebrew.visibility import (
    ShownBecause,
    shown_to_players,
    with_player_visibility,
)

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
    "homebrew_rules_template_set": (
        ("category",),
        ("templatemodifier_set", "world_images"),
    ),
    "homebrew_horror_quirk_set": (("category",), ("quirkmodifier_set",)),
    "homebrew_worlds_language_set": (("group",), ()),
    "homebrew_rules_foe_set": (
        ("type",),
        (
            "resistances",
            "weaknesses",
            "foeaction_set",
            "foefeature_set",
            "foeprotection_set__protection_type",
        ),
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


def homebrew_sections(campaign, secrets=False):
    """Every homebrew type with the campaign's objects of that type, as the
    viewer may see them.

    Each section carries ``objects`` (possibly empty), so the game master can
    offer creating any type while readers only see the filled sections.

    Without ``secrets`` (players, visitors of a public campaign, invite-link
    holders, the game master's player preview) only what players see
    (``apps.homebrew.visibility.shown_to_players``). With ``secrets`` (the
    game master, ``sees_campaign_secrets``) every object, each annotated by
    ``with_player_visibility``: ``shown_to_players``, ``shown_because`` (a
    ``ShownBecause`` value or None), ``revealed_in_scene`` and
    ``held_by_player_character``; ``visible_to_players`` is the flag itself.
    The game master's objects also get ``shown_because_label`` and
    ``visibility_url`` (``campaigns:xhr_homebrew_visibility``, None where the
    flag decides nothing: canon content and what a player brewed), and each
    section its ``visibility_url`` for showing or hiding all of it,
    ``hidden_count`` (what "Show all" shows), ``hideable_count`` (what "Hide
    all" hides) and ``in_scene_count`` (foes a scene shows).

    A section's child rows (a foe's actions, a template's modifiers) come
    with their object and are never filtered by the rule.
    """
    sections = []
    for related_name, object_type, title, create_label, icon in HOMEBREW_TYPES:
        queryset = _queryset(campaign, related_name)
        if secrets:
            queryset = with_player_visibility(queryset, campaign)
        else:
            queryset = shown_to_players(queryset, campaign)
        objects = list(queryset)
        section = {
            "key": object_type,
            "title": title,
            "create_label": create_label,
            "icon": icon,
            "objects": objects,
        }
        if secrets:
            for obj in objects:
                _annotate_for_game_master(obj, campaign, object_type)
            section["visibility_url"] = reverse(
                "campaigns:xhr_homebrew_section_visibility",
                kwargs={"pk": campaign.pk, "object_type": object_type},
            )
            section["hidden_count"] = sum(
                1 for obj in objects if not obj.shown_to_players
            )
            # What "Hide all" changes: objects shown by their switch or a
            # scene (held and player-brewed ones stay shown), and of those
            # the foes a scene shows, whose links it hides too.
            section["hideable_count"] = sum(
                1
                for obj in objects
                if obj.shown_because in (ShownBecause.FLAG, ShownBecause.SCENE)
            )
            section["in_scene_count"] = sum(
                1 for obj in objects if obj.revealed_in_scene
            )
        sections.append(section)
    return sections


def _annotate_for_game_master(obj, campaign, object_type):
    reason = obj.shown_because
    obj.shown_because_label = ShownBecause(reason).label if reason else None
    switchable = obj.is_homebrew and reason != ShownBecause.PLAYER_BREWED
    obj.visibility_url = (
        reverse(
            "campaigns:xhr_homebrew_visibility",
            kwargs={
                "pk": campaign.pk,
                "object_type": object_type,
                "homebrew_pk": obj.pk,
            },
        )
        if switchable
        else None
    )


#: What the game master is told when hiding leaves an object shown, by reason.
STILL_SHOWN = {
    ShownBecause.PLAYER_BREWED: _(
        "A player brewed it, so the players see it whatever you choose."
    ),
    ShownBecause.SCENE: _("A scene shows it, so the players still see it."),
    ShownBecause.HELD: _(
        "A player character holds it, so the players still see it. It is hidden "
        "again once no player character holds it."
    ),
}


def set_homebrew_visibility(campaign, queryset, visible, section=False):
    """Show (``visible=True``) or hide (False) the objects of ``queryset`` to
    ``campaign``'s players; ``None`` switches by what players see now (the
    register's eye): what they see is hidden, what they don't is shown.

    ``queryset`` is the campaign's homebrew of one type (``campaign_homebrew``).
    A section leaves out what a player brewed: the flag decides nothing for
    it. Showing a section switches on only what players do not see yet: an
    object a scene or a player character already shows keeps its flag, so
    it is hidden again once the scene or the character lets go of it (its
    card offers no switch either). Hiding a foe also hides its scene links
    in the campaign's plot, otherwise the scenes would keep showing it;
    showing leaves the links as they are. An object players still see after hiding (a player brewed it,
    a player character holds it) keeps its flag off and says why.

    Returns one dict per object: ``id``, ``visible_to_players`` (the flag),
    ``shown_to_players``, ``shown_because`` (a ``ShownBecause`` value or
    None), ``shown_because_label`` and ``message`` (why hiding did not hide
    it, else None).
    """
    from apps.plots.models import PlotElementFoe
    from apps.rules.models import Foe

    model = queryset.model
    reasons = {
        pk: reason
        for pk, reason in with_player_visibility(queryset, campaign).values_list(
            "pk", "shown_because"
        )
        # (Filtered here: excluding on the annotation would drop the hidden
        # objects too, whose reason is NULL.)
        if not (section and reason == ShownBecause.PLAYER_BREWED)
        and not (section and visible and reason is not None)
    }
    pks = list(reasons)
    with transaction.atomic():
        rows = dict(
            model._base_manager.select_for_update()
            .filter(pk__in=pks)
            .values_list("pk", "visible_to_players")
        )
        if visible is None:
            # By the effective state, not the flag: an object a player
            # character holds is shown with its flag off, and the eye that
            # shows it open must hide it (and say why it stays shown).
            shown = [pk for pk in rows if reasons.get(pk) is None]
            hidden = [pk for pk in rows if reasons.get(pk) is not None]
        else:
            shown, hidden = (list(rows), []) if visible else ([], list(rows))
        model._base_manager.filter(pk__in=shown).update(visible_to_players=True)
        model._base_manager.filter(pk__in=hidden).update(visible_to_players=False)
        if model is Foe and hidden:
            PlotElementFoe.objects.filter(
                foe_id__in=hidden, plotelement__plot__campaign=campaign
            ).update(is_visible=False)
    states = []
    result = with_player_visibility(
        model._base_manager.filter(pk__in=list(rows)).order_by("pk"), campaign
    )
    for pk, flag, reason in result.values_list(
        "pk", "visible_to_players", "shown_because"
    ):
        reason = ShownBecause(reason) if reason else None
        message = None
        if reason and not flag and pk in hidden:
            message = STILL_SHOWN.get(reason)
        states.append(
            {
                "id": pk,
                "visible_to_players": flag,
                "shown_to_players": reason is not None,
                "shown_because": reason.value if reason else None,
                "shown_because_label": str(reason.label) if reason else None,
                "message": str(message) if message else None,
            }
        )
    return states


def homebrew_model(object_type):
    """The model of the homebrew tab's ``object_type``, or 404."""
    from apps.characters.character_objects import get_character_object_class

    if object_type not in {t[1] for t in HOMEBREW_TYPES}:
        raise Http404("Unknown homebrew type")
    return get_character_object_class(object_type).child_model


def campaign_homebrew(campaign, object_type):
    """The objects of ``object_type`` the game master may edit and delete.

    The campaign's own homebrew, whoever brewed it, hidden objects included
    (for the game master's views alone); canon content that came from the
    campaign and other campaigns' homebrew are not in it.
    """
    return homebrew_model(object_type).objects.homebrew_with_secrets(campaign)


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
#: keywords, a template's modifiers, ...) go with it unmentioned.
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
    ("campaigns.Campaign", "forbidden_templates"): ngettext_lazy(
        "It leaves the forbidden templates of %(count)s campaign.",
        "It leaves the forbidden templates of %(count)s campaigns.",
        "count",
    ),
}


#: What the delete modal says about the table tokens of a deleted foe (or character,
#: pet, vehicle). They link it by ``TableObject.source``, no foreign key, so
#: ``DELETE_EFFECTS`` can't find them.
TOKEN_EFFECT = ngettext_lazy(
    "%(count)s table token is no longer linked to it.",
    "%(count)s table tokens are no longer linked to it.",
    "count",
)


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
    # A template's own link, so no relation above: a lineage loses a variant.
    lineage = getattr(obj, "variant_of", None)
    if lineage is not None:
        effects.append(
            gettext("The lineage %(lineage)s loses it as a variant.")
            % {"lineage": lineage}
        )
    from apps.table_phasesix import bridge

    if bridge.kind_of(obj) is not None:
        count = bridge.objects_of(obj).count()
        if count:
            effects.append(TOKEN_EFFECT % {"count": count})
    return effects
