"""Virtual tables (``apps.table``) as documents: the tables of a campaign or
master plot, a table with its settings and objects, and its objects one by one.

Only the table's game master reads them (``Table.role_for`` is ``gm``: the
campaign's game master, staff for a master plot's table), because they show
hidden objects, GM notes and every token source. A player or viewer of the
table (a viewer of a master plot's table: whoever may see the published plot)
gets a 403, anyone else a 404, so the documents never show players
what the table hides from them. Searching leaves tables out.

Positions are shown, and given, in cells of the *table grid*: cells of the
table's ``grid_defaults.size`` px (the grid new battlemaps get), with cell
0, 0 at x 0, y 0, and always in world px as well. An object's cell is the
one holding its top-left corner. An object lying on a battlemap also shows
the cell of the map's own grid (``protocol.battlemap_at``, as the table's
token rule finds it). GM info (``gminfo``: a pin with a heading and a
Markdown text, never sent to players) is listed apart from the layers. A
die (``die``) shows its sides, value and skin; ``roll`` rolls it.
``table_creators`` creates objects through the object list,
``table_placement`` turns a ``position`` into a box. ``convert_to`` turns a
note into GM info and back (``apps.table.convert``).

Writes go through ``apps.table.operations``, so they are checked like the
websocket's messages and reach open tables (after the commit): writing a
table list creates a table, writing a table changes its settings, writing
an object changes it (``DATA_KEYS`` per kind) and deleting it removes it.

A battlemap's fog of war (``apps.table.fog``) shows in its summary line and
as ``fog`` in its document; its ``data.fog`` is written like its grid, key by
key, and ``reset_fog`` explores it afresh. ``remove_battlemap`` makes a
battlemap a plain image again. Objects in unexplored fog show ``fogged``.
"""

import math

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path

from apps.campaigns.models import Campaign
from apps.knowledge.docs import (
    Doc,
    Entry,
    absolute_url,
    bullet,
    document,
    index,
    link,
)
from apps.knowledge.kinds.table_creators import (
    LAYERS,
    MAX_NAME,
    create_object,
    creator_help,
    get_table_object,
    operation_errors,
)
from apps.knowledge.kinds.table_placement import (
    POSITION_HINT,
    parse_position,
    place,
)
from apps.knowledge.kinds.world import readable_worlds
from apps.plots.models import Plot
from apps.table import convert, fog, operations, protocol, sources
from apps.table.dice import SKINS as DICE_SKINS
from apps.table.models import Table, TableObject
from apps.table.path_styles import PATH_MARKERS, PATH_MOTIONS, PATH_STYLES
from apps.table.permissions import player_permissions
from apps.table.plot_items import MAX_NOTE_CHARACTERS
from apps.table.protocol import ProtocolError
from apps.table.table_settings import (
    COLOR_RE,
    EFFECT_KINDS,
    EFFECT_LAYERS,
    PATTERNS,
    clean_table_patch,
    cursors_enabled,
    grid_defaults,
    pattern,
    start_view,
    table_effect,
)
from apps.worlds import resolve

LAYER_TITLES = {
    TableObject.LAYER_MAP: "Map layer",
    TableObject.LAYER_OBJECTS: "Objects layer",
    TableObject.LAYER_TOKENS: "Tokens layer",
}
KIND_TITLES = {
    TableObject.KIND_MAP: "Maps",
    TableObject.KIND_IMAGE: "Images",
    TableObject.KIND_TOKEN: "Tokens",
    TableObject.KIND_PROP: "Props",
    TableObject.KIND_NOTE: "Notes",
    TableObject.KIND_PATH: "Paths",
    TableObject.KIND_AUDIO: "Audio",
    TableObject.KIND_VIDEO: "Video",
    TableObject.KIND_MEASURE: "Measures",
    TableObject.KIND_MARKER: "Markers",
    TableObject.KIND_GMINFO: "GM info",
    TableObject.KIND_DIE: "Dice",
}
# The kinds whose ``data.text`` is the object document's body.
TEXT_KINDS = (TableObject.KIND_NOTE, TableObject.KIND_GMINFO)
# The object fields GM info takes: the server keeps it hidden, on the objects
# layer and at its fixed size (``operations.gminfo_patch``).
GMINFO_FIXED = ("hidden", "layer", "width", "height", "rotation")
# The table document lists at most this many objects; the object list has all.
OVERVIEW_LIMIT = 300
MAX_TABLE_NAME = Table._meta.get_field("name").max_length


def choices(values):
    return ", ".join(values)


DIE_SIDES_TEXT = choices(map(str, protocol.DIE_SIDES))
# What dice are for, in the server instructions, the table lists, the
# campaign and plot documents, the table document and the object list.
DICE_PURPOSE = (
    "values the group tracks in play, such as counters, countdowns or the rounds left"
)
# What a table holds, for the server instructions, the table lists and the
# campaign and plot documents.
TABLE_HOLDS = (
    "maps, tokens, notes, GM info (text only the game master sees) and dice "
    f"({DICE_PURPOSE}) on a grid"
)
DIE_BASICS = (
    "A die lies on the table and shows a value until someone sets or rolls it; "
    f"it has {DIE_SIDES_TEXT} sides and is for {DICE_PURPOSE}."
)
DIE_SET_AND_ROLL = (
    'On its document, write "data": {"value": n} to set it and "roll": true to '
    "roll it: the server draws the value and open tables show the die tumble; "
    "it is no campaign roll and never explodes."
)
# Who may set and roll a die, in the words of the table document's
# ``player_permissions`` (``consumers.change_die``, ``permissions.check_die_change``).
DICE_RULE = (
    "The game master sets and rolls every die. A player sets and rolls only "
    "unlocked dice they see: those they control (they placed it, or the game "
    'master gave it to them on the table) while the table\'s "player_permissions" '
    'has "die": {"value": true}, and every one while "edit_all" is true, '
    'whatever "die" says.'
)
DICE_HELP = (
    f'{DIE_BASICS} Place one by writing {{"kind": "die", '
    '"sides": 6, "value": 3, "position": ...} to the table\'s object list: '
    f"sides (default {protocol.DIE_DEFAULT_SIDES}), value a "
    "whole number from 1 to its sides (default its highest), skin one of the "
    f"dice skins the list names (default your own). {DIE_SET_AND_ROLL} "
    f"{DICE_RULE}"
)


