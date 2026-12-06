"""The starting layout of a new campaign table (``PhaseSixHost.table_created``).

A table a game master creates for a campaign starts with:

- the campaign backdrop (else its picture) as a locked battlemap, a copy of the file;
- the player characters as tokens in a row across its middle;
- a welcome note in its top-left corner;
- right of it a hidden GM note with the campaign's NPCs and plot foes below it as hidden
  tokens, ready to reveal.

Everything goes through Taflor's operations (``api.create_file_object``,
``api.create_object``) inside the transaction of ``api.create_table``, so a seed that fails
leaves neither the table nor a file. A master plot's table starts empty, and so does a table
the code creates without a user (copies, tests). The tokens come from the ``phasesix`` token
provider; a table without it (before SW4) gets no tokens.
"""

import logging

from django.core.files.base import ContentFile
from django.utils.translation import gettext as _
from taflor_server import api
from taflor_server.host import get_host

from apps.table_phasesix import bridge

logger = logging.getLogger(__name__)

#: The longest side of the backdrop map, in px.
MAP_SIDE = 2048
#: Without a map: the area a 16:9 map would cover, ``(left, top, width, height)``.
EMPTY_AREA = (-1024.0, -576.0, 2048.0, 1152.0)
#: A token's side off a gridded map (Taflor's ``TOKEN_SIZE``), and the gap between tokens.
TOKEN_SIZE = 100
TOKEN_GAP = 20
#: Larger than the client's 240×180 note default, so the texts fit unscrolled.
WELCOME_NOTE_SIZE = (320, 300)
GM_NOTE_SIZE = (280, 220)
MARGIN = 40
GM_AREA_GAP = 120
GM_TOKEN_COLUMNS = 4


def campaign_image(campaign):
    """The campaign's backdrop, else its picture, else None."""
    if campaign.backdrop_image:
        return campaign.backdrop_image
    if campaign.image:
        return campaign.image
    return None


def create_map(table, user, campaign):
    """A locked battlemap with a copy of the campaign image, ``MAP_SIDE`` px on its
    longest side and centred on 0, 0; None without a usable image.

    The copy goes through the upload checks (EXIF, downscale) and gets a name of its own,
    so deleting the map never touches the campaign's file.
    """
    image = campaign_image(campaign)
    if image is None:
        return None
    try:
        with image.open("rb") as source:
            content = source.read()
        # The size the upload checks give it; create_file_object checks it again.
        _prepared, content_type, width, height = api.docs.ImageCreator().prepare(
            ContentFile(content)
        )
        scale = MAP_SIDE / max(width, height, 1)
        return api.create_file_object(
            table,
            user,
            content,
            content_type,
            0,
            0,
            name=campaign.name[: api.docs.MAX_NAME],
            kind=api.KIND_MAP,
            fields={"width": width * scale, "height": height * scale, "locked": True},
        )
    except (OSError, api.UploadError):
        # A missing or unreadable campaign image must not stop the table.
        logger.warning("Table %s: campaign image not usable as map", table.pk)
        return None


def has_tokens(table):
    """Whether the table's host lists PhaseSix's token sources (SW4)."""
    return any(
        provider.id == bridge.PROVIDER_ID
        for provider in get_host().token_providers(table)
    )


def plot_foes(campaign):
    """The foes of the campaign's plot, each once: its pool, whether a scene links them
    or not."""
    from apps.rules.models import Foe

    return Foe.objects.filter(plots__campaign=campaign).distinct().order_by("pk")


def create_token(table, user, kind, pk, x, y, hidden=False):
    """A token of the PhaseSix source ``kind`` ``pk`` centred on x/y; the provider gives
    it its name, picture, size and owners.

    TODO(SW-host): one api.create_object per token, about 12 queries each; seed them in
    one call once Taflor offers a bulk create.
    """
    return api.create_object(
        table,
        user,
        api.KIND_TOKEN,
        {
            "source": bridge.source_ref(kind, pk).as_dict(),
            "x": x,
            "y": y,
            "hidden": hidden,
        },
    )


def create_note(table, user, name, text, box, hidden=False):
    left, top, width, height = box
    return api.create_object(
        table,
        user,
        api.KIND_NOTE,
        {
            "name": name,
            "x": left,
            "y": top,
            "width": width,
            "height": height,
            "hidden": hidden,
            "data": {"text": text},
        },
    )


def seed_default_table(table, user):
    """Lay out the starting content of the new ``table``; the objects made, bottom to top.

    Call it once, inside the transaction that created the table.
    """
    from apps.characters.models import Character

    campaign = bridge.scope_of(table).campaign
    if campaign is None or user is None:
        return []
    objects = []
    battlemap = create_map(table, user, campaign)
    if battlemap is not None:
        objects.append(battlemap)
        left, top = battlemap.x, battlemap.y
        width, height = battlemap.width, battlemap.height
    else:
        left, top, width, height = EMPTY_AREA
    tokens = has_tokens(table)
    step = TOKEN_SIZE + TOKEN_GAP

    if tokens:
        # TODO(SW-tokens): the tokens' size and owners come from SW4's provider.
        characters = list(campaign.character_set.values_list("pk", flat=True))
        row_width = len(characters) * step - TOKEN_GAP
        for index, pk in enumerate(characters):
            objects.append(
                create_token(
                    table,
                    user,
                    "character",
                    pk,
                    left + width / 2 - row_width / 2 + index * step + TOKEN_SIZE / 2,
                    top + height / 2,
                )
            )

    objects.append(
        create_note(
            table,
            user,
            _("Welcome"),
            _(
                "Welcome to %(campaign)s!\n\n"
                "Paste or drop images, maps, music and videos onto the table. "
                "Right-click an object for more options. The Tokens button "
                "places characters and foes."
            )
            % {"campaign": campaign.name},
            (left + MARGIN, top + MARGIN, *WELCOME_NOTE_SIZE),
        )
    )

    gm_left = left + width + GM_AREA_GAP
    objects.append(
        create_note(
            table,
            user,
            _("Game master"),
            _(
                "Game master – only visible to you\n\n"
                "NPCs and foes wait here hidden. Show them via the "
                "right-click menu when they enter the scene."
            ),
            (gm_left, top, *GM_NOTE_SIZE),
            hidden=True,
        )
    )

    if tokens:
        hidden_sources = [
            ("character", pk)
            for pk in Character.objects.npcs_of(campaign).values_list("pk", flat=True)
        ] + [("foe", pk) for pk in plot_foes(campaign).values_list("pk", flat=True)]
        for index, (kind, pk) in enumerate(hidden_sources):
            row, column = divmod(index, GM_TOKEN_COLUMNS)
            objects.append(
                create_token(
                    table,
                    user,
                    kind,
                    pk,
                    gm_left + column * step + TOKEN_SIZE / 2,
                    top + GM_NOTE_SIZE[1] + MARGIN + row * step + TOKEN_SIZE / 2,
                    hidden=True,
                )
            )
    return objects
