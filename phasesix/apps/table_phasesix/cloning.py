"""Copies of a table between a campaign and a master plot (``api.clone_table``).

A master plot may carry a copy of its campaign's table (``Plot.make_master``); a campaign
that adopts the plot gets a copy of that table in turn. The core copies the files, leaves out
controllers and combat and fogs battlemaps afresh. The host decides what the sources become:
tokens of the plot's NPCs follow the NPC copies of the plot clone, foes follow their lore
copies, tokens of player characters, other characters, pets and vehicles are dropped. An image
made into a handout or location links the copy of its item the plot clone made (``lore_map``),
and nothing when it has none: a copy never links another plot's item.
"""

from django.db import transaction
from taflor_server import api

from apps.table_links.models import ObjectLink
from apps.table_phasesix import bridge


def _npc_id(npc_map, character_id):
    """The id of the NPC copy of ``character_id``, or None if it has none."""
    npc = npc_map.get(character_id)
    return getattr(npc, "pk", npc)


def _copy_ids(lore_map, model, target_plot=None):
    """``{original pk: copy pk}`` of ``lore_map``'s ``model`` copies (on ``target_plot``)."""
    return {
        original.pk: item.pk
        for original, item in (lore_map or {}).items()
        if isinstance(original, model)
        and (target_plot is None or item.plot_id == target_plot.pk)
    }


def clone_table(
    table, *, campaign=None, plot=None, npc_map=None, created_by=None, lore_map=None
):
    """Copy ``table`` with its objects to ``campaign`` or ``plot``; return the copy.

    ``npc_map`` maps NPC ids of the source plot to their copies (or ids), as ``Plot.clone``
    fills it; ``lore_map`` (``{original: copy}``) the lore copies.
    """
    from apps.plots.models import Handout, Location, Plot
    from apps.rules.models import Foe

    npc_map = npc_map or {}
    target_plot = plot or Plot.objects.filter(campaign=campaign).first()
    foe_ids = _copy_ids(lore_map, Foe)
    handout_ids = _copy_ids(lore_map, Handout, target_plot) if target_plot else {}
    location_ids = _copy_ids(lore_map, Location, target_plot) if target_plot else {}

    def remap(ref):
        if ref.provider != bridge.PROVIDER_ID:
            return ref
        if ref.kind == "character":
            npc_id = _npc_id(npc_map, int(ref.id)) if ref.id.isdigit() else None
            return None if npc_id is None else bridge.source_ref("character", npc_id)
        if ref.kind == "foe" and ref.id.isdigit() and int(ref.id) in foe_ids:
            return bridge.source_ref("foe", foe_ids[int(ref.id)])
        if ref.kind in ("pet", "vehicle"):
            # Pets and vehicles belong to the campaign's characters.
            return None
        return ref

    with transaction.atomic():
        object_map = {}
        clone = api.clone_table(
            table,
            bridge.game_for(campaign if campaign is not None else plot),
            remap=remap,
            created_by=created_by,
            object_map=object_map,
        )
        for link in ObjectLink.objects.filter(table_object__table=table):
            copy = object_map.get(link.table_object_id)
            if copy is None:
                continue
            ref = copy.source_ref if copy.source else None
            target = {}
            if link.handout_id in handout_ids:
                target["handout_id"] = handout_ids[link.handout_id]
            elif link.location_id in location_ids:
                target["location_id"] = location_ids[link.location_id]
            elif ref is not None and ref.provider == bridge.PROVIDER_ID:
                field = {v: k for k, v in bridge.SOURCE_KINDS.items()}[ref.kind]
                target[f"{field}_id"] = int(ref.id)
            if target:
                ObjectLink.objects.create(table_object=copy, **target)
        return clone


def clone_plot_table(plot, campaign, npc_map=None, created_by=None, lore_map=None):
    """Copy the table ``plot`` carries into ``campaign``; None if it has none.

    Pass the ``npc_map`` and ``lore_map`` that ``Plot.clone`` filled.
    """
    table = bridge.newest_table(plot)
    if table is None:
        return None
    return clone_table(
        table,
        campaign=campaign,
        npc_map=npc_map,
        created_by=created_by,
        lore_map=lore_map,
    )
