"""The public "Try the table" sandbox (``table:sandbox``).

The table client runs on ``SandboxSync`` (``static/table/js/sandbox/``), an in-memory
stand-in for the server: the demo scene comes with the page and every change stays in the
browser. The view only reads: a few showcase characters and foes of the brand become the
demo tokens, with fallbacks when the brand has none. The config has no endpoint URLs, no
socket and no CSRF token, so nothing a visitor does can reach the server.

The visitor plays the GM; ``?as=player`` shows the same scene as a player sees it.
"""

from django.conf import settings
from django.db.models import Case, Q, When
from django.templatetags.static import static
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from django.views.generic import TemplateView

from apps.characters.models import Character
from apps.rules.models import Extension, Foe
from apps.table import dice, preferences
from apps.table.brand import table_brand
from apps.table.labels import table_labels
from apps.table.note_markup import note_html
from apps.table.sources import (
    DEFAULT_BORDER_COLORS,
    KIND_CHARACTER,
    KIND_PLOT_FOE,
    token_image_url,
)

# The battlemap (static/table/sandbox/battlemap.jpg): 20 × 14 cells of 64 px, centred.
# It is a 2× raster of battlemap.svg (`rsvg-convert -z 2`, JPG q88). The SVG's noise
# filters were re-rasterised on every zoom step and made zooming stutter.
CELL = 64
MAP_COLUMNS = 20
MAP_ROWS = 14
MAP_LEFT = -MAP_COLUMNS * CELL // 2
MAP_TOP = -MAP_ROWS * CELL // 2
GAP = 40
# World px around the scene in the portrait start view.
PORTRAIT_MARGIN = 24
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
FALLBACK_HERO_HEALTH = 8
TRY_NOTE = (360, 490)
# GM info: a square around its anchor (protocol.GMINFO_SIZE). The section heads the map; the
# entry sits beside the hidden foe, in cells.
GM_INFO_SIZE = 32
GM_INFO_CELL = (12.6, 1.5)
# A PhaseSix roll: every die of at least 5 is a success, a 6 explodes.
ROLL_DICE = 4
ROLL_MINIMUM = 5
PROP_SIZE = 24
# The heroes explore this many cells around them, from the doorway most of the hall; the
# side room and its foe stay to be discovered. Players see only what was explored.
FOG_RANGE = 6
# Where the tokens stand, in cells: the heroes in the doorway, one foe at the hall's door to
# the side room (explored from the start), one in the side room, the hidden one in the hall's
# far corner.
HERO_CELLS = ((5, 11), (6, 11), (7, 11))
FOE_CELLS = ((10, 6), (15, 6), (11, 2))
# Two candles on the side room's altar, one on the hall's long table.
CANDLE_POINTS = ((15.3, 4.5), (16.7, 4.5), (7, 8.6))


def cell(column, row):
    """The world position of a cell's top left corner."""
    return MAP_LEFT + column * CELL, MAP_TOP + row * CELL


def centred(column, row, size):
    """The top left corner of a ``size`` box centred on a point given in cells."""
    return MAP_LEFT + column * CELL - size / 2, MAP_TOP + row * CELL - size / 2


def table_object(object_id, kind, name, x, y, width, height, z, **fields):
    """A complete object as ``TableObject.as_dict`` shapes it."""
    return {
        "id": object_id,
        "kind": kind,
        "name": name,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "rotation": fields.pop("rotation", 0),
        "z": z,
        "layer": fields.pop("layer", "objects"),
        "hidden": fields.pop("hidden", False),
        "locked": fields.pop("locked", False),
        "url": fields.pop("url", None),
        "controlled_by": fields.pop("controlled_by", []),
        "character_id": fields.pop("character_id", None),
        "foe_id": fields.pop("foe_id", None),
        "character_foe_id": None,
        "owner_character_id": None,
        "data": fields.pop("data", {}),
        **fields,
    }


