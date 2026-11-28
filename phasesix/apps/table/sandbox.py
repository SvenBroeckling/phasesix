"""The public "Try the table" sandbox (``table:sandbox``).

The table client runs on ``SandboxSync`` (``static/table/js/sandbox/``), an in-memory
stand-in for the server: the demo scene comes with the page and every change stays in the
browser. The view only reads: a few showcase characters and foes of the brand become the
demo tokens, with fallbacks when the brand has none. The config has no endpoint URLs, no
socket and no CSRF token, so nothing a visitor does can reach the server.

The visitor plays the GM; ``?as=player`` shows the same scene as a player sees it.

The scene (``scene``) is one game master's desk with three areas, left to right: a note that
says what to try, the battlemap of an abandoned outpost where the encounter waits, and the
travel map that led there, with a letter, a wanted poster and the music below it. It uses
every kind of object the client has without a server, see the README's "Sandbox".
"""

import math

from django.conf import settings
from django.db.models import Case, Q, When
from django.templatetags.static import static
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from django.views.generic import TemplateView

from apps.characters.models import Character
from apps.rules.models import Extension, Foe
from apps.table import dice, preferences, protocol
from apps.table.brand import table_brand
from apps.table.labels import table_labels
from apps.table.note_markup import note_html
from apps.table.sources import (
    DEFAULT_BORDER_COLORS,
    KIND_CHARACTER,
    KIND_PET,
    KIND_PLOT_FOE,
    token_image_url,
)

# The battlemap (static/table/sandbox/battlemap.jpg): 20 × 14 cells of 64 px, centred.
# It is a 2× raster of battlemap.svg (`rsvg-convert -z 2`, JPG q88). The SVG's noise
# filters were re-rasterised on every zoom step and made zooming stutter.
CELL = 64
MAP_COLUMNS = 20
MAP_ROWS = 14
MAP_WIDTH = MAP_COLUMNS * CELL
MAP_HEIGHT = MAP_ROWS * CELL
MAP_LEFT = -MAP_WIDTH // 2
MAP_TOP = -MAP_HEIGHT // 2
GAP = 40
# World px around the scene in the start views.
VIEW_MARGIN = 24
# How much of the travel map the first view shows beside the battlemap.
PEEK = 170
# A portrait phone's first view: the hall's corner with the heroes (top left in cells, width
# in cells) and this much of the note below the map.
PORTRAIT_CORNER = ((2.2, 7.6), 7.8)
PORTRAIT_NOTE_SHOWN = 430
# A phone held sideways: the rows with the heroes (first row and number of rows, in cells), from
# the note's column to this column of the map.
SIDEWAYS_ROWS = (8.6, 5.6)
SIDEWAYS_RIGHT = 9.4
# Ids of the two users of the sandbox; the visitor is one of them.
GM_ID = 1
PLAYER_ID = 2
# A hero's full health costs four queries (``Character.max_health`` sums its aspect
# modifiers); with more heroes, ``lineage.base_max_health`` alone would keep the page flat.
HERO_COUNT = 3
FOE_COUNT = 3
# The last foe lurks hidden: the GM sees it, players don't.
HIDDEN_FOES = 1
# Synthetic source ids: the tokens link no real character or foe.
FOE_ID_OFFSET = 100
PET_ID = 50
FALLBACK_HERO_HEALTH = 8
FALLBACK_PET_HEALTH = 5
# GM info: a square around its anchor (protocol.GMINFO_SIZE).
GM_INFO_SIZE = 32
# A position marker's box (protocol.MARKER_SIZE) and the height of a measured line's box
# (measure.js LINE_HEIGHT).
MARKER_SIZE = 64
LINE_HEIGHT = 8
# A PhaseSix roll: every die of at least 5 is a success, a 6 explodes.
ROLL_DICE = 4
ROLL_MINIMUM = 5
PROP_SIZE = 24
# The heroes explore this many cells around them, from the doorway most of the hall; the
# side room and its foe stay to be discovered. Players see only what was explored.
FOG_RANGE = 6

