"""Creators for what ``/tables/<id>/sources.md`` lists: tokens, props, plot and wiki items.

Each takes the reference sources.md shows (``"npc 12"``, ``"location 4"``,
``"wiki 7"``, a prop's identifier) and makes the object as the table's own
picker does, from the table's scope only:

- ``token``: a token of a PC, NPC, pet, plot foe or world foe with the
  sources picker's defaults (image, name, border colour, shape, health,
  the player who controls it), one cell of the map it lands on in size
  (``sources.token_defaults``, ``operations.token_patch``); a foe's
  ``count`` places that many tokens next to each other, each with its own
  health (``plot_items.place_scene_foe``);
- ``prop``: a prop of the library, ``size`` metres on the map it lands on
  (``props.box_size``), its light on unless switched off;
- ``plot_item`` and ``wiki_item``: an image or a note from the plot or the
  world wiki like the "From adventure" and "From world" pickers
  (``plot_items``, ``world_items``). An element's GM notes become GM info.

Tokens, props and notes are made by ``operations.create_object``; an image
the way the pickers make it (a copy of the item's image through the upload
checks), broadcast once the write commits.
"""

import uuid

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.knowledge.kinds.table_creators import Creator, centred, register
from apps.knowledge.kinds.table_placement import AUTO, grid_under, map_cell_box
from apps.plots.models import PlotElementFoe
from apps.table import (
    fog,
    operations,
    placement,
    plot_items,
    props,
    protocol,
    sources,
    world_items,
)
from apps.table.models import TableObject
from apps.table.table_settings import grid_defaults
from apps.table.uploads import UploadError, remove_files_on_error, save_file

SOURCE_LINKS = {
    sources.KIND_CHARACTER: "character_id",
    sources.KIND_NPC: "character_id",
    sources.KIND_PET: "character_foe_id",
    sources.KIND_VEHICLE: "character_vehicle_id",
    sources.KIND_PLOT_FOE: "foe_id",
    sources.KIND_WORLD_FOE: "foe_id",
}
PLOT_ITEM_KINDS = ("element", "location", "handout")
ELEMENT_SHOWS = ("gm_notes", "player_summary")
ITEM_SHOWS = ("image", "text")


def reference(name, value, kinds):
    """``(kind, id)`` of a ``"<kind> <id>"`` reference as sources.md lists it."""
    kind, _space, pk = (value if isinstance(value, str) else "").strip().partition(" ")
    pk = pk.strip()
    if kind not in kinds or not pk.isdecimal() or not 0 < int(pk) <= protocol.MAX_ID:
        example = f'"{kinds[0]} 12"'
        raise ValidationError(
            f"{name}: expected one of {', '.join(kinds)} and an id from "
            f"sources.md, such as {example}"
        )
    return kind, int(pk)


def _spot(table, position):
    """The table point a parsed ``position`` lands on, as ``grid_under`` takes it.

    ``on`` gives the centre of that map cell, ``x``/``y`` and ``col``/``row``
    the corner; ``auto`` and ``near`` have none before they are placed.
    """
    if position == AUTO or "near" in position:
        return None
    if "on" in position:
        battlemap = table.tableobject_set.filter(pk=position["on"]).first()
        size = battlemap and protocol._grid_size(battlemap)
        if size is None:
            # place() explains what is wrong with the map.
            return None
        box = map_cell_box(battlemap, position["col"], position["row"], size, size)
        return box["x"] + size / 2, box["y"] + size / 2
    if "x" in position:
        return position["x"], position["y"]
    cell = grid_defaults(table)["size"]
    return position["col"] * cell, position["row"] * cell


