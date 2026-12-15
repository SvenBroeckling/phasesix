"""The scene of the "Try the table" sandbox (``table:sandbox``, ``views.pages.SandboxView``).

Taflor's demo table (taflor.org/demo/, ``website/demo/scene.js`` at Taflor 1.6.0) with PhaseSix
characters and foes as its tokens. On stormy nights someone hangs a lantern on the cliffs above
the fishing village of Kesterby, and ships run onto the rocks below. The first view shows a note
that says what to try and the battlemap of the wreckers' sea cave: three heroes on the jetty, a
wrecker by the lantern and Maud Garrow hidden in the tunnel, a measured bow shot, a GM info pin
and a die. Right of it, and reached through the saved views, three pictures show the way down to
the cave, joined by an animated path, with two more GM info pins.

The scene is built here and handed to Taflor's sandbox page (``static/table/js/sandbox/main.js``
on ``SandboxSync``) with ``api.offline_config``: the table lives in the browser, the config has
no endpoint, socket or CSRF token, and nothing a visitor does reaches the server. Nothing here
reads the database either. The tokens are a few public PhaseSix characters and foes whose
portraits ship as static files (``static/table_phasesix/sandbox/``, see its ``README.txt``),
with their names, health and initiative as they were when the scene was made.

The cells, sizes and layouts are ``scene.js``'s. Every object comes in the table's v2 shape
(Taflor SPEC §6.5). The texts are PhaseSix's (gettext), translated from ``scene.js``.
"""

import math

from django.templatetags.static import static
from django.utils.translation import get_language, pgettext
from django.utils.translation import gettext as _
from taflor_server.note_markup import note_html

#: The sandbox's token source provider: its tokens link no record of the site.
PROVIDER = "sandbox"
#: The two users of the scene; the visitor is one of them (``?as=player``).
GM_ID = 1
PLAYER_ID = 2

CELL = 64
MAP_COLUMNS = 20
MAP_ROWS = 14
MAP_WIDTH = MAP_COLUMNS * CELL
MAP_HEIGHT = MAP_ROWS * CELL
MAP_LEFT = -MAP_WIDTH / 2
MAP_TOP = -MAP_HEIGHT / 2
MAP_RIGHT = MAP_LEFT + MAP_WIDTH
MAP_BOTTOM = MAP_TOP + MAP_HEIGHT
#: The space between the note and the battlemap.
GAP = 40
VIEW_MARGIN = 24
#: A portrait screen starts on the heroes, the wrecker and the tunnel: the top left corner
#: and the width in cells.
PORTRAIT_CORNER = ((4.4, 4.6), 9.9)
PORTRAIT_NOTE_SHOWN = 430
#: A phone held sideways starts on these rows (first row, count) left of this column.
SIDEWAYS_ROWS = (4.6, 3.8)
SIDEWAYS_RIGHT = 15.3
GM_INFO_SIZE = 32
LINE_HEIGHT = 8
DIE_SIZE = 64
#: The fog clears this many cells around a hero.
FOG_RANGE = 6

# ---- The adventure ----------------------------------------------------------------------
# Where things lie on the battlemap (sea-cave.webp, 96 px of the image to a cell), in cells.

HERO_CELLS = ((11, 7), (12, 7), (13, 7))
#: The wrecker by the lantern, then Maud in the tunnel.
FOE_CELLS = ((7, 5), (5, 11))
#: The last foe hides in the tunnel until the GM shows it.
HIDDEN_FOES = 1
SHOT = ((11.5, 7.5), (7.5, 5.5))
TUNNEL_PIN = (7.2, 10)
DIE_POINT = (8.9, 8)
#: The path ends where the jetty meets the edge of the battlemap, in cells. It stays off the
#: map: a path in unexplored fog would never reach the players.
ROUTE_END = (20.25, 7.1)
#: The pictures right of the battlemap, top to bottom, with a gap and the path's lane beside
#: them.
PICTURE_WIDTH = 420
PICTURE_HEIGHT = 280
PICTURE_GAP = 28
PICTURE_ASIDE = 200
#: The last picture lines up with the jetty: the path leaves it straight for the cave.
LAST_PICTURE_ROW = 7.1
#: The line under the battlemap that says where the artwork comes from.
CREDIT_HEIGHT = 28
#: The "Try this" note's width, and its height for the game master's and the player's list
#: (the player's is shorter) by language: the texts' length in the skins' note font, with
#: some room. ``scene.js`` has (360, 580) and (360, 530) for its English in another font.
NOTE_WIDTH = 360
NOTE_HEIGHTS = {"en": (610, 560), "de": (760, 660)}

