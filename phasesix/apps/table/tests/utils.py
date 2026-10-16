import functools
import inspect
import io
import os

from django.conf import settings
from django.contrib.auth.models import User
from PIL import Image

from apps.campaigns.models import Campaign
from apps.table.models import Table

IN_MEMORY_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


def create_table_world(test):
    """A campaign with a GM, a player (one PC), a stranger and one table."""
    from apps.armory.models import CurrencyMap
    from apps.characters.models import Character, Pronoun
    from apps.rules.models import Extension, Lineage

    test.gm = User.objects.create_user("table-gm")
    test.player = User.objects.create_user("table-player")
    test.other_player = User.objects.create_user("table-other-player")
    test.stranger = User.objects.create_user("table-stranger")
    currency = CurrencyMap.objects.create(name="Coins")
    test.campaign = Campaign.objects.create(
        name="Table campaign",
        created_by=test.gm,
        world_extension=Extension.objects.create(
            name_de="World", identifier="world", type="w"
        ),
        epoch_extension=Extension.objects.create(
            name_de="Epoch", identifier="epoch", type="e"
        ),
        currency_map=currency,
    )
    pronoun = Pronoun.objects.create(
        nominative_de="they",
        dative_de="them",
        possessive_de="their",
        copula_verb_de="are",
    )
    lineage = Lineage.objects.create(name_de="Human")
    test.character = Character.objects.create(
        name="Player character",
        created_by=test.player,
        campaign=test.campaign,
        lineage=lineage,
        pronoun=pronoun,
        currency_map=currency,
    )
    Character.objects.create(
        name="Other character",
        created_by=test.other_player,
        campaign=test.campaign,
        lineage=lineage,
        pronoun=pronoun,
        currency_map=currency,
    )
    test.table = Table.objects.create(campaign=test.campaign, name="Ruins")


def plot_element(campaign, *foes):
    """A plot of ``campaign`` with one element holding ``foes``."""
    from apps.plots.models import Plot, PlotElement

    plot = Plot.objects.create(
        name="Plot",
        player_abstract="",
        gm_description="",
        epoch_extension=campaign.epoch_extension,
        world_extension=campaign.world_extension,
        created_by=campaign.created_by,
        campaign=campaign,
    )
    element = PlotElement.objects.create(plot=plot, name="Scene")
    element.foes.set(foes)
    return element


def image_bytes(size=(10, 10), image_format="PNG", mode="RGB", **options):
    buffer = io.BytesIO()
    Image.new(mode, size, "red").save(buffer, format=image_format, **options)
    return buffer.getvalue()


def stored_table_files():
    """Every file below MEDIA_ROOT/table, as relative paths."""
    root = os.path.join(settings.MEDIA_ROOT, "table")
    return {
        os.path.relpath(os.path.join(folder, name), root)
        for folder, _dirs, names in os.walk(root)
        for name in names
    }


# The first bytes of a real file of each media type.
MEDIA_HEADS = {
    "video/mp4": b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00",
    "audio/mp4": b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00",
    "video/webm": b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01",
    "audio/webm": b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01",
    "video/ogg": b"OggS\x00\x02\x00\x00",
    "audio/ogg": b"OggS\x00\x02\x00\x00",
    "audio/mpeg": b"ID3\x04\x00\x00\x00\x00",
    "audio/mp3": b"\xff\xfb\x90\x64\x00",
    "audio/wav": b"RIFF\x24\x08\x00\x00WAVEfmt ",
    "audio/x-wav": b"RIFF\x24\x08\x00\x00WAVEfmt ",
    "audio/flac": b"fLaC\x00\x00\x00\x22",
    "audio/aac": b"\xff\xf1\x50\x80\x02\x1f\xfc",
}


def media_bytes(content_type):
    return MEDIA_HEADS[content_type] + b"\x00" * 64


def disconnect_sockets(cls):
    """Close every socket a test opened, even when the test fails.

    Django runs async test methods through async_to_sync and never calls
    ``asyncTearDown``, so the cleanup has to run inside the test's own loop.
    """

    def wrap(method):
        @functools.wraps(method)
        async def test(self):
            try:
                await method(self)
            finally:
                for socket in self.sockets:
                    await socket.disconnect()

        return test

    for name, method in list(vars(cls).items()):
        if name.startswith("test_") and inspect.iscoroutinefunction(method):
            setattr(cls, name, wrap(method))
    return cls