# ---- Where things are -------------------------------------------------------------------
# On the battlemap, in cells. The heroes stand in the doorway with their companion behind
# them; one foe at the hall's door to the side room (explored from the start), one in the
# side room, the hidden one in the hall's far corner.
HERO_CELLS = ((5, 11), (6, 11), (7, 11))
PET_CELL = (8, 11)
FOE_CELLS = ((10, 6), (15, 6), (11, 2))
# Two candles on the side room's altar, a light on the hall's long table.
CANDLE_POINTS = ((15.3, 4.5), (16.7, 4.5))
TABLE_LIGHT_POINT = (7, 8.6)
# The fire beside the crates (an effect marker: centre, size).
CAMPFIRE = ((2.6, 11.4), (1.5, 1.5))
# Measures, kept apart so their labels and badges don't meet (a circle's label stands at
# its centre, so no token does): an area in the hall's west half, a shot from the middle
# hero to the foe at the door, the hidden foe's reach (a cone along the north wall) and the
# loose stones in the hall's corner (a rect).
BLAST = ((5.2, 6.4), 1.5)
SHOT = ((6.5, 11.5), (10.5, 6.5))
REACH = ((11.5, 2.5), 3.5, 50, 168)
RUBBLE = ((3.1, 9.7), (1.6, 1.3))
# Tracks from the breach to the hidden foe's corner, and the round a foe walks in the hall's
# east half.
TRACKS = ((9.6, 0.5), (10.1, 1.5), (11.2, 2.3))
PATROL = ((12.2, 8.2), (13.3, 9.5), (12.0, 10.3), (10.5, 9.6), (10.7, 8.3))
# GM info on the battlemap: beside the hidden foe and on the altar.
SECRET_CELL = (12.6, 1.5)
ALTAR_CELL = (17.4, 3.6)
# Two dice (one cell each) below the heroes, clear of their tokens and frames: the
# player's d6 and the game master's d20.
PLAYER_DIE_POINT = (5.5, 13.2)
GM_DIE_POINT = (7.5, 13.2)
GM_DIE_SKIN = "bronze"

# The travel map (static/table/sandbox/region.jpg, 1800 × 1208) right of the battlemap. What
# lies on it is placed in fractions of its width and height, so another picture needs only
# these values: the road from the village to the outpost, the two places and the lake's name.
REGION_SIZE = (720, 483)
REGION_ROUTE = (
    (0.19, 0.74),
    (0.27, 0.70),
    (0.34, 0.61),
    (0.41, 0.54),
    (0.53, 0.485),
    (0.61, 0.44),
    (0.665, 0.33),
    (0.73, 0.245),
    (0.80, 0.205),
)
REGION_VILLAGE = (0.13, 0.76)
REGION_OUTPOST = (0.83, 0.13)
REGION_LAKE = (0.81, 0.77)

# What differs by brand: the cloth, the heroes' token frames and the light on the hall's
# table (``brand.table_brand``). The table has no animated effect: the note invites to pick one.
BRAND_LOOKS = {
    "phasesix": {
        "pattern": "linen",
        "frames": ("classic", "crystal", "celestial"),
        "light": "candle",
    },
    "tirakan": {
        "pattern": "planks",
        "frames": ("filigree", "runestone", "vine"),
        "light": "candle",
    },
    "nexus": {
        "pattern": "circuit",
        "frames": ("circuit", "neon", "gears"),
        "light": "electric-lamp",
    },
    "sternlos": {
        "pattern": "cobbles",
        "frames": ("neon", "rivets", "stainedglass"),
        "light": "electric-lamp",
    },
}
# The music beside the travel map (static/table/sandbox/yavonian-folk-music.mp3).
MUSIC_TITLE = "Yavonian Folk Music"
MUSIC_BY = "efka"
MUSIC_ALBUM = "Music inspired by Tirakan"
# A stopped track, as the GM leaves it: the visitor starts it.
STOPPED = {
    "playing": False,
    "loop": True,
    "volume": 0.6,
    "position": 0,
    "updated_at": 0,
}


def cell(column, row):
    """The world position of a cell's top left corner."""
    return MAP_LEFT + column * CELL, MAP_TOP + row * CELL


def point(column, row):
    """The world position of a point given in cells of the battlemap."""
    return MAP_LEFT + column * CELL, MAP_TOP + row * CELL


def centred(column, row, size):
    """The top left corner of a ``size`` box centred on a point given in cells."""
    return MAP_LEFT + column * CELL - size / 2, MAP_TOP + row * CELL - size / 2


def region_box():
    """The travel map's box: right of the battlemap, level with its top."""
    return (MAP_LEFT + MAP_WIDTH + 60, MAP_TOP, *REGION_SIZE)


def region_point(fraction):
    """The world position of a point on the travel map, given in fractions of it."""
    left, top, width, height = region_box()
    return left + fraction[0] * width, top + fraction[1] * height


def table_object(object_id, kind, name, x, y, width, height, z, **fields):
    """A complete object as ``TableObject.as_dict`` shapes it."""
    return {
        "id": object_id,
        "kind": kind,
        "name": name,
        "x": round(x, 2),
        "y": round(y, 2),
        "width": round(width, 2),
        "height": round(height, 2),
        "rotation": fields.pop("rotation", 0),
        "z": z,
        "layer": fields.pop("layer", "objects"),
        "hidden": fields.pop("hidden", False),
        "locked": fields.pop("locked", False),
        "url": fields.pop("url", None),
        "controlled_by": fields.pop("controlled_by", []),
        "character_id": fields.pop("character_id", None),
        "foe_id": fields.pop("foe_id", None),
        "character_foe_id": fields.pop("character_foe_id", None),
        "owner_character_id": fields.pop("owner_character_id", None),
        "data": fields.pop("data", {}),
        **fields,
    }


