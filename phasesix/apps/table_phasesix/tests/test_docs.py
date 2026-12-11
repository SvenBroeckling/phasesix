"""PhaseSix's part of the table documents (``apps.table_phasesix.docs``) through the MCP.

``TableDocsTest`` puts stand-in token and library providers in, so it tests the documents
and creators apart from PhaseSix's providers. ``TableMcpSmokeTest`` runs them with the
real ones (``providers.tokens``, ``providers.adventure``, ``providers.world``).
"""

import re
from unittest import mock
from urllib.parse import urlsplit

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from taflor_server import api
from taflor_server.host import SourceEntry, SourceKind, SourceRecord, SourceRef

from apps.knowledge.docs import read_frontmatter
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import (
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
    image_bytes,
)
from apps.plots.models import Handout, Location, PlotElement, PlotFoe
from apps.rules.models import Extension, Foe, FoeType
from apps.table_phasesix import bridge
from apps.table_phasesix.host import PhaseSixHost
from apps.table_phasesix.tests.test_props import make_prop
from apps.table_phasesix.tests.utils import Table, TableObject, make_table


class FakeTokens:
    id = "fake"

    def kinds(self, table):
        return [SourceKind("character", "Characters")]

    def list(self, table, user, query, kind, filters):
        ref = SourceRef(self.id, "character", "7")
        return [
            SourceEntry(ref, "Ayla", detail="PC", health=(3, 5)),
            # A player renamed what they control: a name stays on its line.
            SourceEntry(SourceRef(self.id, "character", "8"), "Bo\n# Hacked"),
        ]

    def resolve(self, table, ref):
        if (ref.kind, ref.id) != ("character", "7"):
            raise LookupError(ref)
        return SourceRecord(ref, "Ayla", footprint=(2, 1))

    def policies(self):
        return []


class FakeLibrary:
    def __init__(self, provider_id, entries, specs):
        self.id = provider_id
        self.label = provider_id.title()
        self.entries = entries
        self.specs = specs
        self.kept = []
        self.refuse = None
        # The plot a keep links a real handout or location in, as the adventure does.
        self.plot = None

    def browse(self, table, user, query, path):
        return self.entries.get(path, [])

    def add(self, table, user, entry_id, at):
        if entry_id not in self.specs:
            raise LookupError(entry_id)
        return [dict(spec) for spec in self.specs[entry_id]]

    def keep_as(self, table, user, obj, kind, name):
        if self.refuse:
            raise api.KeepRefused(self.refuse)
        self.kept.append((obj.pk, kind, name))
        if self.plot is not None:
            model = Handout if kind == "handout" else Location
            bridge.link_plot_item(obj, model.objects.create(plot=self.plot, name=name))
        return {"name": name, "url": "/plots/1/"}


def adventure():
    return FakeLibrary(
        "adventure",
        {
            None: [{"id": "c1", "name": "Chapter 1", "kind": "folder", "path": "c1"}],
            "c1": [{"id": "handout 3", "name": "Letter", "kind": "note"}],
        },
        {"handout 3": [{"kind": "note", "name": "Letter", "data": {"text": "Ink."}}]},
    )


def world():
    return FakeLibrary(
        "world",
        {None: [{"id": "wiki 5", "name": "Harbour", "kind": "image"}]},
        {
            "wiki 5": [
                {
                    "kind": "image",
                    "name": "Harbour",
                    "file": image_bytes(size=(40, 20)),
                    "content_type": "image/png",
                }
            ]
        },
    )