#: Token border colours by kind, as ``providers.tokens.BORDER_COLORS``.
BORDERS = {"character": "#3d8bfd", "foe": "#dc3545"}
BORDER_WIDTH = 3

#: The scene's own roll in the bar (``SandboxRoll``), rolled by the browser's dice system.
ROLL_EXPRESSION = "4d6"

# ---- The tokens -------------------------------------------------------------------------
# Public characters and foes of phasesix.org: (id, name, image, health, initiative dice,
# tiebreak). Characters roll their Quickness, foes their Dexterity
# (``dice.initiative``). Maud has no foe of her own: her portrait was made for the scene.

HEROES = (
    (536, "Miles Mason", "miles-mason.webp", 11, 4, (4, 3)),
    (534, "Clarisse Loupe", "clarisse-loupe.webp", 10, 2, (2, 1)),
    (535, "Ralph Arendt", "ralph-arendt.webp", 10, 1, (1, 2)),
)


def foes():
    """The foes: (id, name, image, health, initiative dice, tiebreak)."""
    return (
        (312, _("Coastal Smuggler"), "coastal-smuggler.webp", 6, 3, (3, 3)),
        (101, "Maud Garrow", "maud-garrow.webp", 9, 3, (3, 3)),
    )


def asset(name):
    """The URL of a file of the scene (``static/table_phasesix/sandbox/``)."""
    return static(f"table_phasesix/sandbox/{name}")


def point(column, row):
    """The world point of a cell position."""
    return (MAP_LEFT + column * CELL, MAP_TOP + row * CELL)


def rounded(value):
    """``value`` to two decimals, as ``scene.js`` rounds."""
    return round(value * 100) / 100


# ---- Text -------------------------------------------------------------------------------


def story():
    return _(
        "*On stormy nights someone hangs a lantern on the cliffs above Kesterby, and ships "
        "steer for it onto the rocks. The heroes have climbed down to the sea cave below to "
        "find out who.*"
    )


def try_text():
    return "\n".join(
        [
            _("**Try this**"),
            "",
            story(),
            "",
            _("- Drag a hero. The fog of war clears where the heroes go."),
            _("- Measure: press **M** or the ruler button, then drag."),
            _("- **Roll dice** in the bar above."),
            _("- Right-click a token (on a phone: hold it) to start a combat round."),
            _(
                "- **Add** in the bar below puts notes, paths, dice and more on the table."
            ),
            _(
                "- The round pins are GM info, and the dimmed foe is hidden. Switch to "
                "**Player** to see what your players see."
            ),
            _("- **Saved views** in the bar below jumps to the way down to the cave."),
            "",
            _("Everything stays in your browser."),
        ]
    )


def player_text():
    return "\n".join(
        [
            _("**You are a player now**"),
            "",
            story(),
            "",
            _("- Drag a hero. The fog of war clears where the heroes go."),
            _(
                "- What the game master hid is gone: a foe, the GM info, whatever lies in "
                "the fog."
            ),
            _("- Measure: press **M** or the ruler button, then drag."),
            _("- **Roll dice** in the bar above."),
            _(
                "- Hold the mouse button or your finger on a spot: everyone at the table "
                "sees the ping."
            ),
            _("- **Saved views** in the bar below jumps to the way down to the cave."),
            "",
            _("Everything stays in your browser."),
        ]
    )