def note(object_id, name, text, box, z, rotation=0, **look):
    """A note with its text rendered like the server's; ``look`` is its paper, font, size
    and alignment (``protocol.NOTE_STYLES`` ...)."""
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
        rotation=rotation,
        data={"text": text, **look},
        html=note_html(text),
    )


def label(object_id, text, at, z, **look):
    """A text label (``protocol.NOTE_LABEL``) centred on the world point ``at``, its box
    around its text (``protocol.label_size``); ``look`` is its size, ink, ..."""
    width, height = protocol.label_size(text, look.get("size"))
    return note(
        object_id,
        text,
        text,
        (at[0] - width / 2, at[1] - height / 2, width, height),
        z,
        style=protocol.NOTE_LABEL,
        align="center",
        **look,
    )


def gm_info(object_id, name, text, at, z, icon="info", section=False):
    """GM info anchored at the world point ``at``: always hidden, players never get it."""
    x, y = at
    return table_object(
        object_id,
        "gminfo",
        name,
        x - GM_INFO_SIZE / 2,
        y - GM_INFO_SIZE / 2,
        GM_INFO_SIZE,
        GM_INFO_SIZE,
        z,
        hidden=True,
        data={"text": text, "icon": icon, "section": section},
        html=note_html(text),
    )


def measure(object_id, name, shape, color, z, *, at, extent, angle=0, hidden=False):
    """A measure (``objects/measure.js``): ``at`` is its origin in world px.

    - ``circle``: ``at`` is the centre, ``extent`` the radius;
    - ``rect``: ``at`` is the top left corner, ``extent`` ``(width, height)``;
    - ``line``: from ``at`` for ``extent`` px in the direction ``angle`` (degrees);
    - ``cone``: ``extent`` is ``(length, opening)``, from ``at`` in the direction ``angle``.

    Lines and cones start at the left centre of their box, which turns around its centre, so
    the box is laid out around the point half its length along the direction.
    """
    x, y = at
    data = {"shape": shape, "color": color}
    rotation = 0
    if shape == "circle":
        x, y, width, height = x - extent, y - extent, 2 * extent, 2 * extent
    elif shape == "rect":
        width, height = extent
    else:
        length = extent
        height = LINE_HEIGHT
        if shape == "cone":
            length, opening = extent
            data["angle"] = opening
            height = 2 * length * math.sin(math.radians(opening) / 2)
        centre_x = x + math.cos(math.radians(angle)) * length / 2
        centre_y = y + math.sin(math.radians(angle)) * length / 2
        x, y, width = centre_x - length / 2, centre_y - height / 2, length
        rotation = angle
    return table_object(
        object_id,
        "measure",
        name,
        x,
        y,
        width,
        height,
        z,
        rotation=rotation,
        hidden=hidden,
        data=data,
    )


def path(object_id, name, points, z, *, hidden=False, **data):
    """A path through the world ``points``: smooth nodes with the pen tool's automatic
    handles (a sixth of the way between a node's neighbours, ``PathTool.autoHandles``), in a
    box around them (nodes are box-local, ``objects/pathData.js``)."""
    pad = 8
    left = min(x for x, _y in points) - pad
    top = min(y for _x, y in points) - pad
    width = max(x for x, _y in points) + pad - left
    height = max(y for _x, y in points) + pad - top
    nodes = []
    for index, (x, y) in enumerate(points):
        before = points[index - 1] if index else None
        after = points[index + 1] if index + 1 < len(points) else None
        handle_in = handle_out = None
        if before and after:
            dx, dy = (after[0] - before[0]) / 6, (after[1] - before[1]) / 6
            handle_in, handle_out = (
                [round(-dx, 2), round(-dy, 2)],
                [
                    round(dx, 2),
                    round(dy, 2),
                ],
            )
        nodes.append(
            {
                "x": round(x - left, 2),
                "y": round(y - top, 2),
                "in": handle_in,
                "out": handle_out,
                "type": "smooth",
            }
        )
    return table_object(
        object_id,
        "path",
        name,
        left,
        top,
        width,
        height,
        z,
        hidden=hidden,
        data={"nodes": nodes, "closed": False, **data},
    )


def marker(object_id, name, at, z, group, style, size=None, navigation=False):
    """A marker of the game master centred on ``at``: a position marker (a symbol of fixed
    size; with ``navigation`` the saved views list it) or an effect covering ``size``."""
    width, height = size or (MARKER_SIZE, MARKER_SIZE)
    data = {"group": group, "style": style}
    if navigation:
        data["navigation"] = True
    return table_object(
        object_id,
        "marker",
        name,
        at[0] - width / 2,
        at[1] - height / 2,
        width,
        height,
        z,
        data=data,
        created_by_id=GM_ID,
    )


def die(object_id, at, z, sides, skin, value=None, owner=None):
    """A die centred on ``at`` (a point in cells), as ``protocol.die_data`` completes one:
    showing ``value``, else its highest. ``owner`` controls it."""
    return table_object(
        object_id,
        "die",
        "",
        *centred(*at, protocol.DIE_SIZE),
        protocol.DIE_SIZE,
        protocol.DIE_SIZE,
        z,
        controlled_by=[owner] if owner else [],
        data={"sides": sides, "value": value or sides, "skin": skin},
    )