@register
class TokenCreator(Creator):
    kind = TableObject.KIND_TOKEN
    description = (
        "A token of a player character, NPC, pet, vehicle or foe with the "
        "defaults of the table's token picker: its image, name, border colour "
        "and health; a PC's player controls it and its pets and vehicles. It "
        "is one cell of the battlemap it lands on, else 100 px; a vehicle is "
        "a rectangle lying on its long side, 1 to 3 cells down by its size "
        "(1: 1, 2 and 3: 2, 4 and 5: 3) and longer across by its kind (ground "
        "vehicles and spaceships 2, 3 or 5 cells, ships 2, 4 or 6, aircraft "
        "and drones square). Each foe token keeps its own health. "
        '"auto" and "near" never put it on a map, as they take a spot that '
        'covers nothing, maps included: use {"on": ...} for that.'
    )
    fields = {
        "source": 'The token source as sources.md lists it: "<kind> <id>" with '
        "kind character, npc, pet, vehicle, plot_foe or world_foe, such as "
        '"npc 12".',
        "count": "For a plot_foe or world_foe: how many tokens of it to place, "
        f"1 to {PlotElementFoe.MAX_COUNT} (default 1), such as a scene's count. "
        "The first goes to the position, the others next to it where they "
        "cover no token (and, when the first is on no map, as with "
        '"auto" or "near", nothing at all, maps included), numbered after '
        'the name ("Legionary 1", ...); each keeps its own health. The '
        "answer is the first token.",
    }
    required = ("source",)
    layer = TableObject.LAYER_TOKENS

    def size(self, table, fields, position):
        side = grid_under(table, position) or sources.TOKEN_SIZE
        across, down = self.cells(table, fields)
        return side * across, side * down

    @staticmethod
    def cells(table, fields):
        """A vehicle's ``(cells across, cells down)``
        (``sources.vehicle_footprint``), else one cell; an unknown source is
        refused by ``create``."""
        value = fields.get("source")
        if not isinstance(value, str) or not value.strip().startswith(
            sources.KIND_VEHICLE + " "
        ):
            return 1, 1
        try:
            _kind, pk = reference("source", value, (sources.KIND_VEHICLE,))
            vehicle = sources.get_source(table.scope, sources.KIND_VEHICLE, pk)
        except (ValidationError, LookupError):
            return 1, 1
        return sources.vehicle_footprint(vehicle)

    def create(self, table, user, fields, values):
        kind, pk = reference("source", fields["source"], tuple(SOURCE_LINKS))
        try:
            source = sources.get_source(table.scope, kind, pk)
        except LookupError:
            raise ValidationError(
                f"source: no {kind} {pk} for this table; see sources.md"
            ) from None
        count = fields.get("count", 1)
        if isinstance(count, bool) or not isinstance(count, int):
            raise ValidationError("count: expected a whole number")
        if not 1 <= count <= PlotElementFoe.MAX_COUNT:
            raise ValidationError(f"count: 1 to {PlotElementFoe.MAX_COUNT}")
        if count > 1:
            if kind not in sources.FOE_KINDS:
                raise ValidationError("count: only for a plot_foe or world_foe")
            if values["layer"] != TableObject.LAYER_TOKENS:
                raise ValidationError("count: several tokens go on the tokens layer")
            box = centred(values)
            # Beside the maps ("auto", "near" or a point off them), the
            # others stay off them too; on a map they take its cells.
            first = (
                values["x"],
                values["y"],
                values["x"] + values["width"],
                values["y"] + values["height"],
            )
            on_map = placement.covers_any(table, first, (TableObject.LAYER_MAP,))
            return plot_items.place_scene_foe(
                table,
                user,
                source,
                count,
                box["x"],
                box["y"],
                hidden=values["hidden"],
                name=values["name"],
                locked=values["locked"],
                clear_all=not on_map,
            )[0]
        patch = {**centred(values), SOURCE_LINKS[kind]: pk}
        if not patch["name"]:
            # The source's name.
            del patch["name"]
        return operations.create_object(table, user, TableObject.KIND_TOKEN, patch)


@register
class PropCreator(Creator):
    kind = TableObject.KIND_PROP
    description = (
        "A 3D object of the prop library, named after it. On a battlemap it "
        "has its real size in the map's grid, else 64 px. Like tokens, it "
        'lands on a map only with {"on": ...}.'
    )
    fields = {
        "prop": 'The prop\'s identifier as sources.md lists it, such as "lantern".',
        "light": "false switches off the light of a prop that gives light "
        "(default true).",
    }
    required = ("prop",)

    def prop(self, table, fields):
        try:
            return props.available_prop(table, fields["prop"])
        except protocol.ProtocolError:
            raise ValidationError(
                f"prop: no prop {fields['prop']!r} in this table's library; "
                "see sources.md"
            ) from None

    def size(self, table, fields, position):
        prop = self.prop(table, fields)
        spot = _spot(table, position)
        side = (
            props.DEFAULT_SIZE if spot is None else props.box_size(table, prop, *spot)
        )
        return side, side

    def create(self, table, user, fields, values):
        prop = self.prop(table, fields)
        data = {"prop": prop.identifier}
        if "light" in fields:
            if not isinstance(fields["light"], bool):
                raise ValidationError("light: expected true or false")
            data["light"] = fields["light"]
        patch = {**centred(values), "data": data}
        if not patch["name"]:
            # The prop's name.
            del patch["name"]
        return operations.create_object(table, user, TableObject.KIND_PROP, patch)


class ItemCreator(Creator):
    """An image or a note from an item of the table's plot or world."""

    def addition(self, table, fields):
        """``("image", item)``, ``("note", name, text, always_hidden)`` or
        ``("gminfo", name, text, True)``."""
        raise NotImplementedError

    def image(self, item):
        try:
            return plot_items.item_image(item)
        except (OSError, UploadError):
            raise ValidationError(
                f"The image of {item.name} can't be used on the table."
            ) from None

    def size(self, table, fields, position):
        addition = self.addition(table, fields)
        if addition[0] == "image":
            _extension, width, height, _content = self.image(addition[1])
            scale = min(1, plot_items.MAX_IMAGE_SIDE / max(width, height, 1))
            return width * scale, height * scale
        if addition[0] == "gminfo":
            return protocol.GMINFO_SIZE, protocol.GMINFO_SIZE
        text = note_text(addition[2])
        return plot_items.NOTE_WIDTH, plot_items.note_height(text)

    def create(self, table, user, fields, values):
        addition = self.addition(table, fields)
        if addition[0] == "image":
            item = addition[1]
            values = {**values, "name": values["name"] or item.name}
            return create_image(table, user, values, self.image(item))
        kind, name, text, always_hidden = addition
        if kind == "gminfo":
            # An element's GM notes; the operation centres it on x/y.
            patch = {
                **centred(values),
                "name": values["name"] or name,
                "data": {"text": text.strip()[: protocol.GMINFO_MAX_TEXT]},
            }
            return operations.create_object(table, user, TableObject.KIND_GMINFO, patch)
        patch = {
            **values,
            "name": values["name"] or name,
            "hidden": values["hidden"] or always_hidden,
            "data": {"text": note_text(text)},
        }
        return operations.create_object(table, user, TableObject.KIND_NOTE, patch)