def tunnel_text():
    return "\n\n".join(
        [
            _(
                "Maud Garrow waits in the tunnel with a loaded crossbow. When a hero picks "
                "up the lantern on the hatch cover, she shoots and runs up the tunnel to the "
                "clifftop."
            ),
            _(
                "**Only you see this pin.** Her token is hidden too: right-click it and "
                "choose **Show to players** when she steps out. Double-click a pin to edit "
                "it."
            ),
        ]
    )


def lantern_text():
    return _(
        "Maud, the widow of Kesterby's old harbour master, hangs it there. Ships take it "
        "for the harbour light and steer onto the rocks below. Last week it was the *Grey "
        "Heron*, and what is left of her lies in the cave."
    )


def village_text():
    return _(
        "Bram the cooper buys the wreckers' barrels and paints over the ships' marks. If "
        "the heroes bring Maud back, the village pays them 30 silver, and Bram leaves for "
        "Saltby before dawn."
    )


def credit_text():
    return _(
        "Map and pictures: AI-generated with FLUX.3 [klein], CC0 1.0 by Sven Bröckling"
    )


def pictures():
    """The pictures of the way down, in the order the path visits them, and the GM info
    pinned to some of them: (id, name, file, pin)."""
    return (
        (
            "kesterby",
            "Kesterby",
            "kesterby.webp",
            (_("What happens next"), village_text(), "person"),
        ),
        (
            "false-light",
            _("The lantern on the cliff"),
            "false-light.webp",
            (_("Who hangs the lantern"), lantern_text(), "secret"),
        ),
        ("cave-mouth", _("The stair to the cave"), "cave-mouth.webp", None),
    )


PICTURE_COUNT = 3


def picture_box(index):
    """The box (left, top, width, height) of the ``index``th picture."""
    last = point(0, LAST_PICTURE_ROW)[1] - PICTURE_HEIGHT / 2
    return (
        MAP_RIGHT + PICTURE_ASIDE,
        last - (PICTURE_COUNT - 1 - index) * (PICTURE_HEIGHT + PICTURE_GAP),
        PICTURE_WIDTH,
        PICTURE_HEIGHT,
    )


# ---- Objects ----------------------------------------------------------------------------


def table_object(object_id, kind, name, x, y, width, height, z, **fields):
    """A complete object in the v2 shape."""
    return {
        "id": object_id,
        "kind": kind,
        "name": name,
        "x": rounded(x),
        "y": rounded(y),
        "width": rounded(width),
        "height": rounded(height),
        "rotation": 0,
        "z": z,
        "layer": "objects",
        "hidden": False,
        "locked": False,
        "url": None,
        "controlled_by": [],
        "source": None,
        "owner": None,
        "data": {},
        **fields,
    }


def note(object_id, name, text, box, z, **look):
    x, y, width, height = box
    return table_object(
        object_id,
        "note",
        name,
        x,
        y,
        width,
        height,
        z,
        data={"text": text, **look},
        html=note_html(text),
    )


def gm_info(object_id, name, text, at, z, icon):
    return table_object(
        object_id,
        "gminfo:gminfo",
        name,
        at[0] - GM_INFO_SIZE / 2,
        at[1] - GM_INFO_SIZE / 2,
        GM_INFO_SIZE,
        GM_INFO_SIZE,
        z,
        hidden=True,
        data={"text": text, "icon": icon, "section": False},
        html=note_html(text),
    )


def measure_line(object_id, name, color, z, start, end):
    """A measured line from world point ``start`` to ``end``. It starts at the left centre
    of its box, which turns around its centre."""
    length = math.hypot(end[0] - start[0], end[1] - start[1])
    angle = rounded(math.degrees(math.atan2(end[1] - start[1], end[0] - start[0])))
    centre_x = (start[0] + end[0]) / 2
    centre_y = (start[1] + end[1]) / 2
    return table_object(
        object_id,
        "measure:measure",
        name,
        centre_x - length / 2,
        centre_y - LINE_HEIGHT / 2,
        length,
        LINE_HEIGHT,
        z,
        rotation=angle,
        data={"shape": "line", "color": color},
    )