def prop(object_id, name, identifier, column, row, z):
    return table_object(
        object_id,
        "prop",
        name,
        *centred(column, row, PROP_SIZE),
        PROP_SIZE,
        PROP_SIZE,
        z,
        data={"prop": identifier},
    )


def showcase_characters(world):
    """Random characters of the brand that may appear on the start page, with an image.

    Like the index page: a world brand shows its own characters, PhaseSix all of them.
    """
    characters = (
        Character.objects.without_plot_npcs()
        .filter(may_appear_on_start_page=True, image__isnull=False)
        .exclude(image="")
        .select_related("lineage")
    )
    if world is not None:
        characters = characters.filter(extensions=world.extension)
    return list(characters.order_by("?")[:HERO_COUNT])


def brand_foes(world):
    """Random foes of the brand's rules, those with an image first: the scene's foes and,
    if there is one more, the heroes' companion.

    A world brand has its world's foes; PhaseSix, which has no world, the core's.
    """
    if world is None:
        scoped = Foe.objects.for_extensions(Extension.objects.filter(is_mandatory=True))
    else:
        scoped = Foe.objects.for_world(world)
    foes = Foe.objects.filter(pk__in=scoped.without_homebrew().values("pk")).annotate(
        no_image=Case(
            When(Q(image="") | Q(image__isnull=True), then=True), default=False
        )
    )
    return list(foes.order_by("no_image", "?")[: FOE_COUNT + 1])


def fallback_heroes():
    return [_("Arin Vale"), _("Mara Quill"), _("Tobin Ash")]


def fallback_foes():
    return [(_("Ghoul"), 9), (_("Bandit"), 6), (_("Giant rat"), 4)]


def hero_sources(world):
    """The player characters' token sources: showcase characters, then fallback heroes."""
    sources = [
        {
            "kind": KIND_CHARACTER,
            "id": index,
            "name": character.name,
            "image_url": token_image_url(character),
            "owner_user_id": PLAYER_ID,
            # Fresh heroes, at full health.
            "health": {"value": character.max_health, "max": character.max_health},
        }
        for index, character in enumerate(showcase_characters(world), start=1)
    ]
    for name in fallback_heroes()[len(sources) :]:
        health = {"value": FALLBACK_HERO_HEALTH, "max": FALLBACK_HERO_HEALTH}
        sources.append(
            {
                "kind": KIND_CHARACTER,
                "id": len(sources) + 1,
                "name": name,
                "image_url": None,
                "owner_user_id": PLAYER_ID,
                "health": health,
            }
        )
    return sources


def foe_sources(foes):
    """The foes' token sources: foes of the brand, then fallback foes."""
    sources = [
        {
            "kind": KIND_PLOT_FOE,
            "id": FOE_ID_OFFSET + index,
            "name": foe.name,
            "image_url": token_image_url(foe),
            "owner_user_id": None,
            "health": {"value": foe.health, "max": foe.health},
        }
        for index, foe in enumerate(foes[:FOE_COUNT], start=1)
    ]
    for name, health in fallback_foes()[len(sources) :]:
        sources.append(
            {
                "kind": KIND_PLOT_FOE,
                "id": FOE_ID_OFFSET + len(sources) + 1,
                "name": name,
                "image_url": None,
                "owner_user_id": None,
                "health": {"value": health, "max": health},
            }
        )
    return sources


def pet_source(foes):
    """The heroes' companion, a pet of the player: one more foe of the brand tamed (a pet
    wears its foe's picture), else a hound without one."""
    tamed = foes[FOE_COUNT] if len(foes) > FOE_COUNT else None
    health = tamed.health if tamed else FALLBACK_PET_HEALTH
    return {
        "kind": KIND_PET,
        "id": PET_ID,
        "name": tamed.name if tamed else _("Hound"),
        "image_url": token_image_url(tamed) if tamed else None,
        "owner_user_id": PLAYER_ID,
        "health": {"value": health, "max": health},
    }


def token(source, column, row, z, hidden=False, owner=None):
    x, y = cell(column, row)
    kind = source["kind"]
    return table_object(
        f"sandbox-token-{kind}-{source['id']}",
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
        controlled_by=[PLAYER_ID] if source["owner_user_id"] else [],
        character_id=source["id"] if kind == KIND_CHARACTER else None,
        foe_id=source["id"] if kind == KIND_PLOT_FOE else None,
        character_foe_id=source["id"] if kind == KIND_PET else None,
        owner_character_id=owner,
        data={
            "border": {"color": DEFAULT_BORDER_COLORS[kind], "width": 3},
            "shape": "round",
            "health": dict(source["health"]),
        },
    )


