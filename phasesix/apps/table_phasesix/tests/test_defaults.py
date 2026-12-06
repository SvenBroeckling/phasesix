"""The starting layout of a new campaign table (``defaults.seed_default_table``)."""

import os
from unittest import mock

from django.conf import settings
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import translation
from PIL import Image
from taflor_server import api
from taflor_server.host import SourceRecord

from apps.characters.models import Character
from apps.plots.models import PlotFoe
from apps.rules.models import Foe, FoeType
from apps.table_phasesix import bridge, defaults
from apps.table_phasesix.defaults import MAP_SIDE
from apps.table_phasesix.host import PhaseSixHost
from apps.table_phasesix.tests.utils import (
    Table,
    create_table_world,
    image_bytes,
)


class Sources:
    """A stand-in for the ``phasesix`` token provider until SW4."""

    id = bridge.PROVIDER_ID

    def kinds(self, table):
        return []

    def list(self, table, user, query, kind, filters):
        return []

    def resolve(self, table, ref):
        model = Character if ref.kind == "character" else Foe
        record = model.objects.filter(pk=ref.id).first()
        if record is None:
            raise LookupError(ref)
        return SourceRecord(ref, record.name)

    def image(self, table, ref, user, size):
        return None

    def apply_token_patch(self, token, patch):
        return patch

    def policies(self):
        return []


def stored_table_files():
    root = os.path.join(settings.MEDIA_ROOT, "table")
    return {
        os.path.join(folder, name)
        for folder, _dirs, names in os.walk(root)
        for name in names
    }


def by_kind(table):
    objects = list(table.tableobject_set.order_by("z"))
    return {
        kind: [o for o in objects if o.kind == kind]
        for kind in (api.KIND_MAP, api.KIND_TOKEN, api.KIND_NOTE)
    }


class SeedDefaultTableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.plot = cls.campaign.get_or_create_plot()
        cls.npc = Character.objects.create(
            name="Innkeeper",
            created_by=cls.gm,
            plot=cls.plot,
            lineage=cls.character.lineage,
            pronoun=cls.character.pronoun,
            currency_map=cls.character.currency_map,
        )
        cls.foe_type = FoeType.objects.create(name_en="Beasts")
        cls.foe = Foe.objects.create(name_en="Wolf", name_de="Wolf", type=cls.foe_type)
        PlotFoe.objects.create(plot=cls.plot, foe=cls.foe)

    def setUp(self):
        self.campaign.backdrop_image = SimpleUploadedFile(
            "backdrop.png", image_bytes((400, 200)), "image/png"
        )
        self.campaign.save()
        patcher = mock.patch.object(
            PhaseSixHost, "token_providers", lambda host, table: [Sources()]
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def create_table(self, record=None, user=None, language="en"):
        with (
            translation.override(language),
            self.captureOnCommitCallbacks(execute=True),
        ):
            return api.create_table(
                bridge.game_for(record or self.campaign), "Fresh", user or self.gm
            )

    def test_a_new_campaign_table_gets_the_starting_layout(self):
        table = self.create_table()
        parts = by_kind(table)

        (battlemap,) = parts[api.KIND_MAP]
        self.assertEqual((battlemap.layer, battlemap.locked), ("map", True))
        self.assertFalse(battlemap.hidden)
        self.assertIs(battlemap.data["grid"]["enabled"], False)
        self.assertEqual((battlemap.width, battlemap.height), (MAP_SIDE, MAP_SIDE / 2))
        self.assertEqual((battlemap.x, battlemap.y), (-MAP_SIDE / 2, -MAP_SIDE / 4))

        pcs = [t for t in parts[api.KIND_TOKEN] if not t.hidden]
        self.assertEqual(
            [api.source_of(t) for t in pcs],
            [bridge.source_ref("character", self.character.pk)],
        )
        (pc,) = pcs
        self.assertEqual((pc.layer, pc.name), ("tokens", "Player character"))
        # The row of player characters is centred on the map.
        self.assertAlmostEqual(pc.x + pc.width / 2, 0)
        self.assertAlmostEqual(pc.y + pc.height / 2, 0)

        welcome, gm_note = parts[api.KIND_NOTE]
        self.assertFalse(welcome.hidden)
        self.assertIn("Table campaign", welcome.data["text"])
        self.assertIn("Tokens", welcome.data["text"])
        self.assertLess(welcome.x, battlemap.x + 100)
        self.assertLess(welcome.y, battlemap.y + 100)
        self.assertTrue(gm_note.hidden)
        self.assertIn("only visible to you", gm_note.data["text"])
        self.assertGreater(gm_note.x, battlemap.x + battlemap.width)

        hidden = [t for t in parts[api.KIND_TOKEN] if t.hidden]
        self.assertEqual(
            [api.source_of(t) for t in hidden],
            [
                bridge.source_ref("character", self.npc.pk),
                bridge.source_ref("foe", self.foe.pk),
            ],
        )
        self.assertTrue(all(t.x >= gm_note.x and t.y > gm_note.y for t in hidden))
        self.assertEqual(
            {o.created_by_id for o in table.tableobject_set.all()}, {self.gm.pk}
        )
        # Other tables are left alone.
        self.assertFalse(self.table.tableobject_set.exists())

        # The map is a copy of the campaign image.
        backdrop = self.campaign.backdrop_image.name
        self.assertNotEqual(battlemap.file.name, backdrop)
        with battlemap.file.open("rb") as stored, Image.open(stored) as image:
            self.assertEqual(image.size, (400, 200))
        with self.captureOnCommitCallbacks(execute=True):
            table.delete()
        self.assertTrue(default_storage.exists(backdrop))

    def test_deleting_the_campaign_deletes_the_seeded_files(self):
        from apps.campaigns.deletion import delete_campaign

        (battlemap,) = by_kind(self.create_table())[api.KIND_MAP]
        name = battlemap.file.name
        self.assertTrue(default_storage.exists(name))
        with self.captureOnCommitCallbacks(execute=True):
            delete_campaign(self.campaign)
        self.assertFalse(default_storage.exists(name))
        self.assertFalse(Table.objects.filter(pk=battlemap.table_id).exists())

    def test_master_tables_and_tables_without_a_user_start_empty(self):
        for record, user in ((self.master, self.staff), (self.campaign, None)):
            with self.subTest(record=record):
                with self.captureOnCommitCallbacks(execute=True):
                    table = api.create_table(bridge.game_for(record), "Empty", user)
                self.assertFalse(table.tableobject_set.exists())

    def test_the_campaign_picture_is_the_fallback_and_a_bad_one_is_skipped(self):
        self.campaign.backdrop_image = None
        self.campaign.image = SimpleUploadedFile(
            "portrait.png", image_bytes((100, 300)), "image/png"
        )
        self.campaign.save()
        (battlemap,) = by_kind(self.create_table())[api.KIND_MAP]
        self.assertAlmostEqual(battlemap.width, MAP_SIDE / 3)
        self.assertEqual(battlemap.height, MAP_SIDE)

        default_storage.delete(self.campaign.image.name)
        with self.assertLogs("apps.table_phasesix.defaults", "WARNING"):
            parts = by_kind(self.create_table(language="de"))
        self.assertEqual(parts[api.KIND_MAP], [])
        self.assertEqual(len(parts[api.KIND_TOKEN]), 3)
        # The notes speak the creating user's language.
        texts = " ".join(n.data["text"] for n in parts[api.KIND_NOTE])
        self.assertIn("Willkommen", texts)

        # Without PhaseSix's token sources (before SW4) the table gets the notes only.
        with (
            mock.patch.object(PhaseSixHost, "token_providers", lambda h, t: []),
            self.assertLogs("apps.table_phasesix.defaults", "WARNING"),
        ):
            parts = by_kind(self.create_table())
        self.assertEqual(parts[api.KIND_TOKEN], [])
        self.assertEqual([n.hidden for n in parts[api.KIND_NOTE]], [False, True])

    def test_a_failed_seed_leaves_no_table_and_no_file(self):
        before = stored_table_files()
        with (
            mock.patch.object(
                defaults, "create_note", side_effect=RuntimeError("seed")
            ),
            self.assertRaises(RuntimeError),
        ):
            self.create_table()
        self.assertEqual(stored_table_files(), before)
        self.assertFalse(Table.objects.filter(name="Fresh").exists())

    def test_the_queries_grow_only_by_the_tokens(self):
        def count():
            with CaptureQueriesContext(connection) as queries:
                self.create_table()
            return len(queries)

        before = count()
        for index in range(3):
            PlotFoe.objects.create(
                plot=self.plot,
                foe=Foe.objects.create(name_en=f"Foe {index}", type=self.foe_type),
            )
        after = count()
        # TODO(SW-host): each token is one api.create_object (Taflor has no public
        # bulk create), about a dozen queries; the rest of the seed is constant.
        self.assertLessEqual((after - before) / 3, 15)
        self.assertLessEqual(before, 100)
