"""Copies of a table between a campaign and a master plot.

A master plot may carry a copy of its campaign's table (``Plot.make_master``);
a campaign that adopts the plot gets a copy of that table in turn. The copy
has its own files and none of the campaign's players: tokens of player
characters and pets are left out, controllers are cleared and no combat is
copied. Tokens of the plot's NPCs follow the NPC copies of the plot clone.
Battlemaps keep their fog of war settings but start unexplored, so what lies
on them is fogged. A marker without a colour of its own keeps showing its
creator's (``data.color_user_id``), since its copy is ``created_by``'s. A die
keeps its sides, value and skin; like every copy it has no controllers.
An image made into a handout or location (``plot_items.create_plot_item``)
links the copy of its item the plot clone made (``lore_map``), and nothing
when it has none: a copy never links another plot's item.
"""

import copy
import posixpath

from django.core.files.base import ContentFile
from django.db import transaction

from apps.table import fog
from apps.table.models import Table, TableObject
from apps.table.uploads import remove_files_on_error, save_file


def _copy_file(source, target):
    """Store a copy of ``source``'s file in ``target`` (the row is saved later)."""
    with source.open("rb") as file:
        save_file(
            target,
            posixpath.basename(source.name),
            ContentFile(file.read()),
            save=False,
        )


def _npc_id(npc_map, character_id):
    """The id of the NPC copy of ``character_id``, or None if it has none."""
    npc = npc_map.get(character_id)
    return getattr(npc, "pk", npc)


def _item_ids(lore_map, model, target_plot):
    """``{original pk: copy pk}`` of ``lore_map``'s ``model`` copies on ``target_plot``."""
    if target_plot is None:
        return {}
    return {
        original.pk: item.pk
        for original, item in (lore_map or {}).items()
        if isinstance(original, model) and item.plot_id == target_plot.pk
    }


def clone_table(
    table, *, campaign=None, plot=None, npc_map=None, created_by=None, lore_map=None
):
    """Copy ``table`` with its objects to ``campaign`` or ``plot``; return the copy.

    ``npc_map`` maps NPC ids of the source plot to their copies (or ids), as
    ``Plot.clone`` fills it. A character token whose NPC has no copy (a
    player character, an NPC outside the plot) and pet tokens are dropped;
    rules foes stay linked, except foes ``lore_map`` (``{original: copy}``,
    as ``Plot.clone`` fills it) has copies of: their tokens show the copies.
    Images made into a handout or location link its copy in ``lore_map`` on
    the copy's plot (``plot``, or ``campaign``'s plot), else nothing.
    Files are copied and removed again if the copy fails.
    """
    from apps.plots.models import Handout, Location, Plot

    npc_map = npc_map or {}
    target_plot = plot or Plot.objects.filter(campaign=campaign).first()
    handout_ids = _item_ids(lore_map, Handout, target_plot)
    location_ids = _item_ids(lore_map, Location, target_plot)
    with remove_files_on_error(), transaction.atomic():
        clone = Table.objects.create(
            campaign=campaign,
            plot=plot,
            name=table.name,
            background_color=table.background_color,
            settings=copy.deepcopy(table.settings),
            start_view=copy.deepcopy(table.start_view),
        )
        if table.cloth_image:
            # The upload path needs the copy's pk.
            _copy_file(table.cloth_image, clone.cloth_image)
            clone.save(update_fields=["cloth_image"])
        for source in table.tableobject_set.order_by("z", "created_at"):
            character_id = None
            if source.character_id:
                character_id = _npc_id(npc_map, source.character_id)
                if character_id is None:
                    continue
            # Pets and vehicles belong to the campaign's characters.
            if source.character_foe_id or source.character_vehicle_id:
                continue
            data = copy.deepcopy(source.data)
            if (
                source.kind == TableObject.KIND_MARKER
                and data.get("color") is None
                and "color_user_id" not in data
            ):
                # The copy is ``created_by``'s; it keeps its creator's colour.
                data["color_user_id"] = source.created_by_id
            obj = TableObject(
                table=clone,
                kind=source.kind,
                name=source.name,
                x=source.x,
                y=source.y,
                width=source.width,
                height=source.height,
                rotation=source.rotation,
                z=source.z,
                layer=source.layer,
                hidden=source.hidden,
                locked=source.locked,
                character_id=character_id,
                foe_id=source.foe_id,
                handout_id=handout_ids.get(source.handout_id),
                location_id=location_ids.get(source.location_id),
                data=data,
                created_by=created_by,
            )
            if source.file:
                _copy_file(source.file, obj.file)
            obj.save()
        if lore_map:
            from apps.plots.lore import repoint

            repoint(lore_map, tables=[clone])
        fog.refresh_fogged(clone)
        return clone


def clone_plot_table(plot, campaign, npc_map=None, created_by=None, lore_map=None):
    """Copy the table ``plot`` carries into ``campaign``; None if it has none.

    Pass the ``npc_map`` and ``lore_map`` that ``Plot.clone`` filled.
    """
    table = plot.tables.newest()
    if table is None:
        return None
    return clone_table(
        table,
        campaign=campaign,
        npc_map=npc_map,
        created_by=created_by,
        lore_map=lore_map,
    )