def prop_library():
    """The two procedural props, as ``TableProp.as_dict`` shapes them."""
    return [
        {
            "identifier": "candle",
            "name": _("Candle"),
            "model_url": None,
            "procedural": "candle",
            "preview_url": None,
            "size": 0.12,
            "light": {"color": "#ffb35c", "radius": 3, "intensity": 1, "flicker": True},
            "credit": None,
        },
        {
            "identifier": "electric-lamp",
            "name": _("Electric lamp"),
            "model_url": None,
            "procedural": "lamp",
            "preview_url": None,
            "size": 0.35,
            "light": {
                "color": "#e9f1ff",
                "radius": 6,
                "intensity": 1.2,
                "flicker": False,
            },
            "credit": None,
        },
    ]


def music_credit():
    """Who made the scene's music, for the settings' Credits tab (``props/credits.js``)."""
    return {
        "name": MUSIC_TITLE,
        "credit": {"author": MUSIC_BY, "source": MUSIC_ALBUM},
    }


# ---- The scene's texts --------------------------------------------------------------------


def try_note_text():
    return _(
        "**Try this**\n\n"
        "- Drag a hero: tokens snap to the grid, and the fog of war clears where they go.\n"
        "- Measure: press **M** or the ruler button, then drag. The coloured shapes on "
        "the map are measures that stay.\n"
        "- Right-click a token (on a phone: hold it) and choose **Add to combat**, "
        "then **Roll initiative**.\n"
        "- **Roll dice** in the bar above. Pick a dice skin under **Settings → Dice**.\n"
        "- Start the music below the travel map, right of the battlemap.\n"
        "- **Saved views** in the bar below jumps to the travel map and back, and to "
        "the markers.\n"
        "- Dimmed things with a closed eye are hidden from your players, and the small "
        "round pins are GM info: click one.\n"
        "- Give the table an animated effect and another cloth under "
        "**Settings → Table**.\n"
        "- Drop an image from your computer onto the table.\n"
        "- Switch to the **Player** view to see what your players see.\n\n"
        "Everything stays in your browser."
    )


def player_note_text():
    return _(
        "**You are a player now**\n\n"
        "- Drag a hero or their companion: they are yours, and the fog of war clears "
        "where the heroes go.\n"
        "- What the game master hid is gone: a foe, the notes behind the pins, whatever "
        "lies in the fog.\n"
        "- Measure: press **M** or the ruler button, then drag.\n"
        "- **Roll dice** in the bar above.\n"
        "- Hold the mouse button or your finger on a spot: everyone at the table sees "
        "the ping.\n"
        "- **Saved views** in the bar below jumps to the travel map and back.\n"
        "- Switch back to **Game master** to see everything again.\n\n"
        "Everything stays in your browser."
    )


def letter_text():
    return _(
        "To whoever takes the job,\n\n"
        "follow the old road through the forest and over the stone bridge. The outpost "
        "stands on the hill beyond. We lost three men there, and none of them to "
        "the cold.\n\n"
        "Do not go in after dusk.\n\n"
        "*Halric, warden*"
    )


def wanted_text(name):
    return _(
        "**Wanted**\n\n%(name)s\n\nLast seen at the old outpost. Fifty silver."
    ) % {"name": name}


def music_caption_text():
    """The caption under the music's card. The piece's title stays as it is in every
    language."""
    return _("Yavonian folk music by Frank Kröner")


def secret_text():
    return _(
        "**Only you see this.** GM info holds what your players must not know: "
        "secrets, background, what happens next. Click a pin to read it, double-click "
        "it to edit it.\n\n"
        "The foe in this corner is hidden too, like its reach (the red cone) and the "
        "round the other foe walks: right-click it and choose **Show to players** when "
        "it appears."
    )


def altar_text():
    return _(
        "The warden's seal lies under the red cloth. Whoever lifts it wakes what sleeps "
        "in the hall."
    )


def outpost_section_text():
    return _(
        "The heroes reach the outpost at dusk. Sections head a part of the table and "
        "stay readable when you zoom out."
    )


def road_section_text():
    return _(
        "A handout for your players: the map is an image in a frame, the route a path "
        "that draws itself, the two places are markers. Saved views list them."
    )


# ---- The scene ----------------------------------------------------------------------------