def die_sides(name, value):
    """``value`` if a die can have that many sides (``protocol.die_data``)."""
    try:
        return protocol.die_data(None, {"sides": value})["sides"]
    except ProtocolError:
        raise ValidationError(
            f"{name}: a whole number, one of {DIE_SIDES_TEXT}"
        ) from None


def die_value(name, value, sides):
    """``value`` if a die of ``sides`` can show it (``protocol.die_value``)."""
    try:
        return protocol.die_value(value, sides)
    except ProtocolError:
        raise ValidationError(
            f"{name}: a whole number from 1 to {sides} for a d{sides}"
        ) from None


def tables_line(tables_path):
    """One line for a campaign or plot document: where its tables are and what they hold."""
    return (
        f"Its virtual tables are listed at {tables_path}: {TABLE_HOLDS}. A "
        "table's object list (/tables/<id>/objects/index.md) says how to add "
        "each kind, a die too."
    )


TABLE_FIELDS = {
    "name": f"The table's name, up to {MAX_TABLE_NAME} characters.",
    "background_color": "The table's colour, like #1b1d22.",
    "grid_defaults": "The grid new battlemaps get, changed key by key: size (px, "
    "8 to 1000), color (#rrggbb), opacity (0 to 1), unit (m or ft) and amount "
    "(the distance of one cell). size is also the cell of the table grid "
    "positions are given in.",
    "pattern": "The cloth pattern, changed key by key: enabled (true/false), key "
    f"({choices(PATTERNS)}), color (#rrggbb, or null to follow the background), "
    "opacity (0 to 1), scale (0.25 to 4).",
    "effect": "The animated effect, changed key by key: kind "
    f"({choices(EFFECT_KINDS)}), layer ({choices(EFFECT_LAYERS)} the objects), "
    "intensity (0.1 to 1).",
    "start_view": "Where the table opens: {x, y, scale} (the world px in the "
    "middle of the screen, zoom 0.1 to 6), {col, row, scale} (the centre of "
    "that cell of the table grid) or null to show everything.",
    "cursors": "true shares everyone's mouse pointer at the table, false not.",
}
TABLE_LIST_FIELDS = {
    "name": f"The new table's name, up to {MAX_TABLE_NAME} characters "
    "(default: the campaign's or plot's name).",
}
OBJECT_FIELDS = {
    "name": f"The object's name, up to {MAX_NAME} characters.",
    "hidden": "true hides it from the players, false reveals it.",
    "locked": "true keeps players and accidental drags from moving it.",
    "layer": f"{choices(LAYERS)}, bottom to top.",
    "position": "Moves the object, keeping its size. " + POSITION_HINT,
    "x": "The top-left corner's x in px (instead of position).",
    "y": "The top-left corner's y in px (instead of position).",
    "width": "The width in px.",
    "height": "The height in px.",
    "rotation": "The rotation in degrees, clockwise around the centre.",
}
COLOR_HINT = "a colour like #1a2b3c"
GRID_KEYS = (
    "enabled",
    "size",
    "offsetX",
    "offsetY",
    "color",
    "opacity",
    "unit",
    "amount",
    "snap",
)
GRID_HINT = (
    "the battlemap grid, changed key by key: enabled (true/false), size (px), "
    f"offsetX, offsetY (px), color ({COLOR_HINT}), opacity (0 to 1), unit (m or "
    "ft), amount (the distance of one cell), snap (true/false, default true: "
    "tokens moved onto the map in play snap to its cells); tokens on the map "
    "keep their cells"
)
FOG_KEYS = ("enabled", "range", "style")
FOG_HINT = (
    "the battlemap's fog of war, changed key by key: enabled (true/false), range "
    "(how far a player character's token reveals, in the grid's unit; default 6 "
    f"cells), style ({choices(protocol.FOG_STYLES)}). While it is on, players see "
    "only what their characters' tokens explored, and what the GM alone controls "
    "stays hidden from them in unexplored fog; it needs the grid"
)
RESET_FOG_HINT = (
    "true explores the battlemap's fog of war afresh: the explored part is "
    "cleared, and only what the player characters' tokens on it see now is "
    "explored again. Map layer only."
)
REMOVE_BATTLEMAP_HINT = (
    "true makes the battlemap a plain image again: it moves to the bottom of the "
    "objects layer and loses its grid, its fog of war and the explored part; the "
    "tokens on it stay where they are."
)
CONVERT_HINTS = {
    TableObject.KIND_NOTE: '"gminfo" turns the note into GM info pinned 24 px '
    "into it: its name without a trailing (GM) or (SL) is the heading, the "
    "text stays, its look and size go. Write it alone.",
    TableObject.KIND_GMINFO: '"note" turns it into a hidden note whose '
    "top-left corner lies 24 px left of and above the pin, sized for the "
    "text; icon and section go. Write it alone.",
}
ROLL_HINT = (
    "true rolls the die: the server draws its value (1 to its sides), and open "
    "tables see it tumble. Like a roll on the table, it is no campaign roll and "
    "never explodes."
)
# Row write fields that act instead of changing a value, in the order they run.
ACTION_FIELDS = ("reset_fog", "remove_battlemap", "roll")
IMAGE_DATA = {
    "grid": GRID_HINT,
    "fog": FOG_HINT,
    "effect": "an animated effect over the image: {kind, intensity} or null",
    "imageFrame": "a frame around the image by name, or null",
}
# The ``data`` keys an object row write may change, by kind, with their hints.
DATA_KEYS = {
    TableObject.KIND_NOTE: {
        "text": f"the note's Markdown text, up to {MAX_NOTE_CHARACTERS} characters",
        "color": f"a paper's colour, {COLOR_HINT}",
        "style": f"the paper: {choices(protocol.NOTE_STYLES)}; label is no paper, "
        "only the outlined text, to name what lies on a map or picture (size the box "
        "to the text); a label without font, size or align shows oldprint, xl and "
        "center",
        "font": choices(protocol.NOTE_FONTS),
        "size": f"the text size: {choices(protocol.NOTE_SIZES)} (s 14 px to 4xl 112 "
        "px, scaling with the map; 2xl to 4xl are headings for a room or a region)",
        "align": choices(protocol.NOTE_ALIGNS),
        "ink": f"a label's text colour: {choices(protocol.NOTE_INKS)} (default light; "
        "each is outlined in the opposite tone)",
    },
    TableObject.KIND_PATH: {
        "nodes": "2 to 200 nodes {x, y, in, out, type} in px from the box's "
        "top-left corner; in/out are [dx, dy] handles or null, type smooth or corner",
        "closed": "true joins the last node to the first",
        "style": choices(PATH_STYLES),
        "color": COLOR_HINT,
        "width": "the line width in px, 1 to 80",
        "spacing": "the stamp spacing, 0.25 to 4",
        "opacity": "0.1 to 1",
        "start": f"the start marker: {choices(PATH_MARKERS)}",
        "end": f"the end marker: {choices(PATH_MARKERS)}",
        "label": f"a text along the path, up to {protocol.PATH_MAX_LABEL} characters",
        "label_side": choices(protocol.PATH_LABEL_SIDES),
        "motion": choices(PATH_MOTIONS),
        "motion_speed": "0.25 to 4",
    },
    TableObject.KIND_MEASURE: {
        "shape": choices(protocol.MEASURE_SHAPES),
        "color": COLOR_HINT,
        "angle": "a cone's width in degrees, 1 to 180",
    },
    TableObject.KIND_PROP: {
        "prop": "the prop's identifier (see sources.md)",
        "light": "true/false: whether its light shines",
    },
    TableObject.KIND_MAP: IMAGE_DATA,
    TableObject.KIND_IMAGE: IMAGE_DATA,
    TableObject.KIND_TOKEN: {
        "border": f"{{color ({COLOR_HINT}), width, style: solid, double, dashed or glow}}",
        "shape": "round or square",
        "frame": "a frame around the token by name, or null",
    },
    TableObject.KIND_AUDIO: {
        "playback": "{playing, loop, volume, position}: the shared playback",
    },
    TableObject.KIND_VIDEO: {
        "playback": "{playing, loop, volume, position}: the shared playback",
    },
    TableObject.KIND_GMINFO: {
        "text": "the Markdown text the game master reads when opening it, up to "
        f"{protocol.GMINFO_MAX_TEXT} characters",
        "icon": f"its sigil: {choices(protocol.GMINFO_ICONS)}",
        "section": "true makes it the heading of a part of the table (a chapter, "
        "a map) that stays readable zoomed out",
    },
    TableObject.KIND_DIE: {
        "sides": f"the number of sides: {DIE_SIDES_TEXT}; a die with fewer "
        "sides keeps its value if it can show it, else it shows its new highest",
        "value": "the value it shows, a whole number from 1 to its sides; open "
        'tables turn it to that face (write "roll": true for a random one)',
        "skin": f"its dice skin: {choices(DICE_SKINS)}",
    },
}