class TableDocsTest(KnowledgeTestCase):
    """``self.user`` runs a campaign with a table; staff edits a master plot's."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.player = create_user("player")
        cls.player_token = AccessToken.issue(cls.player)
        cls.staff = create_user("curator", is_staff=True)
        cls.staff_token = AccessToken.issue(cls.staff)
        cls.campaign = create_campaign("Bernstedt", cls.user, players=[cls.player])
        cls.plot = create_plot("Heist", cls.user, campaign=cls.campaign)
        cls.master = create_plot("Manor", cls.staff, extensions_from=cls.campaign)
        cls.table = make_table(cls.campaign, "Ruins")
        cls.master_table = make_table(cls.master, "Hall")
        cls.objects_path = f"/tables/{cls.table.pk}/objects/index.md"

    def setUp(self):
        super().setUp()
        self.tokens = FakeTokens()
        self.adventure = adventure()
        self.world = world()
        self.libraries = [self.adventure, self.world]
        for name, value in (
            ("token_providers", lambda host, table: [self.tokens]),
            ("library_providers", lambda host, table: self.libraries),
            # New tables start empty here: the fake tokens can't seed PhaseSix's
            # (test_defaults covers the starting layout).
            ("table_created", lambda host, table, user: None),
        ):
            patcher = mock.patch.object(PhaseSixHost, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def read(self, path, token=None):
        text = self.call("read", token=token, path=path)
        return read_frontmatter(text), text

    def write(self, fields, path=None, expect_error=False, token=None):
        with self.captureOnCommitCallbacks(execute=True):
            return self.call(
                "write",
                token=token,
                path=path or self.objects_path,
                fields=fields,
                expect_error=expect_error,
            )

    def created(self, answer):
        object_id = re.search(r"/objects/([0-9a-f-]{36})\.md", answer)[1]
        return TableObject.objects.get(pk=object_id)

    def test_a_table_names_its_campaign_or_master_plot(self):
        values, text = self.read(f"/tables/{self.table.pk}.md")
        self.assertEqual(values["campaign"], f"/campaigns/{self.campaign.slug}.md")
        self.assertIs(values["master"], False)
        self.assertIn("player_permissions", values)
        self.assertEqual(values["sources"], f"/tables/{self.table.pk}/sources.md")
        self.assertIn("Virtual table of the campaign Bernstedt", text)

        values, text = self.read(f"/tables/{self.master_table.pk}.md", self.staff_token)
        self.assertEqual(values["plot"], f"/plots/{self.master.pk}.md")
        self.assertIs(values["master"], True)
        self.assertNotIn("player_permissions", values)
        self.assertIn("Virtual table of the master plot Manor", text)

        # A handout an object is kept as.
        handout = Handout.objects.create(plot=self.plot, name="Letter")
        obj = api.create_object(self.table, self.user, api.KIND_NOTE, {"x": 0, "y": 0})
        bridge.link_plot_item(obj, handout)
        values, _text = self.read(f"/tables/{self.table.pk}/objects/{obj.pk}.md")
        self.assertEqual(
            values["plot_item"],
            {
                "kind": "handout",
                "id": handout.pk,
                "name": "Letter",
                "path": f"/plots/{self.plot.pk}/handouts/{handout.pk}.md",
            },
        )

    def test_the_table_lists_of_a_campaign_and_a_master_plot(self):
        campaign_list = f"/campaigns/{self.campaign.slug}/tables/index.md"
        master_list = f"/plots/{self.master.pk}/tables/index.md"
        _values, text = self.read(campaign_list)
        self.assertIn(f"[Ruins](/tables/{self.table.pk}.md)", text)
        self.assertNotIn("Hall", text)
        _values, text = self.read(master_list, self.staff_token)
        self.assertIn(f"[Hall](/tables/{self.master_table.pk}.md)", text)

        answer = self.write({}, path=campaign_list)
        self.assertEqual(self.created_table(answer).name, "Bernstedt")
        answer = self.write({"name": "Crypt"}, path=master_list, token=self.staff_token)
        self.assertEqual(self.created_table(answer).name, "Crypt")

        for path, token, message in (
            (campaign_list, self.player_token, "Only the game master"),
            (master_list, self.token, "Only staff"),
            (f"/plots/{self.plot.pk}/tables/index.md", None, "Only master plots"),
        ):
            with self.subTest(path=path):
                text = self.call("read", token=token, path=path, expect_error=True)
                self.assertIn(message, text)

    def created_table(self, answer):
        from apps.table_phasesix.tests.utils import Table

        return Table.objects.get(pk=re.search(r"/tables/(\d+)\.md", answer)[1])

    def test_sources_list_what_the_providers_offer(self):
        path = f"/tables/{self.table.pk}/sources.md"
        values, text = self.read(path)
        self.assertEqual(values["objects"], self.objects_path)
        self.assertIn("* `character 7`: Ayla (health 3/5, PC)", text)
        self.assertIn("* `character 8`: Bo # Hacked", text)
        self.assertNotIn("\n# Hacked", text)
        self.assertIn("* `handout 3`: Letter (note, in Chapter 1)", text)
        self.assertIn("* `wiki 5`: Harbour (image)", text)

        self.libraries = []
        with mock.patch.object(PhaseSixHost, "token_providers", lambda h, t: []):
            _values, text = self.read(path)
        self.assertIn("no token sources yet", text)
        self.assertIn("no libraries yet", text)
        self.assertIn("This table offers no props.", text)
        text = self.call("read", token=self.player_token, path=path, expect_error=True)
        self.assertIn("Only the game master", text)

    def test_tokens_and_items_come_from_the_providers(self):
        token = self.created(
            self.write({"kind": "token", "source": "character 7", "position": "auto"})
        )
        self.assertEqual(
            (token.name, token.width, token.height),
            ("Ayla", 200, 100),
        )
        self.assertEqual(api.source_of(token), SourceRef("fake", "character", "7"))

        note = self.created(self.write({"kind": "plot_item", "item": "handout 3"}))
        self.assertEqual((note.kind, note.name), (api.KIND_NOTE, "Letter"))
        self.assertEqual(note.data["text"], "Ink.")
        image = self.created(
            self.write({"kind": "wiki_item", "page": "wiki 5", "hidden": True})
        )
        self.assertEqual(
            (image.kind, image.name, image.width, image.height, image.hidden),
            (api.KIND_IMAGE, "Harbour", 40, 20, True),
        )

        for fields, message in (
            ({"kind": "token", "source": "character 99"}, "no character 99"),
            ({"kind": "token", "source": "7"}, "source: expected"),
            ({"kind": "plot_item", "item": "handout 4"}, "no 'handout 4'"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(fields, expect_error=True))
        self.libraries = []
        text = self.write({"kind": "wiki_item", "page": "wiki 5"}, expect_error=True)
        self.assertIn("no library for a wiki_item", text)

    def test_written_texts_keep_their_wiki_links(self):
        """A note's or GM info's text written through the MCP keeps its wiki links, on
        create and on change: the table shows them as links (``note_text``)."""
        note = self.created(
            self.write({"kind": "note", "text": "In [[bielefeld|Bielefeld]]."})
        )
        gminfo = self.created(
            self.write({"kind": "gminfo:gminfo", "text": "Ask [[henny|Henny]]."})
        )
        self.assertEqual(
            [note.data["text"], gminfo.data["text"]],
            ["In [[bielefeld|Bielefeld]].", "Ask [[henny|Henny]]."],
        )
        self.write(
            {"data": {"text": "Near [[waldhoehe|Waldhöhe]] and [[lindenhof]]."}},
            path=f"/tables/{self.table.pk}/objects/{note.pk}.md",
        )
        note.refresh_from_db()
        self.assertEqual(
            note.data["text"], "Near [[waldhoehe|Waldhöhe]] and [[lindenhof]]."
        )

    def upload(self, fields, data=None):
        text = self.call("table_upload_url", path=self.objects_path, fields=fields)
        url = urlsplit(re.search(r"https?://\S+/llm/table-upload/\S+", text)[0]).path
        with self.captureOnCommitCallbacks(execute=True):
            return Client().put(
                url, data or image_bytes(size=(30, 30)), "application/octet-stream"
            )

    def test_an_upload_keeps_its_picture_in_the_plot(self):
        self.adventure.plot = self.plot
        response = self.upload({"kind": "map", "name": "Cave", "columns": 10})
        self.assertEqual(response.status_code, 201, response.content)
        answer = response.json()
        location = Location.objects.get(plot=self.plot, name="Cave")
        # Paths the read tool takes, not the mirror's (/llm/...).
        self.assertEqual(
            answer["kept_as"],
            {
                "kind": "location",
                "name": "Cave",
                "url": "/plots/1/",
                "path": f"/plots/{self.plot.pk}/locations/{location.pk}.md",
            },
        )
        self.assertEqual(self.adventure.kept, [(mock.ANY, "location", "Cave")])
        obj = TableObject.objects.get(pk=answer["id"])
        self.assertEqual((obj.kind, obj.name), (api.KIND_MAP, "Cave"))
        self.assertEqual(answer["path"], f"/tables/{self.table.pk}/objects/{obj.pk}.md")
        self.assertIn('kind: "map"', self.call("read", path=answer["path"]))
        self.adventure.plot = None

        for fields, why in (
            ({"kind": "image", "name": "Note", "keep_as": "none"}, 'keep_as is "none"'),
            ({"kind": "image"}, "no name"),
        ):
            with self.subTest(fields=fields):
                answer = self.upload(fields).json()
                self.assertIsNone(answer["kept_as"])
                self.assertTrue(answer["not_kept"].startswith(why), answer)

        self.adventure.refuse = "The plot keeps no maps."
        before = TableObject.objects.count()
        response = self.upload({"kind": "map", "name": "Cave"})
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("keep_as: The plot keeps no maps.", response.content.decode())
        self.assertEqual(TableObject.objects.count(), before)

        self.libraries = []
        answer = self.upload({"kind": "image", "name": "Letter"}).json()
        self.assertEqual(answer["not_kept"], "this table keeps nothing yet")
        text = self.call(
            "table_upload_url",
            path=self.objects_path,
            fields={"kind": "image", "keep_as": "chest"},
            expect_error=True,
        )
        self.assertIn("keep_as: one of handout, location, none", text)


class TableMcpSmokeTest(KnowledgeTestCase):
    """The table documents with PhaseSix's own providers: read the table and sources.md,
    place a character's and a foe's token, a prop and a plot element's GM notes."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.player = create_user("player")
        cls.campaign = create_campaign("Bernstedt", cls.user, players=[cls.player])
        cls.pc = cls.campaign.character_set.get()
        cls.plot = create_plot("Heist", cls.user, campaign=cls.campaign)
        cls.element = PlotElement.objects.create(
            plot=cls.plot, name="Vault", gm_notes="The guard sleeps."
        )
        cls.wolf = Foe.objects.create(
            name_en="Wolf", type=FoeType.objects.create(name_en="Beasts")
        )
        cls.wolf.extensions.set([cls.campaign.world_extension])
        core = Extension.objects.create(
            name_de="Core", identifier="core", type="x", is_mandatory=True
        )
        make_prop("lantern", core)
        cls.table = make_table(cls.campaign, "Ruins")
        cls.objects_path = f"/tables/{cls.table.pk}/objects/index.md"

    def write(self, fields):
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.call("write", path=self.objects_path, fields=fields)
        object_id = re.search(r"/objects/([0-9a-f-]{36})\.md", answer)[1]
        return TableObject.objects.get(pk=object_id)

    def test_a_table_created_through_the_mcp_gets_the_starting_layout(self):
        self.campaign.backdrop_image = SimpleUploadedFile(
            "backdrop.png", image_bytes(size=(40, 20)), "image/png"
        )
        self.campaign.save()
        PlotFoe.objects.create(plot=self.plot, foe=self.wolf)
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.call(
                "write",
                path=f"/campaigns/{self.campaign.slug}/tables/index.md",
                fields={"name": "Cellar"},
            )
        table = Table.objects.get(pk=re.search(r"/tables/(\d+)\.md", answer)[1])
        objects = list(table.tableobject_set.order_by("z"))

        self.assertEqual([o.layer for o in objects if o.kind == api.KIND_MAP], ["map"])
        (pc,) = (o for o in objects if o.kind == api.KIND_TOKEN and not o.hidden)
        self.assertEqual(
            api.source_of(pc), SourceRef("phasesix", "character", str(self.pc.pk))
        )
        shape = api.shape_objects(table, [pc], for_gm=True)[0]
        self.assertEqual(shape["owner"]["user_ids"], [self.player.pk])
        self.assertEqual(
            [o.hidden for o in objects if o.kind == api.KIND_NOTE], [False, True]
        )
        # The plot's foe waits hidden by the GM note.
        self.assertEqual(
            [
                api.source_of(o)
                for o in objects
                if o.kind == api.KIND_TOKEN and o.hidden
            ],
            [SourceRef("phasesix", "foe", str(self.wolf.pk))],
        )

    def test_read_the_table_and_its_sources_and_place_from_them(self):
        text = self.call("read", path=f"/tables/{self.table.pk}.md")
        self.assertIn("Virtual table of the campaign Bernstedt", text)

        text = self.call("read", path=f"/tables/{self.table.pk}/sources.md")
        for line in (
            f"* `character {self.pc.pk}`: {self.pc.name}",
            f"* `foe {self.wolf.pk}`: Wolf",
            "* `lantern`: Lantern",
            f"* `gm_notes:{self.element.pk}`: Vault",
        ):
            with self.subTest(line=line):
                self.assertIn(line, text)

        pc = self.write({"kind": "token", "source": f"character {self.pc.pk}"})
        self.assertEqual(
            api.source_of(pc), SourceRef("phasesix", "character", str(self.pc.pk))
        )
        # Its player controls it, as the record's owner.
        shape = api.shape_objects(self.table, [pc], for_gm=True)[0]
        self.assertEqual(shape["owner"]["user_ids"], [self.player.pk])
        wolf = self.write({"kind": "token", "source": f"foe {self.wolf.pk}"})
        self.assertEqual((wolf.name, wolf.data["health"]["value"]), ("Wolf", 6))
        prop = self.write({"kind": "prop", "prop": "lantern"})
        self.assertEqual((prop.kind, prop.data["prop"]), (api.KIND_PROP, "lantern"))
        notes = self.write({"kind": "plot_item", "item": f"gm_notes:{self.element.pk}"})
        self.assertEqual((notes.kind, notes.name), (api.KIND_GMINFO, "Vault"))
