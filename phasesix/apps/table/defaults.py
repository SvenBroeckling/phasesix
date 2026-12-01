"""Default content of a newly created table.

``seed_default_table`` lays out the starting layout once, right after a table
was created: the campaign backdrop as a locked battlemap, the player
characters as tokens, a welcome note and a hidden GM area with the
campaign's NPCs and plot foes, ready to reveal.
"""

import logging
import uuid

from django.utils.translation import gettext as _

from apps.characters.models import Character
from apps.table import sources
from apps.table.models import TableObject
from apps.table.table_settings import grid_defaults
from apps.table.uploads import UploadError, prepare_image, save_file

logger = logging.getLogger(__name__)

MAP_SIDE = 2048
# Layout without a map: the area a 16:9 map would cover.
EMPTY_AREA = (-1024.0, -576.0, 2048.0, 1152.0)
TOKEN_GAP = 20
# Larger than the client's 240×180 note default, so the texts fit unscrolled.
WELCOME_NOTE_SIZE = (320, 300)
GM_NOTE_SIZE = (280, 220)
MARGIN = 40
GM_AREA_GAP = 120
GM_TOKEN_COLUMNS = 4
# Same defaults as the client's grid.js, but switched off until the GM fits it.
DEFAULT_GRID = {
    "enabled": False,
    "size": 64,
    "offsetX": 0,
    "offsetY": 0,
    "color": "#000000",
    "opacity": 0.4,
    "unit": "m",
    "amount": 1,
}


def default_grid(table):
    """``DEFAULT_GRID`` with the table's defaults for new battlemaps."""
    return {**DEFAULT_GRID, **grid_defaults(table)}


def _campaign_image(campaign):
    if campaign.backdrop_image:
        return campaign.backdrop_image
    if campaign.image:
        return campaign.image
    return None


def _map_object(table, user):
    """A locked map with a copy of the campaign backdrop, or None.

    The file goes through the upload pipeline (EXIF, downscale) and is saved
    under a new name, so deleting the map never touches the campaign image.
    """
    image_field = _campaign_image(table.campaign)
    if image_field is None:
        return None
    try:
        with image_field.open("rb") as source:
            extension, width, height, content = prepare_image(source)
            scale = MAP_SIDE / max(width, height, 1)
            width, height = width * scale, height * scale
            obj = TableObject(
                table=table,
                kind=TableObject.KIND_MAP,
                name=table.campaign.name[:120],
                x=-width / 2,
                y=-height / 2,
                width=width,
                height=height,
                z=0,
                layer=TableObject.LAYER_MAP,
                locked=True,
                data={"grid": default_grid(table)},
                created_by=user,
            )
            save_file(obj.file, f"{uuid.uuid4().hex}.{extension}", content, save=False)
    except (OSError, UploadError):
        # A missing or unreadable campaign image must not stop the table.
        logger.warning("Table %s: campaign image not usable as map", table.pk)
        return None
    return obj


def token_object(table, user, kind, source, x, y, hidden=False):
    """An unsaved token for a campaign source, and its controller ids."""
    defaults = sources.token_defaults(kind, source, table)
    defaults.pop("kind")
    defaults.pop("url")
    controlled_by = defaults.pop("controlled_by")
    obj = TableObject(
        table=table,
        kind=TableObject.KIND_TOKEN,
        x=x,
        y=y,
        hidden=hidden,
        created_by=user,
        **defaults,
    )
    return obj, controlled_by


def seed_default_table(table, user):
    """Fill a new table with its starting layout. Call it once, on creation."""
    campaign = table.campaign
    size = sources.TOKEN_SIZE
    step = size + TOKEN_GAP
    objects = []
    controllers = []

    map_object = _map_object(table, user)
    if map_object is not None:
        objects.append(map_object)
        left, top = map_object.x, map_object.y
        width, height = map_object.width, map_object.height
    else:
        left, top, width, height = EMPTY_AREA
    right = left + width

    characters = list(
        campaign.character_set.select_related("lineage").prefetch_related(
            *sources.STATUS_EFFECT_PREFETCH
        )
    )
    row_width = len(characters) * step - TOKEN_GAP
    for index, character in enumerate(characters):
        token, controlled_by = token_object(
            table,
            user,
            sources.KIND_CHARACTER,
            character,
            x=left + width / 2 - row_width / 2 + index * step,
            y=top + height / 2 - size / 2,
        )
        objects.append(token)
        controllers.append((token, controlled_by))

    objects.append(
        TableObject(
            table=table,
            kind=TableObject.KIND_NOTE,
            name=_("Welcome"),
            x=left + MARGIN,
            y=top + MARGIN,
            width=WELCOME_NOTE_SIZE[0],
            height=WELCOME_NOTE_SIZE[1],
            data={
                "text": _(
                    "Welcome to %(campaign)s!\n\n"
                    "Paste or drop images, maps, music and videos onto the table. "
                    "Right-click an object for more options. The Tokens button "
                    "places characters and foes."
                )
                % {"campaign": campaign.name}
            },
            created_by=user,
        )
    )

    gm_left = right + GM_AREA_GAP
    objects.append(
        TableObject(
            table=table,
            kind=TableObject.KIND_NOTE,
            name=_("Game master"),
            x=gm_left,
            y=top,
            width=GM_NOTE_SIZE[0],
            height=GM_NOTE_SIZE[1],
            hidden=True,
            data={
                "text": _(
                    "Game master – only visible to you\n\n"
                    "NPCs and foes wait here hidden. Show them via the "
                    "right-click menu when they enter the scene."
                )
            },
            created_by=user,
        )
    )

    hidden_sources = [
        (sources.KIND_NPC, npc)
        for npc in Character.objects.npcs_of(campaign)
        .select_related("lineage")
        .prefetch_related(*sources.STATUS_EFFECT_PREFETCH)
    ] + [(sources.KIND_PLOT_FOE, foe) for foe in sources.plot_foes(campaign)]
    for index, (kind, source) in enumerate(hidden_sources):
        row, column = divmod(index, GM_TOKEN_COLUMNS)
        token, controlled_by = token_object(
            table,
            user,
            kind,
            source,
            x=gm_left + column * step,
            y=top + GM_NOTE_SIZE[1] + MARGIN + row * step,
            hidden=True,
        )
        objects.append(token)
        controllers.append((token, controlled_by))

    for z, obj in enumerate(objects):
        obj.z = z
    TableObject.objects.bulk_create(objects)
    Through = TableObject.controlled_by.through
    Through.objects.bulk_create(
        Through(tableobject_id=token.pk, user_id=user_id)
        for token, user_ids in controllers
        for user_id in user_ids
    )
    return objects
