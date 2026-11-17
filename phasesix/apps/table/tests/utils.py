import asyncio
import functools
import inspect
import io
import os
import re

from channels.testing import WebsocketCommunicator as BaseCommunicator
from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.utils import translation
from django.utils.translation import gettext
from PIL import Image

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterFoe
from apps.plots.models import Plot, PlotElement
from apps.rules.models import Foe, FoeType
from apps.table.models import Combat, Combatant, Table, TableObject

IN_MEMORY_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

# How long a test socket waits for what it expects. Channels' default of 1 s
# is too short when a parallel test run keeps the database and CPUs busy;
# waits that expect nothing (``receive_nothing``) keep their short window.
RECEIVE_TIMEOUT = 10


class WebsocketCommunicator(BaseCommunicator):
    """Channels' test communicator with timeouts that hold under load.

    It skips ``presence`` messages (someone joined or left), which arrive
    whenever another test socket connects, unless ``keep_presence`` is set,
    and the ``protocol`` message that opens every connection, unless
    ``keep_protocol`` is set.
    """

    keep_presence = False
    keep_protocol = False

    async def connect(self, timeout=RECEIVE_TIMEOUT):
        return await super().connect(timeout)

    async def receive_output(self, timeout=RECEIVE_TIMEOUT):
        return await super().receive_output(timeout)

    def _skipped(self, output):
        if output.get("type") != "websocket.send":
            return False
        text = output.get("text", "")
        if not self.keep_protocol and text.startswith('{"type": "protocol"'):
            return True
        return not self.keep_presence and text.startswith('{"type": "presence"')

    async def receive_from(self, timeout=RECEIVE_TIMEOUT):
        while True:
            text = await super().receive_from(timeout)
            if not self._skipped({"type": "websocket.send", "text": text}):
                return text

    async def receive_nothing(self, timeout=0.1, interval=0.01):
        while not await super().receive_nothing(timeout, interval):
            # Drop what arrived when it is a skipped presence message.
            if not self._skipped(self.output_queue._queue[0]):
                return False
            await super().receive_output(timeout)
        return True

    async def receive_json_from(self, timeout=RECEIVE_TIMEOUT):
        return await super().receive_json_from(timeout)

    async def handled(self):
        """Wait until the consumer has handled everything sent so far, and
        check that it answered none of it.

        The consumer handles a socket's messages in order, so the error for an
        unknown message type comes once the ones before are done. Tests that
        mock the consumer's clock wait for it before they move the clock on;
        a short pause instead was too short under a parallel test run.
        """
        await self.send_json_to({"type": "test.handled"})
        reply = await self.receive_json_from()
        # Exactly that error, in whichever language the socket speaks: any other error (a
        # refused cursor or ruler) means something before it was answered.
        assert reply in unknown_type_errors(), reply

    async def disconnect(self, code=1000, timeout=RECEIVE_TIMEOUT):
        return await super().disconnect(code, timeout)


@functools.cache
def unknown_type_errors():
    """The consumer's reply to an unknown message type, in every language of the site."""
    errors = []
    for code, _name in settings.LANGUAGES:
        with translation.override(code):
            errors.append({"type": "error", "message": gettext("unknown message type")})
    return errors


# A statement that locks rows or writes the table's objects (or the table).
ROW_LOCK_OR_WRITE = re.compile(
    r'FOR (NO KEY )?UPDATE|^(INSERT INTO|UPDATE|DELETE FROM) "table_', re.MULTILINE
)


def assert_fog_lock_first(test, queries):
    """``queries`` (a ``CaptureQueriesContext``) take the table's fog lock
    (``fog.lock``) before they lock a row or write the table's objects."""
    statements = [query["sql"] for query in queries]
    locks = [i for i, sql in enumerate(statements) if "pg_advisory_xact_lock" in sql]
    test.assertTrue(locks, "the fog lock was not taken")
    first = next(
        (i for i, sql in enumerate(statements) if ROW_LOCK_OR_WRITE.search(sql)), None
    )
    test.assertIsNotNone(first, "nothing was locked or written")
    test.assertLess(locks[0], first, statements[first])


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
    """An element of ``campaign``'s plot (created if missing) holding ``foes``."""
    from apps.plots.models import PlotElement

    element = PlotElement.objects.create(
        plot=campaign.get_or_create_plot(), name="Scene"
    )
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


