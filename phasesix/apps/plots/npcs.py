"""Minimal NPCs for a plot, made from a name, a role and a note."""

from django.db import transaction
from django.db.models import Count
from django.utils.translation import gettext_lazy as _

from apps.armory.models import CurrencyMap, CurrencyMapUnit
from apps.characters.models import (
    Character,
    CharacterAttribute,
    CharacterSkill,
    Pronoun,
)
from apps.homebrew.models import exclude_foreign_homebrew
from apps.rules.models import Attribute, Extension, Lineage, Skill

# Suggestions for the role field; any other text is fine too.
NPC_ROLE_SUGGESTIONS = (
    _("Antagonist"),
    _("Ally"),
    _("Quest giver"),
    _("Rival"),
    _("Informant"),
    _("Mentor"),
)


def quick_npc_description(role="", note=""):
    """The NPC's description: the role in bold, then the note (Markdown)."""
    parts = []
    if role:
        parts.append(f"**{role}**")
    if note:
        parts.append(note)
    return "\n\n".join(parts)


def _plot_extensions(plot):
    """The world, epoch and extensions of the plot and of its campaign."""
    ids = {plot.world_extension_id, plot.epoch_extension_id}
    ids.update(plot.extensions.values_list("id", flat=True))
    if plot.campaign_id:
        ids.update(plot.campaign.extensions.values_list("id", flat=True))
    return Extension.objects.filter(id__in=ids)


def _currency_map(plot):
    if plot.campaign_id:
        return plot.campaign.currency_map
    return (
        plot.world_extension.currency_map or CurrencyMap.objects.order_by("id").first()
    )


def default_pronoun():
    """The pronoun of a quick NPC created without one."""
    return Pronoun.objects.order_by("id").first()


def plot_lineages(plot):
    """The lineages an NPC of ``plot`` may have, NPC-only ones and the
    campaign's homebrew included, hidden ones too: only the plot's editors
    create its NPCs."""
    lineages = Lineage.objects.for_extensions(_plot_extensions(plot)).distinct()
    return exclude_foreign_homebrew(lineages, campaign=plot.campaign, secrets=True)


def default_lineage(plot):
    """The lineage of a quick NPC created without one: the first playable one."""
    return (
        plot_lineages(plot).playable().order_by("id").first()
        or Lineage.objects.playable().order_by("id").first()
        or Lineage.objects.order_by("id").first()
    )


def plot_variants(plot, lineage, pregen=False):
    """The variants an NPC of ``plot`` with ``lineage`` may have, by id. A
    predefined character is a player's later, so it gets no NPC-only ones."""
    return lineage.variants_on_offer(
        _plot_extensions(plot),
        for_npc=not pregen,
        campaign=plot.campaign,
        plot=plot,
        secrets=True,
    )


def variant_choices(plot, pregen=False):
    """``{lineage: [variants]}`` of the plot's lineages with several variants on
    offer (``plot_variants``): for these somebody has to choose."""
    several = (
        Lineage.objects.filter(pk__in=plot_lineages(plot).values("pk"))
        .annotate(variant_count=Count("variants"))
        .filter(variant_count__gt=1)
        .order_by("pk")
    )
    found = {lineage: list(plot_variants(plot, lineage, pregen)) for lineage in several}
    return {lineage: variants for lineage, variants in found.items() if variants[1:]}


@transaction.atomic
def create_quick_npc(
    plot,
    created_by,
    name,
    role="",
    note="",
    element=None,
    pronoun=None,
    size=None,
    weight=None,
    lineage=None,
    variant=None,
    is_pregen=False,
):
    """Create a bare NPC that belongs to ``plot``, and link it to ``element``.

    With ``is_pregen`` it is one of the plot's predefined characters instead,
    which no element links.

    Follows character creation (``CreateCharacterDataView.form_valid``) with
    defaults for what a quick NPC does not ask for: the first playable lineage
    of the plot's extensions unless ``lineage`` is given (NPC-only lineages
    are fine), the lineage's first variant on offer unless ``variant`` is given
    (one of ``plot_variants``), the first pronoun unless ``pronoun`` is given, the campaign's
    currency without money.
    The NPC is the plot's own copy (``character.plot``), so its campaign is
    the plot's campaign. A new link to ``element`` is hidden from players.
    """
    extensions = _plot_extensions(plot)
    lineage = lineage or default_lineage(plot)
    currency_map = _currency_map(plot)
    npc = Character.objects.create(
        name=name,
        description=quick_npc_description(role, note),
        lineage=lineage,
        health=lineage.base_max_health,
        arcana=lineage.base_max_arcana,
        pronoun=pronoun or default_pronoun(),
        size=size,
        weight=weight,
        currency_map=currency_map,
        created_by=created_by,
        plot=plot,
        is_pregen=is_pregen,
        may_appear_on_start_page=False,
    )
    npc.extensions.add(*extensions)
    common_unit = CurrencyMapUnit.objects.filter(
        currency_map=currency_map, is_common=True
    ).first()
    if common_unit is not None:
        npc.charactercurrency_set.create(currency_map_unit=common_unit, quantity=0)
    CharacterSkill.objects.bulk_create(
        CharacterSkill(character=npc, skill=skill) for skill in Skill.objects.all()
    )
    CharacterAttribute.objects.bulk_create(
        CharacterAttribute(character=npc, attribute=attribute)
        for attribute in Attribute.objects.all()
    )
    variant = variant or plot_variants(plot, lineage, is_pregen).first()
    if variant is not None:
        npc.set_variant(variant)
    if element is not None and not is_pregen:
        element.npc.add(npc)
    return npc