def path(object_id, name, points, z, **data):
    """A path through world ``points``, smooth with the pen tool's automatic handles, nodes
    local to its box (Taflor ``objects/pathData.js``)."""
    pad = 8
    left = min(x for x, _y in points) - pad
    top = min(y for _x, y in points) - pad
    width = max(x for x, _y in points) + pad - left
    height = max(y for _x, y in points) + pad - top
    nodes = []
    for index, (x, y) in enumerate(points):
        handle_in = handle_out = None
        if 0 < index < len(points) - 1:
            before, after = points[index - 1], points[index + 1]
            dx = (after[0] - before[0]) / 6
            dy = (after[1] - before[1]) / 6
            handle_in = [rounded(-dx), rounded(-dy)]
            handle_out = [rounded(dx), rounded(dy)]
        nodes.append(
            {
                "x": rounded(x - left),
                "y": rounded(y - top),
                "in": handle_in,
                "out": handle_out,
                "type": "smooth",
            }
        )
    return table_object(
        object_id,
        "paths:path",
        name,
        left,
        top,
        width,
        height,
        z,
        data={"nodes": nodes, "closed": False, **data},
    )


def die(object_id, at, z, sides, skin, value):
    x, y = point(*at)
    return table_object(
        object_id,
        "dice:die",
        "",
        x - DIE_SIZE / 2,
        y - DIE_SIZE / 2,
        DIE_SIZE,
        DIE_SIZE,
        z,
        data={"sides": sides, "value": value, "skin": skin},
    )


def token(source, cell, z, hidden=False):
    """A token of ``source`` on ``cell``."""
    x, y = point(*cell)
    owned = source["owner_user_id"] is not None
    return table_object(
        f"sandbox-token-{source['kind']}-{source['id']}",
        "token",
        source["name"],
        x,
        y,
        CELL,
        CELL,
        z,
        layer="tokens",
        hidden=hidden,
        url=source["image_url"],
        controlled_by=[PLAYER_ID] if owned else [],
        source={"provider": PROVIDER, "kind": source["kind"], "id": str(source["id"])},
        owner={"user_ids": [PLAYER_ID], "frame_user_id": PLAYER_ID} if owned else None,
        data={
            "border": {"color": BORDERS[source["kind"]], "width": BORDER_WIDTH},
            "shape": "round",
            "health": dict(source["health"]),
        },
    )


# ---- Sources ----------------------------------------------------------------------------


def initiative(dice, tiebreak):
    """An ``InitiativeSpec``: the source's dice in D6, as on a real table."""
    return {"expression": f"{dice}d6", "tiebreak": list(tiebreak)}


def hero_sources():
    return [
        {
            "provider": PROVIDER,
            "kind": "character",
            "id": pk,
            "name": name,
            "image_url": asset(f"tokens/{image}"),
            "owner_user_id": PLAYER_ID,
            "health": {"value": health, "max": health},
            "initiative": initiative(dice, tiebreak),
        }
        for pk, name, image, health, dice, tiebreak in HEROES
    ]


def foe_sources():
    return [
        {
            "provider": PROVIDER,
            "kind": "foe",
            "group": "plot_foe",
            "id": pk,
            "name": name,
            "image_url": asset(f"tokens/{image}"),
            "owner_user_id": None,
            "health": {"value": health, "max": health},
            "initiative": initiative(dice, tiebreak),
        }
        for pk, name, image, health, dice, tiebreak in foes()
    ]


# ---- The scene --------------------------------------------------------------------------