def gm_table(user, pk):
    """The table ``pk`` if ``user`` is its game master.

    Players and viewers of the table get ``PermissionDenied``, everyone else
    (and tables no page opens, such as a campaign plot copy's) ``Http404``.
    """
    table = (
        Table.objects.openable()
        .select_related("campaign", "plot__campaign")
        .filter(pk=pk)
        .first()
    )
    if table is not None:
        role = table.role_for(user)
        if role == Table.ROLE_GM:
            return table
        if role != Table.ROLE_DENIED:
            raise PermissionDenied("Only the game master may read or change a table.")
    raise Http404("No such table.")


def plot_tables_path(plot):
    """Where the tables of ``plot`` are listed: its own for a master plot, else its campaign's."""
    if plot.is_master:
        return link("plot-tables", plot=plot.pk)
    if plot.campaign_id:
        return link("campaign-tables", campaign=plot.campaign.slug)
    return None


def px(value):
    """A coordinate for reading: at most 2 decimals, no trailing zeros."""
    return f"{round(value, 2):.2f}".rstrip("0").rstrip(".")


def cell(value, size):
    """The grid cell holding coordinate ``value`` (tolerating rounding)."""
    return math.floor(round(value / size, 6))


class Layout:
    """The objects of a table with what their positions read as."""

    def __init__(self, table, objects):
        self.table = table
        self.objects = list(objects)
        self.grid = grid_defaults(table)
        # Topmost first, ties to the newest, as ``protocol._battlemaps`` sorts.
        maps = [o for o in self.objects if o.layer == TableObject.LAYER_MAP]
        maps.sort(key=lambda o: o.created_at, reverse=True)
        maps.sort(key=lambda o: o.z, reverse=True)
        self.maps = maps

    def table_cell(self, obj):
        size = self.grid["size"]
        return [cell(obj.x, size), cell(obj.y, size)]

    def map_cell(self, obj):
        """``(battlemap, [col, row])`` of an object on a battlemap, else ``None``."""
        if obj.layer == TableObject.LAYER_MAP:
            return None
        cx, cy = obj.x + obj.width / 2, obj.y + obj.height / 2
        battlemap = protocol.battlemap_at(self.maps, cx, cy, exclude=obj.pk)
        if battlemap is None:
            return None
        size = protocol._grid_size(battlemap)
        offset_x, offset_y = protocol._grid_offsets(battlemap, size)
        local_x, local_y = protocol._to_local(battlemap, cx, cy)
        return battlemap, [
            cell(local_x - obj.width / 2 - offset_x, size),
            cell(local_y - obj.height / 2 - offset_y, size),
        ]

    def describe(self, obj):
        """One line: kind, source, position, grid, flags."""
        parts = [obj.kind]
        source = token_source(obj)
        if source:
            parts.append(f"{source['kind']} {source['name']}")
        col, row = self.table_cell(obj)
        place = (
            f"cell {col},{row} (x {px(obj.x)}, y {px(obj.y)}), "
            f"{px(obj.width)}×{px(obj.height)} px"
        )
        if obj.rotation:
            place += f", turned {px(obj.rotation)}°"
        if obj.kind == TableObject.KIND_GMINFO:
            data = obj.data if isinstance(obj.data, dict) else {}
            if data.get("section"):
                parts.append("section")
            parts.append(f"icon {data.get('icon', 'info')}")
        if obj.kind == TableObject.KIND_DIE:
            data = obj.data if isinstance(obj.data, dict) else {}
            parts.append(
                f"d{protocol.die_sides(data)} showing {data.get('value')}, "
                f"skin {data.get('skin')}"
            )
        parts.append(place)
        on_map = self.map_cell(obj)
        if on_map:
            battlemap, (map_col, map_row) = on_map
            parts.append(
                f"on map {battlemap.name or battlemap.pk} cell {map_col},{map_row}"
            )
        grid = map_grid(obj)
        if grid:
            parts.append(
                f"grid {px(grid['size'])} px = {px(grid['amount'])} {grid['unit']}"
            )
            if not grid["snap"]:
                parts.append("no snap")
        fog_state = map_fog(obj)
        if fog_state:
            parts.append(fog_line(fog_state))
        parts += [flag for flag in ("hidden", "locked", "fogged") if getattr(obj, flag)]
        return ", ".join(parts)

    def entry(self, obj):
        return Entry(object_path(obj), object_title(obj), self.describe(obj))


