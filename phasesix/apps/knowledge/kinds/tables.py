"""Virtual tables (``apps.table``) as documents: the tables of a campaign or
master plot, a table with its settings and objects, and its objects one by one.

Only the table's game master reads them (``Table.role_for`` is ``gm``: the
campaign's game master, staff for a master plot's table), because they show
hidden objects, GM notes and every token source. A player or viewer of the
table gets a 403, anyone else a 404, so the documents never show players
what the table hides from them. Searching leaves tables out.

Positions are shown, and given, in cells of the *table grid*: cells of the
table's ``grid_defaults.size`` px (the grid new battlemaps get), with cell
0, 0 at x 0, y 0, and always in world px as well. An object's cell is the
one holding its top-left corner. An object lying on a battlemap also shows
the cell of the map's own grid (``protocol.battlemap_at``, as the table's
token rule finds it). ``table_creators`` creates objects through the object
list, ``table_placement`` turns a ``position`` into a box.
"""

import math

from django.core.exceptions import PermissionDenied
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
from apps.knowledge.kinds.table_creators import create_object, creator_help
from apps.plots.models import Plot
from apps.table import protocol
from apps.table.models import Table, TableObject
from apps.table.permissions import player_permissions
from apps.table.table_settings import (
    cursors_enabled,
    grid_defaults,
    pattern,
    start_view,
    table_effect,
)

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
}
# The table document lists at most this many objects; the object list has all.
OVERVIEW_LIMIT = 300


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
        parts += [flag for flag in ("hidden", "locked") if getattr(obj, flag)]
        return ", ".join(parts)

    def entry(self, obj):
        return Entry(object_path(obj), object_title(obj), self.describe(obj))


def table_objects(table):
    return table.tableobject_set.select_related(
        "character", "foe", "character_foe__foe", "character_foe__character"
    ).order_by("z", "created_at")


def object_path(obj):
    return link("table-object", table=obj.table_id, id=obj.pk)


def object_title(obj):
    return obj.name or f"Unnamed {obj.kind}"


def token_source(obj):
    """``{kind, id, name}`` of the character, NPC, pet or foe a token shows."""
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


def map_grid(obj):
    """``{size, offset, unit, amount}`` of a battlemap's enabled grid, else ``None``."""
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
    }


def table_entry(table):
    count = getattr(table, "object_count", None)
    if count is None:
        count = table.tableobject_set.count()
    return Entry(link("table", table=table.pk), table.name, f"{count} objects")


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
        return index(
            f"Tables of {campaign.name}",
            {"Tables": [table_entry(table) for table in tables]},
            intro,
        )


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
        return index(
            f"Tables of {plot.name}",
            {"Tables": [table_entry(table) for table in tables]},
            intro,
        )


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
        for layer, title in LAYER_TITLES.items():
            objects = [o for o in layout.objects if o.layer == layer]
            lines = [bullet(layout.entry(o)) for o in objects[: OVERVIEW_LIMIT - shown]]
            shown += len(lines)
            if len(lines) < len(objects):
                lines.append(f"* … {len(objects) - len(lines)} more in the object list")
            overview.append(
                f"### {title} ({len(objects)})\n\n"
                + ("\n".join(lines) or "Nothing on this layer.")
            )
        body.append(
            "## Objects\n\nBottom to top: the map layer, the objects layer, the "
            "tokens layer; inside a layer by stacking order.\n\n"
            + "\n\n".join(overview)
        )
        scope = (
            {"campaign": link("campaign", slug=table.campaign.slug)}
            if table.campaign_id
            else {"plot": link("plot", plot=table.plot_id)}
        )
        return document(
            "table",
            table.name,
            "\n\n".join(body),
            description=f"Virtual table of the {owner}, {len(layout.objects)} objects.",
            resource=table.get_absolute_url(),
            editable=False,
            fields={},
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
        if obj.kind == TableObject.KIND_NOTE:
            # The note's text is the body.
            body = data.pop("text", None) or ""
        return document(
            "table object",
            object_title(obj),
            body,
            description=layout.describe(obj),
            resource=table.get_absolute_url(),
            editable=False,
            fields={},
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
            grid=map_grid(obj),
            source=token_source(obj),
            url=absolute_url(obj.get_url()),
            controlled_by=sorted(user.username for user in obj.controlled_by.all()),
            data=data,
        )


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
image ("kind": "plot_item" or "wiki_item") with "layer": "map".
- Hide what the players should discover ("hidden": true) until the game \
master reveals it. Notes for the game master, such as an element's \
gm_notes, stay hidden.
- Tokens ("kind": "token", "source" from sources.md) go onto a map with \
"position": {"on": "<map id>", "col": c, "row": r}; "auto" and "near" take a \
spot that covers nothing, so they never land on a map. Keep foes and secret \
NPCs hidden until they appear.
- Use props and paths sparingly, where they help play.
- Set the table's "start_view" on the first scene.
- Change or move an object through its own document \
(/tables/<id>/objects/<uuid>.md). Read the table again at the end and check \
every object's place and visibility."""