def battlemap_objects():
    return [
        table_object(
            "sandbox-map",
            "map",
            _("The wreckers' cave"),
            MAP_LEFT,
            MAP_TOP,
            MAP_WIDTH,
            MAP_HEIGHT,
            0,
            layer="map",
            locked=True,
            url=asset("sea-cave.webp"),
            data={
                "grid": {
                    "enabled": True,
                    "size": CELL,
                    "offsetX": 0,
                    "offsetY": 0,
                    "color": "#000000",
                    "opacity": 0.3,
                    "unit": "m",
                    "amount": 1,
                    "snap": True,
                },
                "fog": {"enabled": True, "range": FOG_RANGE, "style": "fog-styles:fog"},
            },
        ),
        gm_info(
            "sandbox-gminfo-tunnel",
            _("Maud in the tunnel"),
            tunnel_text(),
            point(*TUNNEL_PIN),
            2,
            "danger",
        ),
        measure_line(
            "sandbox-measure-shot",
            _("Bow shot"),
            "#5fb3d9",
            4,
            point(*SHOT[0]),
            point(*SHOT[1]),
        ),
        die("sandbox-die", DIE_POINT, 8, 20, "dice-skins:bronze", 17),
        note(
            "sandbox-note-credit",
            _("Artwork"),
            credit_text(),
            (MAP_LEFT, MAP_BOTTOM + 6, MAP_WIDTH, CREDIT_HEIGHT),
            1,
            style="label",
            font="papers:default",
            size="s",
            align="left",
        ),
    ]


def way_objects():
    """The pictures right of the battlemap, their GM info and the path from the village to
    the cave."""
    objects = []
    boxes = [picture_box(index) for index in range(PICTURE_COUNT)]
    for (picture_id, name, image, pin), (left, top, width, height) in zip(
        pictures(), boxes, strict=True
    ):
        objects.append(
            table_object(
                f"sandbox-picture-{picture_id}",
                "image",
                name,
                left,
                top,
                width,
                height,
                1,
                locked=True,
                url=asset(image),
                data={"imageFrame": "image-frames:wood"},
            )
        )
        if pin is not None:
            pin_name, text, icon = pin
            objects.append(
                gm_info(
                    f"sandbox-gminfo-{picture_id}",
                    pin_name,
                    text,
                    (left + width - 28, top + 28),
                    3,
                    icon,
                )
            )
    # Down the lane beside the pictures, touching each, then straight left onto the jetty.
    beside = boxes[0][0] - 30
    bend = boxes[0][0] - 130
    points = []
    for index, (_left, top, _width, height) in enumerate(boxes):
        points.append((beside, top + height / 2))
        if index < len(boxes) - 1:
            points.append((bend, top + height + PICTURE_GAP / 2))
    points.append(point(*ROUTE_END))
    objects.append(
        path(
            "sandbox-path-way",
            _("The way down"),
            points,
            5,
            style="paths:boots",
            color="#d9b98c",
            width=9,
            motion="paths:march",
        )
    )
    return objects


def note_height(as_player):
    """The "Try this" note's height in the active language (English for one without its
    own)."""
    language = (get_language() or "en").split("-")[0]
    gm, player = NOTE_HEIGHTS.get(language, NOTE_HEIGHTS["en"])
    return player if as_player else gm


def views(note_size):
    """Where the camera starts: ``landscape``, ``portrait`` and ``small_landscape`` are the
    world boxes it fits first, ``*_objects`` move objects for that layout."""
    note_left = MAP_LEFT - GAP - note_size[0]
    top = MAP_TOP
    bottom = MAP_BOTTOM + CREDIT_HEIGHT
    corner_left, corner_top = point(*PORTRAIT_CORNER[0])
    corner_width = PORTRAIT_CORNER[1] * CELL
    portrait_note = {
        "x": corner_left + (corner_width - note_size[0]) / 2,
        "y": bottom + 16,
    }
    sideways_top = point(0, SIDEWAYS_ROWS[0])[1]
    sideways_height = SIDEWAYS_ROWS[1] * CELL
    sideways_right = point(SIDEWAYS_RIGHT, 0)[0]
    # Notes stay off the battlemap: one in unexplored fog would never reach the players.
    sideways_note = {"x": note_left, "y": sideways_top + 12}
    return {
        "landscape": {
            "x": (note_left + MAP_RIGHT) / 2,
            "y": (top + bottom) / 2,
            "width": MAP_RIGHT - note_left + 2 * VIEW_MARGIN,
            "height": bottom - top + 2 * VIEW_MARGIN,
        },
        "portrait": {
            "x": corner_left + corner_width / 2,
            "y": (corner_top + portrait_note["y"] + PORTRAIT_NOTE_SHOWN) / 2,
            "width": corner_width,
            "height": portrait_note["y"] + PORTRAIT_NOTE_SHOWN - corner_top,
        },
        "portrait_objects": {
            "sandbox-note-try": portrait_note,
            "sandbox-note-credit": {"x": corner_left + 12, "y": MAP_BOTTOM + 6},
        },
        "small_landscape": {
            "x": (sideways_note["x"] - VIEW_MARGIN + sideways_right) / 2,
            "y": sideways_top + sideways_height / 2,
            "width": sideways_right - sideways_note["x"] + VIEW_MARGIN,
            "height": sideways_height,
        },
        "small_landscape_objects": {"sandbox-note-try": sideways_note},
        "small_without": [],
    }