def table_objects(table):
    return table.tableobject_set.select_related(
        "character",
        "foe",
        "character_foe__foe",
        "character_foe__character",
        "character_vehicle__vehicle",
        "character_vehicle__character",
        "handout",
        "location",
    ).order_by("z", "created_at")


def object_path(obj):
    return link("table-object", table=obj.table_id, id=obj.pk)


def object_title(obj):
    if not obj.name and obj.kind == TableObject.KIND_DIE:
        return f"d{protocol.die_sides(obj.data)} die"
    return obj.name or f"Unnamed {obj.kind}"


def token_source(obj):
    """``{kind, id, name}`` of the character, NPC, pet, vehicle or foe a token shows."""
    if obj.character_vehicle_id:
        vehicle = obj.character_vehicle
        return {
            "kind": "vehicle",
            "id": vehicle.pk,
            "name": sources.vehicle_name(vehicle),
        }
    if obj.character_foe_id:
        pet = obj.character_foe
        return {"kind": "pet", "id": pet.pk, "name": str(pet)}
    if obj.foe_id:
        return {"kind": "foe", "id": obj.foe_id, "name": obj.foe.name}
    if obj.character_id:
        character = obj.character
        kind = "character" if character.campaign_id else "npc"
        return {"kind": kind, "id": character.pk, "name": character.name}
    return None


def plot_item(obj):
    """``{kind, id, name, path}`` of the handout or location the image is kept
    as in the plot (``plot_items.create_plot_item``), else ``None``."""
    item = obj.plot_item
    if item is None:
        return None
    kind = "handout" if obj.handout_id else "location"
    return {
        "kind": kind,
        "id": item.pk,
        "name": item.name,
        "path": link(kind, plot=item.plot_id, id=item.pk),
    }


def map_grid(obj):
    """``{size, offset, unit, amount, snap}`` of a battlemap's enabled grid, else ``None``.

    ``snap`` is false only for ``grid.snap: false`` (the client's ``readGrid``).
    """
    size = protocol._grid_size(obj)
    if size is None:
        return None
    grid = obj.data["grid"]
    try:
        unit = protocol.clean_unit(grid.get("unit", "m"))
        amount = protocol.clean_amount(grid.get("amount", 1))
    except protocol.ProtocolError:
        unit, amount = "m", 1
    return {
        "size": size,
        "offset": list(protocol._grid_offsets(obj, size)),
        "unit": unit,
        "amount": amount,
        "snap": grid.get("snap") is not False,
    }


def map_fog(obj):
    """``{enabled, active, style, range, unit, explored}`` of a map's ``data.fog``.

    None without it. ``active``: it hides something (map layer, grid on);
    ``range`` is in the grid's unit (default 6 cells); ``explored`` is the
    explored share of the map in percent, 1 to 99 unless none or all of it.
    """
    data = obj.data if isinstance(obj.data, dict) else {}
    if not isinstance(data.get("fog"), dict):
        return None
    settings = fog.fog_settings(obj)
    grid = data.get("grid") if isinstance(data.get("grid"), dict) else {}
    try:
        unit = protocol.clean_unit(grid.get("unit", "m"))
        amount = protocol.clean_amount(grid.get("amount", 1))
    except protocol.ProtocolError:
        unit, amount = "m", 1
    mask = fog.Mask.of(obj)
    total, explored = mask.cols * mask.rows, mask.bits.bit_count()
    share = explored * 100 / total
    if 0 < explored < total:
        share = min(99, max(1, round(share)))
    return {
        "enabled": settings["enabled"],
        "active": fog.is_active(obj),
        "style": settings["style"],
        "range": settings["range"] or fog.DEFAULT_RANGE_CELLS * amount,
        "unit": unit,
        "explored": round(share),
    }


def fog_line(state):
    """A map's fog for its summary line, e.g. "fog of war on, clouds, 9 m, 40 % explored"."""
    if not state["enabled"]:
        return "fog of war off"
    line = "fog of war on"
    if not state["active"]:
        line += " (hiding nothing without the grid)"
    return (
        f"{line}, {state['style']}, {px(state['range'])} {state['unit']}, "
        f"{state['explored']} % explored"
    )


def table_entry(table):
    count = getattr(table, "object_count", None)
    if count is None:
        count = table.tableobject_set.count()
    return Entry(link("table", table=table.pk), table.name, f"{count} objects")