def note(object_id, name, text, box, z, hidden=False):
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
        hidden=hidden,
        data={"text": text},
        html=note_html(text),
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
    """Random foes of the brand's rules, those with an image first.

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
    return list(foes.order_by("no_image", "?")[:FOE_COUNT])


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


def foe_sources(world):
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
        for index, foe in enumerate(brand_foes(world), start=1)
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


def token(source, column, row, z, hidden=False):
    x, y = cell(column, row)
    is_hero = source["kind"] == KIND_CHARACTER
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
        controlled_by=[PLAYER_ID] if is_hero else [],
        character_id=source["id"] if is_hero else None,
        foe_id=None if is_hero else source["id"],
        data={
            "border": {"color": DEFAULT_BORDER_COLORS[source["kind"]], "width": 3},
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


def try_note_text():
    return _(
        "**Try this**\n\n"
        "- Drag a hero: tokens snap to the grid.\n"
        "- Measure: press **M** or the ruler button, then drag.\n"
        "- Right-click a token (on a phone: hold it) and choose **Add to combat**, "
        "then **Roll initiative**.\n"
        "- **Roll dice** in the bar above. Pick a dice skin under **Settings → Dice**.\n"
        "- Drop an image from your computer onto the table.\n"
        "- Walk a hero into the hall: the fog of war clears where they go.\n"
        "- Switch to the **Player** view to see what your players see.\n\n"
        "Everything stays in your browser."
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


def gm_info_text():
    return _(
        "**Only you see this.** GM info holds what your players must not know: "
        "secrets, background, what happens next. Click a pin to read it, double-click "
        "it to edit it.\n\n"
        "The foe in this corner is hidden too: right-click it and choose "
        "**Show to players** when it appears."
    )


def section_text():
    return _(
        "The heroes reach the outpost at dusk. Sections head a part of the table and "
        "stay readable when you zoom out."
    )


def scene(heroes, foes):
    """The demo scene: the battlemap, the heroes at its entrance, foes inside, candles,
    a measured area, a note and GM info; and where the note goes on a portrait screen."""
    map_width, map_height = MAP_COLUMNS * CELL, MAP_ROWS * CELL
    objects = [
        table_object(
            "sandbox-map",
            "map",
            _("Abandoned outpost"),
            MAP_LEFT,
            MAP_TOP,
            map_width,
            map_height,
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
        )
    ]
    notes_left = MAP_LEFT - GAP - TRY_NOTE[0]
    objects.append(
        note(
            "sandbox-note-try",
            _("Try this"),
            try_note_text(),
            (notes_left, MAP_TOP, *TRY_NOTE),
            1,
        )
    )
    objects.append(
        gm_info(
            "sandbox-gminfo-section",
            _("Abandoned outpost"),
            section_text(),
            (MAP_LEFT + GM_INFO_SIZE / 2, MAP_TOP - GAP),
            2,
            section=True,
        )
    )
    objects.append(
        gm_info(
            "sandbox-gminfo-secret",
            _("What waits in the corner"),
            gm_info_text(),
            (MAP_LEFT + GM_INFO_CELL[0] * CELL, MAP_TOP + GM_INFO_CELL[1] * CELL),
            2,
            icon="secret",
        )
    )
    area = 4 * CELL
    objects.append(
        table_object(
            "sandbox-measure",
            "measure",
            _("Area of effect"),
            *centred(15.5, 6, area),
            area,
            area,
            3,
            data={"shape": "circle", "color": "#e8b04a"},
        )
    )
    for index, (column, row) in enumerate(CANDLE_POINTS, start=1):
        objects.append(
            table_object(
                f"sandbox-candle-{index}",
                "prop",
                _("Candle"),
                *centred(column, row, PROP_SIZE),
                PROP_SIZE,
                PROP_SIZE,
                3 + index,
                data={"prop": "candle"},
            )
        )
    z = 10
    for source, (column, row) in zip(heroes, HERO_CELLS, strict=False):
        objects.append(token(source, column, row, z))
        z += 1
    visible = len(foes) - HIDDEN_FOES
    for index, (source, (column, row)) in enumerate(zip(foes, FOE_CELLS, strict=False)):
        objects.append(token(source, column, row, z, hidden=index >= visible))
        z += 1
    # Portrait screens: the note above the map (above the section), and a start view that fits
    # note and map to the screen's width (showing everything keeps wide margins).
    notes_top = MAP_TOP - 2 * GAP - TRY_NOTE[1]
    map_bottom = MAP_TOP + map_height
    portrait = {
        "objects": {
            "sandbox-note-try": {"x": MAP_LEFT, "y": notes_top},
        },
        "view": {
            "x": 0,
            "y": (notes_top + map_bottom) / 2,
            "width": map_width + 2 * PORTRAIT_MARGIN,
            "height": map_bottom - notes_top + 2 * PORTRAIT_MARGIN,
        },
    }
    return objects, portrait


def sandbox_config(request, as_player):
    """Everything the sandbox client needs; nothing that reaches the server."""
    world = request.world
    heroes = hero_sources(world)
    foes = foe_sources(world)
    objects, portrait = scene(heroes, foes)
    if as_player:
        # Like the server: players never receive hidden objects, nor GM info whatever its
        # hidden flag says (``TableObject.visible_to_players``).
        objects = [
            obj for obj in objects if not obj["hidden"] and obj["kind"] != "gminfo"
        ]
    looks = preferences.preferences(request.user)
    hero_names = ", ".join(hero["name"] for hero in heroes)
    return {
        "table": {
            "id": "sandbox",
            "name": _("Sandbox"),
            "background_color": "",
            "start_view": None,
        },
        "me": (
            {"user_id": PLAYER_ID, "is_gm": False, "role": "player"}
            if as_player
            else {"user_id": GM_ID, "is_gm": True, "role": "gm"}
        ),
        "objects": objects,
        "portrait": portrait,
        "sources": heroes + foes,
        "props": prop_library(),
        "players": [
            {"user_id": PLAYER_ID, "name": f"{_('Player')} ({hero_names})"},
        ],
        "looks": {
            "gm": looks["token_frame"],
            "characters": {str(hero["id"]): looks["token_frame"] for hero in heroes},
        },
        "roll": {
            "header": _("Test roll"),
            "dice": ROLL_DICE,
            "minimum": ROLL_MINIMUM,
        },
        "labels": {**table_labels(), "status.offline": pgettext("table", "Sandbox")},
        "dice_prefs": dice.dice_preferences(request.user),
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