def saved_views():
    first = picture_box(0)
    last = picture_box(PICTURE_COUNT - 1)
    return [
        {
            "id": "sandbox-view-battlemap",
            "name": pgettext("table", "Battlemap"),
            "x": 0,
            "y": 0,
            "scale": 0.8,
        },
        {
            "id": "sandbox-view-way",
            "name": _("The way down"),
            "x": first[0] + first[2] / 2 - 120,
            "y": (first[1] + last[1] + last[3]) / 2,
            "scale": 0.8,
        },
    ]


def scene(as_player):
    """The sandbox's part of the page config for the GM or, with ``as_player``, a player:
    ``table``, ``me``, ``objects``, ``views``, ``saved_views``, ``sources``, ``players``,
    ``looks`` and ``roll``."""
    heroes = hero_sources()
    foe_list = foe_sources()
    note_size = (NOTE_WIDTH, note_height(as_player))
    note_left = MAP_LEFT - GAP - note_size[0]
    objects = battlemap_objects()
    objects.insert(
        1,
        note(
            "sandbox-note-try",
            _("Try this"),
            player_text() if as_player else try_text(),
            (note_left, MAP_TOP, *note_size),
            1,
        ),
    )
    objects.extend(way_objects())
    z = 10
    for hero, cell in zip(heroes, HERO_CELLS, strict=True):
        objects.append(token(hero, cell, z))
        z += 1
    visible = len(foe_list) - HIDDEN_FOES
    for index, (foe, cell) in enumerate(zip(foe_list, FOE_CELLS, strict=True)):
        objects.append(token(foe, cell, z, hidden=index >= visible))
        z += 1
    # Like the server: players never receive hidden objects nor GM info. What lies in
    # unexplored fog stays: the page is the server here and hands it out when a hero
    # explores it.
    if as_player:
        objects = [
            item
            for item in objects
            if not item["hidden"] and item["kind"] != "gminfo:gminfo"
        ]
    names = ", ".join(hero["name"] for hero in heroes)
    player_name = pgettext("table", "Player")
    return {
        "table": {
            "id": "sandbox",
            "name": pgettext("table", "Sandbox"),
            "settings": {
                "background_color": "",
                "start_view": None,
                "pattern": {
                    "enabled": True,
                    "key": "cloth-patterns:linen",
                    "opacity": 0.25,
                },
            },
            "ext": {},
        },
        "me": (
            {"user_id": PLAYER_ID, "is_gm": False, "role": "player"}
            if as_player
            else {"user_id": GM_ID, "is_gm": True, "role": "gm"}
        ),
        "objects": objects,
        "views": views(note_size),
        "saved_views": saved_views(),
        "sources": heroes + foe_list,
        "players": [{"user_id": PLAYER_ID, "name": f"{player_name} ({names})"}],
        "looks": {
            "gm": "classic",
            "gm_id": GM_ID,
            "frames": {str(PLAYER_ID): "token-frames:crystal"},
        },
        "roll": {"header": _("Test roll"), "expression": ROLL_EXPRESSION},
    }