def battlemap_objects(brand):
    """The outpost: the map with grid and fog, lights, measures, tracks and markers."""
    look = BRAND_LOOKS[brand]
    objects = [
        table_object(
            "sandbox-map",
            "map",
            _("Abandoned outpost"),
            MAP_LEFT,
            MAP_TOP,
            MAP_WIDTH,
            MAP_HEIGHT,
            0,
            layer="map",
            locked=True,
            url=static("table/sandbox/battlemap.jpg"),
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
                "fog": {"enabled": True, "range": FOG_RANGE, "style": "fog"},
            },
        ),
        gm_info(
            "sandbox-gminfo-section",
            _("Abandoned outpost"),
            outpost_section_text(),
            (MAP_LEFT + GM_INFO_SIZE / 2, MAP_TOP - GAP),
            2,
            section=True,
        ),
        gm_info(
            "sandbox-gminfo-secret",
            _("What waits in the corner"),
            secret_text(),
            point(*SECRET_CELL),
            2,
            icon="secret",
        ),
        gm_info(
            "sandbox-gminfo-altar",
            _("The altar"),
            altar_text(),
            point(*ALTAR_CELL),
            2,
            icon="clue",
        ),
        # The one effect marker lies under the measures and paths, like scenery. (Every
        # animated thing costs frames on a phone: the scene has this fire, the fog and the
        # patrol's marching dashes, and leaves the rest to the visitor.)
        marker(
            "sandbox-marker-fire",
            _("Campfire"),
            point(*CAMPFIRE[0]),
            3,
            "effect",
            "fire",
            size=(CAMPFIRE[1][0] * CELL, CAMPFIRE[1][1] * CELL),
        ),
        measure(
            "sandbox-measure",
            _("Area of effect"),
            "circle",
            "#e8b04a",
            4,
            at=point(*BLAST[0]),
            extent=BLAST[1] * CELL,
        ),
        measure(
            "sandbox-measure-shot",
            _("Bow shot"),
            "line",
            "#5fb3d9",
            4,
            at=point(*SHOT[0]),
            extent=math.dist(point(*SHOT[0]), point(*SHOT[1])),
            angle=round(
                math.degrees(
                    math.atan2(SHOT[1][1] - SHOT[0][1], SHOT[1][0] - SHOT[0][0])
                ),
                2,
            ),
        ),
        measure(
            "sandbox-measure-reach",
            _("The lurker's reach"),
            "cone",
            "#e0675a",
            4,
            at=point(*REACH[0]),
            extent=(REACH[1] * CELL, REACH[2]),
            angle=REACH[3],
            hidden=True,
        ),
        measure(
            "sandbox-measure-rubble",
            _("Loose rubble"),
            "rect",
            "#e6e1d6",
            4,
            at=point(*RUBBLE[0]),
            extent=(RUBBLE[1][0] * CELL, RUBBLE[1][1] * CELL),
        ),
        path(
            "sandbox-path-tracks",
            _("Tracks"),
            [point(*cell_point) for cell_point in TRACKS],
            5,
            style="claws",
        ),
        path(
            "sandbox-path-patrol",
            _("Patrol"),
            [point(*cell_point) for cell_point in PATROL],
            5,
            hidden=True,
            style="dashed",
            color="#e0675a",
            end="arrow",
            motion="march",
        ),
    ]
    for index, (column, row) in enumerate(CANDLE_POINTS, start=1):
        objects.append(
            prop(f"sandbox-candle-{index}", _("Candle"), "candle", column, row, 6)
        )
    light = next(
        definition
        for definition in prop_library()
        if definition["identifier"] == look["light"]
    )
    objects.append(
        prop(
            "sandbox-table-light",
            light["name"],
            light["identifier"],
            *TABLE_LIGHT_POINT,
            6,
        )
    )
    return objects


def road_objects(wanted):
    """Right of the battlemap: the travel map in its frame with the route and its two
    places, and below it a letter, the wanted poster of ``wanted`` (a foe's token source)
    and the music."""
    left, top, width, height = region_box()
    below = top + height + GAP + 8
    side = left + 340
    objects = [
        table_object(
            "sandbox-region",
            "image",
            _("The road to the outpost"),
            left,
            top,
            width,
            height,
            1,
            locked=True,
            url=static("table/sandbox/region.jpg"),
            data={"imageFrame": "wood"},
        ),
        gm_info(
            "sandbox-gminfo-road",
            _("The road"),
            road_section_text(),
            (left + GM_INFO_SIZE / 2, top - GAP),
            2,
            section=True,
        ),
        path(
            "sandbox-path-route",
            _("Route"),
            [region_point(fraction) for fraction in REGION_ROUTE],
            5,
            style="route",
            start="dot",
            end="arrow",
            label=_("Two days on foot"),
            label_side="above",
        ),
        marker(
            "sandbox-marker-village",
            _("The village"),
            region_point(REGION_VILLAGE),
            7,
            "position",
            "waypoint",
            navigation=True,
        ),
        # A text label names the lake, written on the map itself.
        label(
            "sandbox-label-lake",
            _("Mirror Lake"),
            region_point(REGION_LAKE),
            6,
            size="xl",
        ),
        marker(
            "sandbox-marker-outpost",
            _("The outpost"),
            region_point(REGION_OUTPOST),
            7,
            "position",
            "banner",
            navigation=True,
        ),
        note(
            "sandbox-note-letter",
            _("The warden's letter"),
            letter_text(),
            (left + 4, below - 4, 320, 366),
            2,
            rotation=-2,
            style="letter",
        ),
        table_object(
            "sandbox-music",
            "audio",
            # The card carries the credit as the Credits tab words it.
            f"{MUSIC_TITLE} ({MUSIC_BY})",
            side,
            below - 6,
            380,
            112,
            3,
            url=static("table/sandbox/yavonian-folk-music.mp3"),
            data={"playback": dict(STOPPED)},
        ),
        # The card's caption: a text label, one line right under it.
        note(
            "sandbox-note-music",
            _("Music"),
            music_caption_text(),
            (side, below + 112 + 6, 380, 24),
            3,
            style="label",
            size="m",
            align="center",
        ),
        note(
            "sandbox-note-wanted",
            _("Wanted"),
            wanted_text(wanted["name"]),
            (side + 185, below + 164, 195, 200),
            3,
            rotation=2,
            style="wanted",
            # Small, so a long name and the longer German still fit.
            size="s",
            align="center",
        ),
    ]
    if wanted["image_url"]:
        objects.append(
            table_object(
                "sandbox-portrait",
                "image",
                wanted["name"],
                side + 6,
                below + 178,
                165,
                165,
                4,
                rotation=-3,
                url=wanted["image_url"],
                data={"imageFrame": "polaroid"},
            )
        )
    return objects