async def receive_until(socket, until, timeout=10):
    """The messages ``socket`` gets until ``until(messages)`` holds, then any
    that follow within 0.2 s.

    Waiting for a pause alone is flaky: under a parallel test run the server
    can pause longer than that between the messages of one action.
    """
    messages = []
    async with asyncio.timeout(timeout):
        while not until(messages):
            messages.append(await socket.receive_json_from(timeout=timeout))
    while not await socket.receive_nothing(timeout=0.2):
        messages.append(await socket.receive_json_from())
    return messages


def has_message(message_type, number=1, **fields):
    """``until`` for ``receive_until``: ``number`` messages of the type whose
    fields equal ``fields``."""

    def until(messages):
        found = [
            message
            for message in messages
            if message.get("type") == message_type
            and all(message.get(key) == value for key, value in fields.items())
        ]
        return len(found) >= number

    return until


def build_plot_table_world(test):
    """A campaign whose table holds a map, a note, an NPC, foe, PC and pet token."""
    create_table_world(test)
    test.gm.is_staff = True
    test.gm.save()
    test.plot = test.campaign.get_or_create_plot()
    test.element = PlotElement.objects.create(plot=test.plot, name="Inn")
    test.npc = Character.objects.create(
        name="Innkeeper",
        created_by=test.gm,
        plot=test.plot,
        lineage=test.character.lineage,
        pronoun=test.character.pronoun,
        currency_map=test.character.currency_map,
    )
    test.element.npc.add(test.npc)
    test.foe = Foe.objects.create(
        name_en="Wolf", name_de="Wolf", type=FoeType.objects.create(name_en="Beasts")
    )
    test.pet = CharacterFoe.objects.create(character=test.character, foe=test.foe)
    test.table.background_color = "#123456"
    test.table.settings = {
        "grid_defaults": {"size": 70},
        "pattern": {"enabled": True, "key": "damask", "opacity": 0.4},
    }
    test.table.start_view = {"x": 10, "y": 20, "scale": 1.5}
    test.table.cloth_image.save("cloth.png", ContentFile(image_bytes()), save=False)
    test.table.save()

    def obj(**fields):
        content = fields.pop("content", None)
        instance = TableObject(table=test.table, created_by=test.gm, **fields)
        if content is not None:
            instance.file.save("map.png", ContentFile(content), save=False)
        instance.save()
        return instance

    test.map = obj(
        kind="map",
        name="Inn map",
        layer="map",
        x=5,
        y=6,
        width=640,
        height=480,
        locked=True,
        content=image_bytes(),
        data={"grid": {"size": 64}},
    )
    test.note = obj(kind="note", name="Clue", hidden=True, z=4, data={"text": "Hi"})
    test.npc_token = obj(kind="token", name="Innkeeper", character=test.npc, z=5)
    test.npc_token.controlled_by.add(test.player)
    test.foe_token = obj(
        kind="token", name="Wolf", foe=test.foe, z=6, data={"health": {"value": 3}}
    )
    test.pc_token = obj(kind="token", name="Hero", character=test.character, z=7)
    test.pet_token = obj(kind="token", name="Pet", character_foe=test.pet, z=8)
    combat = Combat.objects.create(table=test.table)
    Combatant.objects.create(combat=combat, token=test.foe_token)


def set_draft(master, draft=True):
    """Make the (published) master a draft of the curators desk, or publish it again."""
    Plot.objects.filter(pk=master.pk).update(is_homebrew=draft)


def build_master_world(test):
    """The plot table world with a master of the plot that carries its table.

    ``gm`` is staff; ``player`` and ``stranger`` are not. The wolf is a plot foe.
    """
    build_plot_table_world(test)
    test.element.foes.add(test.foe)
    test.master = test.plot.make_master(test.gm, with_table=True)
    test.master_table = test.master.tables.get()
    test.master_npc = test.master.plot_npc_set.get()


# Keys of a page config that would let an offline page (sandbox, preview) talk to the server.
SERVER_KEYS = re.compile(r"^(?:ws|csrf)|_url$")
# Static or media files such a page shows: the only URLs its config may hold.
ASSET_KEYS = {"url", "image_url", "model_url", "preview_url"}
# A relative import of a module of the table client.
IMPORT = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(?\s*)["'](?P<path>\.{1,2}/[^"']+)["']"""
)


def walk(value, path=""):
    """Every ``(path, key, value)`` of a JSON-like value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield path, key, item
            yield from walk(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from walk(item, f"{path}[{index}]")