def refuse_unknown(fields, writable):
    unknown = sorted(set(fields) - set(writable))
    if unknown:
        raise ValidationError(
            f"unknown field '{unknown[0]}'; writable: {', '.join(writable)}"
        )


def table_name(fields, default):
    """The checked ``name`` of a new table, ``default`` when not given."""
    refuse_unknown(fields, TABLE_LIST_FIELDS)
    name = fields.get("name", default)
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("name: expected a non-empty string")
    name = name.strip()
    if len(name) > MAX_TABLE_NAME:
        raise ValidationError(f"name: at most {MAX_TABLE_NAME} characters")
    return name


def create_table(create, *args):
    """Create a table through ``operations``; the new table's path."""
    with operation_errors():
        table = create(*args)
    return link("table", table=table.pk)


class CampaignTables(Doc):
    """``/campaigns/<slug>/tables/index.md``: the campaign's tables, for its GM."""

    def read(self):
        campaign = get_object_or_404(Campaign, slug=self.campaign)
        if not campaign.may_edit(self.user):
            raise PermissionDenied("Only the game master may read the tables.")
        tables = campaign.table_set.annotate(object_count=Count("tableobject"))
        intro = (
            f"The virtual tables of the campaign "
            f"[{campaign.name}]({link('campaign', slug=campaign.slug)})."
        )
        intro += (
            f" A table holds {TABLE_HOLDS}; its object list says how to add each "
            'kind. Write {"name": ...} here to create a table; it starts with the '
            "campaign's picture as its map and a token for every player character."
        )
        return index(
            f"Tables of {campaign.name}",
            {"Tables": [table_entry(table) for table in tables]},
            intro,
        )

    def write(self, fields):
        campaign = get_object_or_404(Campaign, slug=self.campaign)
        if not campaign.may_edit(self.user):
            raise PermissionDenied("Only the game master may create a table.")
        name = table_name(fields, campaign.name[:MAX_TABLE_NAME])
        return create_table(operations.create_campaign_table, campaign, self.user, name)


class PlotTables(Doc):
    """``/plots/<id>/tables/index.md``: a master plot's tables, for staff."""

    def read(self):
        plot = get_object_or_404(Plot.objects.select_related("campaign"), pk=self.plot)
        if not plot.is_master:
            raise Http404(
                "Only master plots have tables of their own; a campaign's tables "
                "are linked from its campaign document."
            )
        if not plot.may_edit(self.user):
            raise PermissionDenied("Only staff may read the tables of a master plot.")
        tables = plot.tables.annotate(object_count=Count("tableobject"))
        intro = (
            f"The virtual tables prepared for the master plot "
            f"[{plot.name}]({link('plot', plot=plot.pk)}); a campaign adopting "
            "the plot gets a copy of them."
        )
        intro += (
            f" A table holds {TABLE_HOLDS}; its object list says how to add each "
            'kind. Write {"name": ...} here to create an empty table.'
        )
        return index(
            f"Tables of {plot.name}",
            {"Tables": [table_entry(table) for table in tables]},
            intro,
        )

    def write(self, fields):
        plot = get_object_or_404(Plot.objects.select_related("campaign"), pk=self.plot)
        if not plot.is_master:
            raise Http404("Only master plots have tables of their own.")
        if not plot.may_edit(self.user):
            raise PermissionDenied("Only staff may create the tables of a master plot.")
        name = table_name(fields, plot.name[:MAX_TABLE_NAME])
        return create_table(operations.create_master_table, plot, name)


def _settings_lines(table):
    lines = [f"* Background colour: {table.background_color}"]
    if table.cloth_image:
        lines.append(f"* Cloth image: {absolute_url(table.cloth_image.url)}")
    cloth = pattern(table)
    if cloth["enabled"]:
        lines.append(
            f"* Cloth pattern: {cloth['key']}, colour {cloth['color'] or 'automatic'}, "
            f"opacity {px(cloth['opacity'])}, scale {px(cloth['scale'])}"
        )
    else:
        lines.append("* Cloth pattern: off")
    effect = table_effect(table)
    if effect["kind"] == "none":
        lines.append("* Animated effect: none")
    else:
        lines.append(
            f"* Animated effect: {effect['kind']}, {effect['layer']} the objects, "
            f"intensity {px(effect['intensity'])}"
        )
    view = start_view(table)
    if view:
        size = grid_defaults(table)["size"]
        lines.append(
            f"* Start view: centre cell {cell(view['x'], size)},"
            f"{cell(view['y'], size)} (x {px(view['x'])}, y {px(view['y'])}), "
            f"zoom {px(view['scale'])}"
        )
    else:
        lines.append("* Start view: none, the table opens showing everything")
    lines.append(f"* Ghost cursors: {'on' if cursors_enabled(table) else 'off'}")
    return lines