def scene(heroes, foes, pet, brand, as_player=False, die_skin=dice.DEFAULT_SKIN):
    """The demo scene and the views it opens with.

    Left to right: the note that says what to try (its text depends on the view), the
    battlemap with the encounter, and the travel map with letter, wanted poster and music.
    The second value holds the start views: ``landscape`` and ``portrait`` are the world
    boxes the camera fits (the note and the battlemap; on a portrait screen the heroes'
    corner), ``portrait_objects`` puts the note below the map on a portrait screen,
    ``small_landscape`` and ``small_landscape_objects`` are the same for a phone held
    sideways, and ``small_without`` names what a phone leaves out. The player's die is in
    the visitor's ``die_skin``.
    """
    # The player's list is shorter than the game master's.
    note_size = (380, 600) if as_player else (380, 855)
    note_left = MAP_LEFT - GAP - note_size[0]
    objects = battlemap_objects(brand)
    objects.insert(
        1,
        note(
            "sandbox-note-try",
            _("Try this"),
            player_note_text() if as_player else try_note_text(),
            (note_left, MAP_TOP, *note_size),
            1,
        ),
    )
    objects.extend(road_objects(foes[0]))
    # A marker of the game master at the gate: where the saved views lead back to.
    objects.append(
        marker(
            "sandbox-marker-gate",
            _("The gate"),
            point(9.7, 12.6),
            7,
            "position",
            "pin",
            navigation=True,
        )
    )
    objects.append(
        die("sandbox-die-player", PLAYER_DIE_POINT, 8, 6, die_skin, 4, owner=PLAYER_ID)
    )
    objects.append(die("sandbox-die-gm", GM_DIE_POINT, 9, 20, GM_DIE_SKIN, 17))
    z = 10
    for source, (column, row) in zip(heroes, HERO_CELLS, strict=False):
        objects.append(token(source, column, row, z))
        z += 1
    objects.append(token(pet, *PET_CELL, z, owner=heroes[0]["id"]))
    z += 1
    visible = len(foes) - HIDDEN_FOES
    for index, (source, (column, row)) in enumerate(zip(foes, FOE_CELLS, strict=False)):
        objects.append(token(source, column, row, z, hidden=index >= visible))
        z += 1
    # The section's heading above the map belongs into the first view.
    top = MAP_TOP - GAP - GM_INFO_SIZE
    bottom = MAP_TOP + MAP_HEIGHT
    # A portrait phone starts on the heroes in the doorway, large enough to drag, with the
    # note right below the map: fitting the whole map would make everything a quarter its
    # size and the note unreadable.
    corner_left, corner_top = point(*PORTRAIT_CORNER[0])
    corner_width = PORTRAIT_CORNER[1] * CELL
    portrait_note = (corner_left + (corner_width - note_size[0]) / 2, bottom + 16)
    sideways_top = point(0, SIDEWAYS_ROWS[0])[1]
    sideways_height = SIDEWAYS_ROWS[1] * CELL
    sideways_right = point(SIDEWAYS_RIGHT, 0)[0]
    views = {
        # With a strip of the travel map at the right edge: there is more that way.
        "landscape": {
            "x": (note_left + MAP_LEFT + MAP_WIDTH + PEEK) / 2,
            "y": (top + bottom) / 2,
            "width": MAP_LEFT + MAP_WIDTH + PEEK - note_left + 2 * VIEW_MARGIN,
            "height": bottom - top + 2 * VIEW_MARGIN,
        },
        "portrait": {
            "x": corner_left + corner_width / 2,
            "y": (corner_top + portrait_note[1] + PORTRAIT_NOTE_SHOWN) / 2,
            "width": corner_width,
            "height": portrait_note[1] + PORTRAIT_NOTE_SHOWN - corner_top,
        },
        "portrait_objects": {
            "sandbox-note-try": {"x": portrait_note[0], "y": portrait_note[1]},
        },
        # A small screen in landscape (a phone held sideways) is too low for the whole map:
        # it starts on the heroes' rows with the top of the note beside them, the note moved
        # down to that height.
        "small_landscape": {
            "x": (note_left - VIEW_MARGIN + sideways_right) / 2,
            "y": sideways_top + sideways_height / 2,
            "width": sideways_right - note_left + VIEW_MARGIN,
            "height": sideways_height,
        },
        "small_landscape_objects": {
            "sandbox-note-try": {"x": note_left, "y": sideways_top + 12},
        },
        # What a small screen leaves out: the things beside the heroes that move all the
        # time. Each costs a phone frames, also when nobody looks at it (``main.js`` gives
        # the heroes the plain token frame there, for the same reason).
        "small_without": ["sandbox-marker-fire", "sandbox-marker-gate"],
    }
    return objects, views