def note_text(text):
    """A note's text as the pickers store it."""
    return text.strip()[: plot_items.MAX_NOTE_CHARACTERS]


def create_image(table, user, values, image):
    """An image object of ``values`` from ``item_image``'s result, like the pickers'."""
    extension, _width, _height, content = image
    patch = protocol.clean_patch(table, values, protocol.GM_FIELDS)
    with remove_files_on_error(), transaction.atomic():
        # Before the image is saved: see fog.lock.
        fog.lock(table)
        obj = TableObject(
            table=table,
            kind=TableObject.KIND_IMAGE,
            z=operations.next_z(table),
            created_by=user,
            **patch,
        )
        save_file(obj.file, f"{uuid.uuid4().hex}.{extension}", content)
        operations.settle_new_objects(table, [obj])
    operations.after_commit(protocol.broadcast_upserted, obj, was_hidden=True)
    return obj


def _show(fields, choices, default):
    show = fields.get("show", default)
    if show not in choices:
        raise ValidationError(f"show: one of {', '.join(choices)}")
    return show


@register
class PlotItemCreator(ItemCreator):
    kind = "plot_item"
    description = (
        "An image or a note from the table's plot, like the table's "
        "\"From adventure\" picker: a location's or handout's image as an "
        "image or its description as a note, a plot element's GM notes "
        "as GM info (only the game master sees it) or its player summary as "
        "a note."
    )
    fields = {
        "item": 'The item as sources.md lists it: "element <id>", '
        '"location <id>" or "handout <id>".',
        "show": "What of it: image or text for a location or handout (default "
        "its image, else its text); gm_notes or player_summary for an "
        "element (required there).",
    }
    required = ("item",)

    def addition(self, table, fields):
        kind, pk = reference("item", fields["item"], PLOT_ITEM_KINDS)
        scope = table.scope
        plot = plot_items.campaign_plot(scope)
        if plot is None:
            raise ValidationError("item: the table's campaign has no plot")
        if kind == "element":
            if "show" not in fields:
                raise ValidationError(
                    f"show: {' or '.join(ELEMENT_SHOWS)} for an element"
                )
            what = _show(fields, ELEMENT_SHOWS, None)
            element = pk
        else:
            element = (
                plot.plotelement_set.filter(**{f"{kind}s": pk})
                .order_by("ordering", "pk")
                .values_list("pk", flat=True)
                .first()
            )
            if element is None:
                if not getattr(plot, f"unassigned_{kind}s")().filter(pk=pk).exists():
                    raise ValidationError(f"item: no {kind} {pk} in the table's plot")
                # On the plot but in no scene.
                element = plot_items.UNASSIGNED_ELEMENT_ID
            item = plot_items.ITEM_MODELS[kind].objects.get(pk=pk)
            show = _show(fields, ITEM_SHOWS, "image" if item.image else "text")
            what = kind if show == "image" else f"{kind}_text"
        try:
            addition = plot_items.get_plot_addition(scope, element, what, pk)
        except LookupError as error:
            raise ValidationError(f"item: {error}") from None
        return addition


@register
class WikiItemCreator(ItemCreator):
    kind = "wiki_item"
    description = (
        "An image or a note from a page of the table's world wiki, like the "
        "table's \"From world\" picker: the page's image as an image or its "
        "text as a note."
    )
    fields = {
        "page": 'The page as sources.md lists it: "wiki <id>".',
        "show": "image or text (default its image, else its text).",
    }
    required = ("page",)

    def addition(self, table, fields):
        _kind, pk = reference("page", fields["page"], ("wiki",))
        world = world_items.campaign_world(table.scope)
        page = None
        if world is not None:
            page = world.wikipage_set.filter(is_active=True, pk=pk).first()
        if page is None:
            raise ValidationError(f"page: no wiki {pk} in the table's world")
        show = _show(fields, ITEM_SHOWS, "image" if page.image else "text")
        try:
            addition = world_items.get_wiki_addition(table.scope, pk, show)
        except LookupError as error:
            raise ValidationError(f"page: {error}") from None
        if addition[0] == "note":
            return (*addition, False)
        return addition