class TableDoc(Doc):
    """``/tables/<id>.md``: settings, grid and an overview of the objects."""

    def read(self):
        table = gm_table(self.user, self.table)
        layout = Layout(table, table_objects(table))
        grid = layout.grid
        if table.campaign_id:
            owner = f"campaign {table.campaign.name}"
        else:
            owner = f"master plot {table.plot.name}"
        body = [
            "## Settings\n\n" + "\n".join(_settings_lines(table)),
            "## Grid\n\n"
            f"Positions are cells of the table grid: {px(grid['size'])} px cells, "
            f"cell 0,0 at x 0, y 0, counted from an object's top-left corner. "
            f"New battlemaps get a grid of {px(grid['size'])} px = "
            f"{px(grid['amount'])} {grid['unit']}. A battlemap has its own grid; "
            "an object lying on one also shows its cell there.",
        ]
        overview = []
        shown = 0
        gm_infos = [o for o in layout.objects if o.kind == TableObject.KIND_GMINFO]
        groups = [
            (
                title,
                [
                    o
                    for o in layout.objects
                    if o.layer == layer and o.kind != TableObject.KIND_GMINFO
                ],
                "Nothing on this layer.",
            )
            for layer, title in LAYER_TITLES.items()
        ]
        # Pins of GM info in reading order, top to bottom and left to right.
        gm_infos.sort(key=lambda o: (o.y, o.x))
        groups.append(("GM info", gm_infos, "No GM info yet."))
        for title, objects, empty in groups:
            lines = [bullet(layout.entry(o)) for o in objects[: OVERVIEW_LIMIT - shown]]
            shown += len(lines)
            if len(lines) < len(objects):
                lines.append(f"* … {len(objects) - len(lines)} more in the object list")
            overview.append(
                f"### {title} ({len(objects)})\n\n" + ("\n".join(lines) or empty)
            )
        body.append(
            "## Objects\n\nBottom to top: the map layer, the objects layer, the "
            "tokens layer; inside a layer by stacking order. Then the GM info "
            "(headings and texts only the game master sees, pinned to a point), "
            'top to bottom. A die reads like "die, d20 showing 17, skin bronze": '
            "its type, the value it shows and its skin, then its place.\n\n"
            + DICE_HELP
            + "\n\n"
            + "\n\n".join(overview)
        )
        scope = (
            {"campaign": link("campaign", slug=table.campaign.slug)}
            if table.campaign_id
            else {"plot": link("plot", plot=table.plot_id)}
        )
        # Maps and images for the table follow its world's image prompt.
        world = (
            resolve.campaign_world(table.campaign)
            if table.campaign_id
            else resolve.plot_world(table.plot)
        )
        if (
            world
            and world.slug
            and readable_worlds(self.user).filter(pk=world.pk).exists()
        ):
            scope["image_prompt"] = link("world-image-prompt", world=world.slug)
        return document(
            "table",
            table.name,
            "\n\n".join(body),
            description=f"Virtual table of the {owner}, {len(layout.objects)} objects.",
            resource=table.get_absolute_url(),
            editable=True,
            fields=TABLE_FIELDS,
            **scope,
            master=table.is_master,
            objects=link("table-objects", table=table.pk),
            sources=link("table-sources", table=table.pk),
            background_color=table.background_color,
            cloth_image=absolute_url(table.cloth_image.url)
            if table.cloth_image
            else None,
            pattern=pattern(table),
            grid_defaults=grid,
            start_view=start_view(table),
            effect=table_effect(table),
            cursors=cursors_enabled(table),
            player_permissions=None if table.is_master else player_permissions(table),
        )

    def write(self, fields):
        table = gm_table(self.user, self.table)
        refuse_unknown(fields, TABLE_FIELDS)
        if not fields:
            raise ValidationError(
                f"Nothing to change; writable: {', '.join(TABLE_FIELDS)}"
            )
        patch = dict(fields)
        if "name" in patch:
            patch["name"] = table_name({"name": patch["name"]}, None)
        cleaned = {}
        for field, value in patch.items():
            if field == "start_view":
                continue
            cleaned.update(clean_table_field(table, field, value))
        view = patch.get("start_view")
        if isinstance(view, dict):
            # A cell of the grid this write leaves the table with.
            grid = cleaned.get("grid_defaults") or grid_defaults(table)
            patch["start_view"] = view_from_cell(grid["size"], view)
        if "start_view" in patch:
            clean_table_field(table, "start_view", patch["start_view"])
        with operation_errors():
            operations.update_table(table, patch)
        return link("table", table=table.pk)


def clean_table_field(table, field, value):
    """``table.update``'s cleaning of one field; the error names the field."""
    try:
        return clean_table_patch(table, {field: value})
    except ProtocolError as error:
        raise ValidationError(f"{field}: {error}") from None


def view_from_cell(size, view):
    """A start view given by ``{col, row, scale}`` (cells of ``size`` px) as ``{x, y, scale}``."""
    if set(view) != {"col", "row", "scale"}:
        return view
    for axis in ("col", "row"):
        value = view[axis]
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValidationError(f"start_view.{axis}: expected a number")
    return {
        "x": (view["col"] + 0.5) * size,
        "y": (view["row"] + 0.5) * size,
        "scale": view["scale"],
    }


class ObjectsIndex(Doc):
    """``/tables/<id>/objects/index.md``: every object; writing creates one."""

    def read(self):
        table = gm_table(self.user, self.table)
        layout = Layout(table, table_objects(table))
        sections = {
            title: [layout.entry(o) for o in layout.objects if o.kind == kind]
            for kind, title in KIND_TITLES.items()
        }
        intro = (
            f"Objects of the table [{table.name}]({link('table', table=table.pk)}), "
            f"positions in cells of its {px(layout.grid['size'])} px grid. Things "
            f"to add: {link('table-sources', table=table.pk)}.\n\n" + creator_help()
        )
        return index(f"Objects of {table.name}", sections, intro)

    def write(self, fields):
        table = gm_table(self.user, self.table)
        obj = create_object(table, self.user, fields)
        return object_path(obj)