def saved_views():
    """The visitor's saved views (``OfflineSync.savedViews``): the two halves of the desk."""
    left, top, width, height = region_box()
    return [
        {
            "id": "sandbox-view-battlemap",
            "name": _("Battlemap"),
            "x": 0,
            "y": 0,
            "scale": 0.8,
        },
        {
            "id": "sandbox-view-road",
            "name": _("Travel map"),
            "x": left + width / 2,
            # The whole right half, from the section's heading down to the wanted poster,
            # which stays above the HUD bar on a 900 px high screen.
            "y": top + height / 2 + 228,
            "scale": 0.8,
        },
    ]


def sandbox_config(request, as_player):
    """Everything the sandbox client needs; nothing that reaches the server."""
    world = request.world
    brand = table_brand(request)
    look = BRAND_LOOKS[brand]
    heroes = hero_sources(world)
    brand_foe_list = brand_foes(world)
    foes = foe_sources(brand_foe_list)
    pet = pet_source(brand_foe_list)
    dice_prefs = dice.dice_preferences(request.user)
    objects, views = scene(heroes, foes, pet, brand, as_player, dice_prefs["skin"])
    if as_player:
        # Like the server: players never receive hidden objects, nor GM info whatever its
        # hidden flag says (``TableObject.visible_to_players``). What lies in unexplored
        # fog stays in the config, unlike on a real table: here the page is the server
        # (``OfflineSync``), and it has to hold those objects to hand them out when a
        # hero explores them. It keeps them from the table until then.
        objects = [
            obj for obj in objects if not obj["hidden"] and obj["kind"] != "gminfo"
        ]
    looks = preferences.preferences(request.user)
    me_id = PLAYER_ID if as_player else GM_ID
    hero_names = ", ".join(hero["name"] for hero in heroes)
    return {
        "table": {
            "id": "sandbox",
            "name": _("Sandbox"),
            "background_color": "",
            "start_view": None,
            # The brand's cloth. No animated effect: the game master picks one.
            "pattern": {"enabled": True, "key": look["pattern"], "opacity": 0.25},
        },
        "me": (
            {"user_id": PLAYER_ID, "is_gm": False, "role": "player"}
            if as_player
            else {"user_id": GM_ID, "is_gm": True, "role": "gm"}
        ),
        "objects": objects,
        "views": views,
        "saved_views": saved_views(),
        "sources": [*heroes, pet, *foes],
        "props": prop_library(),
        "credits": [music_credit()],
        "players": [
            {"user_id": PLAYER_ID, "name": f"{_('Player')} ({hero_names})"},
        ],
        "looks": {
            # The game master's frame is the visitor's own; each hero wears one of the
            # brand's, to show a few.
            "gm": looks["token_frame"],
            "characters": {
                str(hero["id"]): frame
                for hero, frame in zip(heroes, look["frames"], strict=False)
            },
            # The visitor's own trail, as on a table (``preferences.table_looks``).
            "trails": (
                {str(me_id): looks["trail_style"]}
                if looks["trail_style"] != preferences.DEFAULT_TRAIL_STYLE
                else {}
            ),
        },
        "roll": {
            "header": _("Test roll"),
            "dice": ROLL_DICE,
            "minimum": ROLL_MINIMUM,
        },
        "labels": {**table_labels(), "status.offline": pgettext("table", "Sandbox")},
        "dice_prefs": dice_prefs,
        "prefs": looks,
        "max_upload_mb": settings.TABLE_MAX_UPLOAD_MB,
        "debug": settings.DEBUG,
    }


class TableSandboxView(TemplateView):
    """Try the virtual table without an account: a demo scene that lives in the browser."""

    template_name = "table/sandbox.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        as_player = self.request.GET.get("as") == "player"
        context["as_player"] = as_player
        context["table_brand"] = table_brand(self.request)
        context["config"] = sandbox_config(self.request, as_player)
        if self.request.user.is_authenticated:
            context["cta_url"] = reverse("campaigns:create")
            context["cta_label"] = _("Start a campaign")
            context["cta_short"] = _("New campaign")
        else:
            context["cta_url"] = reverse("django_registration_register")
            context["cta_label"] = _("Sign up to play for real")
            context["cta_short"] = _("Sign up")
        return context