class ObjectDoc(Doc):
    """``/tables/<id>/objects/<uuid>.md``: one object with its data."""

    def read(self):
        table = gm_table(self.user, self.table)
        obj = table_objects(table).filter(pk=self.id).first()
        if obj is None:
            raise Http404("No such object on this table.")
        layout = Layout(table, table_objects(table).filter(layer=TableObject.LAYER_MAP))
        on_map = layout.map_cell(obj)
        data = dict(obj.data) if isinstance(obj.data, dict) else {}
        body = ""
        if obj.kind in TEXT_KINDS:
            # The text of a note or GM info is the body.
            body = data.pop("text", None) or ""
        return document(
            "table object",
            object_title(obj),
            body,
            description=layout.describe(obj),
            resource=table.get_absolute_url(),
            editable=True,
            fields=object_fields(obj.kind),
            table=link("table", table=table.pk),
            kind=obj.kind,
            layer=obj.layer,
            cell=layout.table_cell(obj),
            map={"object": object_path(on_map[0]), "cell": on_map[1]}
            if on_map
            else None,
            x=obj.x,
            y=obj.y,
            width=obj.width,
            height=obj.height,
            rotation=obj.rotation,
            z=obj.z,
            hidden=obj.hidden,
            locked=obj.locked,
            fogged=obj.fogged,
            grid=map_grid(obj),
            fog=map_fog(obj),
            source=token_source(obj),
            plot_item=plot_item(obj),
            url=absolute_url(obj.get_url()),
            controlled_by=sorted(user.username for user in obj.controlled_by.all()),
            data=data,
        )

    def write(self, fields):
        table = gm_table(self.user, self.table)
        obj = get_table_object(table, self.id)
        fields = dict(fields) if isinstance(fields, dict) else fields
        if isinstance(fields, dict) and "convert_to" in fields:
            return self.convert(table, obj, fields)
        actions = set()
        for name in ACTION_FIELDS:
            if isinstance(fields, dict) and name in fields:
                refuse_unknown(fields, object_fields(obj.kind))
                if _flag(fields, name):
                    actions.add(name)
                del fields[name]
        answer = object_path(obj)
        if fields or not actions:
            patch = object_patch(table, obj, fields)
            with operation_errors():
                obj, carried = operations.update_object(table, obj.pk, patch)
            if carried:
                answer += (
                    f"; the map carried {len(carried)} token(s) along: "
                    + ", ".join(object_path(token) for token in carried)
                )
        if "reset_fog" in actions:
            with operation_errors():
                operations.reset_fog(table, obj)
            answer += "; its fog of war is explored afresh"
        if "remove_battlemap" in actions:
            with operation_errors():
                operations.remove_battlemap(table, obj)
            answer += "; it is a plain image now"
        if "roll" in actions:
            with operation_errors():
                obj = operations.change_die(table, obj.pk, roll=True, by=self.user.pk)
            answer += f"; it rolled a {obj.data['value']}"
        return answer

    def convert(self, table, obj, fields):
        """``convert_to``: a note becomes GM info, GM info a hidden note."""
        refuse_unknown(fields, object_fields(obj.kind))
        if len(fields) > 1:
            raise ValidationError(
                "convert_to: write it alone, then change the converted object"
            )
        target = convert.TARGETS[obj.kind]
        if fields["convert_to"] != target:
            raise ValidationError(f'convert_to: "{target}" for a {obj.kind}')
        with operation_errors():
            convert.convert_objects(table, [obj.pk], target)
        what = "GM info" if target == TableObject.KIND_GMINFO else "a hidden note"
        return f"{object_path(obj)}; it is {what} now"

    def delete(self):
        table = gm_table(self.user, self.table)
        obj = get_table_object(table, self.id)
        with operation_errors():
            operations.delete_object(table, obj)


def object_fields(kind):
    """The fields an object row write takes, with its kind's ``data`` keys."""
    keys = DATA_KEYS.get(kind, {})
    data = "Changes of the object's data, merged key by key: " + "; ".join(
        f"{key}: {hint}" for key, hint in keys.items()
    )
    if kind in TEXT_KINDS:
        data += ". The text is the document's body."
    fields = {**OBJECT_FIELDS, "data": data}
    if kind == TableObject.KIND_GMINFO:
        # Always hidden, never resized: its centre is the point it is pinned to.
        for name in GMINFO_FIXED:
            del fields[name]
        fields["position"] = (
            "Moves the pin. Like every object, its box's top-left corner goes "
            f"to the position; the pin marks the centre of its {protocol.GMINFO_SIZE} "
            "px box. " + POSITION_HINT
        )
    if kind in CONVERT_HINTS:
        fields["convert_to"] = CONVERT_HINTS[kind]
    if kind in (TableObject.KIND_MAP, TableObject.KIND_IMAGE):
        fields["reset_fog"] = RESET_FOG_HINT
        fields["remove_battlemap"] = REMOVE_BATTLEMAP_HINT
    if kind == TableObject.KIND_DIE:
        fields["roll"] = ROLL_HINT
    return fields


def _flag(fields, name):
    value = fields[name]
    if not isinstance(value, bool):
        raise ValidationError(f"{name}: expected true or false")
    return value


def object_patch(table, obj, fields):
    """The ``object.update`` patch of a row write, checked against ``DATA_KEYS``."""
    writable = object_fields(obj.kind)
    refuse_unknown(fields, writable)
    if not fields:
        raise ValidationError(f"Nothing to change; writable: {', '.join(writable)}")
    patch = {}
    if "name" in fields:
        name = fields["name"]
        if not isinstance(name, str):
            raise ValidationError("name: expected a string")
        if len(name.strip()) > MAX_NAME:
            raise ValidationError(f"name: at most {MAX_NAME} characters")
        patch["name"] = name.strip()
    for flag in ("hidden", "locked"):
        if flag in fields:
            patch[flag] = _flag(fields, flag)
    if "layer" in fields:
        if fields["layer"] not in LAYERS:
            raise ValidationError(f"layer: one of {choices(LAYERS)}")
        patch["layer"] = fields["layer"]
    for name in ("x", "y", "width", "height", "rotation"):
        if name in fields:
            value = fields[name]
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValidationError(f"{name}: expected a number")
            patch[name] = value
    if "position" in fields:
        if "x" in fields or "y" in fields:
            raise ValidationError("position: give either position or x and y")
        position = parse_position(fields["position"])
        with operation_errors():
            box = place(
                table,
                position,
                patch.get("width", obj.width),
                patch.get("height", obj.height),
            )
        patch["x"], patch["y"] = box["x"], box["y"]
        if isinstance(position, dict) and "on" in position:
            # On a battlemap's cell the object turns with the map.
            patch["rotation"] = box["rotation"]
    if "data" in fields:
        patch["data"] = object_data(obj, fields["data"])
    return patch


def object_data(obj, data):
    """A row write's ``data``, limited to the keys of the object's kind."""
    keys = DATA_KEYS.get(obj.kind, {})
    if not isinstance(data, dict):
        raise ValidationError("data: expected an object")
    unknown = sorted(set(data) - set(keys))
    if unknown:
        raise ValidationError(
            f"data: unknown key '{unknown[0]}' for a {obj.kind}; "
            f"writable: {', '.join(keys) or 'none'}"
        )
    if "text" in data:
        limit = (
            protocol.GMINFO_MAX_TEXT
            if obj.kind == TableObject.KIND_GMINFO
            else MAX_NOTE_CHARACTERS
        )
        if not isinstance(data["text"], str):
            raise ValidationError("data.text: expected a string")
        if len(data["text"]) > limit:
            raise ValidationError(f"data.text: at most {limit} characters")
    if "color" in data and not (
        isinstance(data["color"], str) and COLOR_RE.fullmatch(data["color"])
    ):
        raise ValidationError(f"data.color: expected {COLOR_HINT}")
    if obj.kind == TableObject.KIND_GMINFO and "icon" in data:
        if data["icon"] not in protocol.GMINFO_ICONS:
            raise ValidationError(f"data.icon: one of {choices(protocol.GMINFO_ICONS)}")
    if obj.kind == TableObject.KIND_TOKEN and "shape" in data:
        if data["shape"] not in ("round", "square"):
            raise ValidationError("data.shape: round or square")
    if obj.kind == TableObject.KIND_DIE:
        sides = protocol.die_sides(obj.data)
        if "sides" in data:
            sides = die_sides("data.sides", data["sides"])
        if "value" in data:
            die_value("data.value", data["value"], sides)
        if "skin" in data and data["skin"] not in DICE_SKINS:
            raise ValidationError(f"data.skin: one of {choices(DICE_SKINS)}")
    grid = data.get("grid")
    if grid is not None:
        if not isinstance(grid, dict):
            raise ValidationError("data.grid: expected an object")
        unknown = sorted(set(grid) - set(GRID_KEYS))
        if unknown:
            raise ValidationError(
                f"data.grid: unknown key '{unknown[0]}'; keys: {', '.join(GRID_KEYS)}"
            )
        # A grid is changed key by key, like the inspector does.
        data = {**data, "grid": {**(obj.data or {}).get("grid", {}), **grid}}
    fog_patch = data.get("fog")
    if fog_patch is not None:
        if not isinstance(fog_patch, dict):
            raise ValidationError("data.fog: expected an object")
        unknown = sorted(set(fog_patch) - set(FOG_KEYS))
        if unknown:
            raise ValidationError(
                f"data.fog: unknown key '{unknown[0]}'; keys: {', '.join(FOG_KEYS)}"
            )
        # Changed key by key too; protocol.clean_fog checks the values.
        current = (obj.data or {}).get("fog")
        current = current if isinstance(current, dict) else {}
        data = {**data, "fog": {**current, **fog_patch}}
    return data


patterns = [
    path(
        "campaigns/<slug:campaign>/tables/index.md",
        CampaignTables,
        name="campaign-tables",
    ),
    path("plots/<int:plot>/tables/index.md", PlotTables, name="plot-tables"),
    path("tables/<int:table>.md", TableDoc, name="table"),
    path("tables/<int:table>/objects/index.md", ObjectsIndex, name="table-objects"),
    path("tables/<int:table>/objects/<uuid:id>.md", ObjectDoc, name="table-object"),
]

PROMPT_NOTES = """\
Building a table:
- Research first: read the plot (/plots/<id>.md, /plots/<id>/index.md) and \
search the world's wiki for the places of the scenes you lay out.
- Read the table (/tables/<id>.md): its settings, its grid and what lies on \
it. Positions are cells of the table grid, counted from an object's top-left \
corner. /tables/<id>/sources.md lists what you can add, with ids; the intro \
of /tables/<id>/objects/index.md documents every kind you can create there.
- Maps lie on the map layer. Upload a battlemap with \
table_upload_url(path, fields) ("kind": "map", with "columns" or "grid") and \
curl the file to the URL, or add a location's, handout's or wiki page's \
image ("kind": "plot_item" or "wiki_item") with "layer": "map". Such an \
image has no grid until you write one into its data on its object \
document; tokens need that grid to go "on" it.
- A battlemap with a grid can hide what the party hasn't explored yet: write \
"data": {"fog": {"enabled": true}} (with "range" and "style" if you like) \
on its object document. Player characters' tokens reveal it as they move; \
foes, NPCs and notes the game master controls in unexplored fog stay \
hidden from the players until a character comes near (pets and what players control \
stay in sight). "reset_fog": true explores a map afresh, and \
"remove_battlemap": true makes it a plain image again.
- Write what only the game master needs, such as secrets, background, scene \
notes and reminders, as GM info ("kind": "gminfo": its name is the heading, \
its "text" Markdown, its "icon" a sigil), pinned where it applies, such as \
the room it describes on a battlemap. Give each chapter or map a heading: GM \
info with "section": true, which stays readable zoomed out. Players never \
see GM info, so don't write such text as hidden notes; an element's gm_notes \
("kind": "plot_item", "show": "gm_notes") become GM info too.
- Notes are for text the players will read, such as handouts, letters or \
what a scene shows them. Hide those the players should discover later \
("hidden": true) until the game master reveals them, like foes and secret \
NPCs; a sign they see at once stays visible. Old tables may still hold GM \
text as hidden notes: write "convert_to": "gminfo" on such a note's \
document to turn it into GM info.
- Tokens ("kind": "token", "source" from sources.md) go onto a map with \
"position": {"on": "<map id>", "col": c, "row": r}; "auto" and "near" take a \
spot that covers nothing, so they never land on a map. Keep foes and secret \
NPCs hidden until they appear.
- Use props and paths sparingly, where they help play. Place a die ("kind": \
"die", "sides", "value") where the group tracks a number during play; write \
"data": {"value": n} on its document to set it and "roll": true to roll it.
- Set the table's "start_view" on the first scene.
- Change or move an object through its own document \
(/tables/<id>/objects/<uuid>.md). Read the table again at the end and check \
every object's place and visibility."""
