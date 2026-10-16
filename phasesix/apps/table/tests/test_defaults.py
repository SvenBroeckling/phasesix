from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from apps.campaigns.models import Campaign, CampaignFoe
from apps.characters.models import Character
from apps.rules.models import Foe, FoeType
from apps.table.defaults import MAP_SIDE, seed_default_table
from apps.table.models import Table, TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    image_bytes,
    plot_element,
    stored_table_files,
)


def add_backdrop_npc_and_foe(test, backdrop_size=(400, 200)):
    """Backdrop, an NPC and a foe for the campaign of ``create_table_world``."""
    test.other_character = Character.objects.get(name="Other character")
    if backdrop_size:
        test.campaign.backdrop_image = SimpleUploadedFile(
            "backdrop.png", image_bytes(backdrop_size), "image/png"
        )
        test.campaign.save()
    test.npc = Character.objects.create(
        name="Innkeeper",
        created_by=test.gm,
        npc_campaign=test.campaign,
        lineage=test.character.lineage,
        pronoun=test.character.pronoun,
        currency_map=test.character.currency_map,
    )
    foe = Foe.objects.create(
        name_en="Wolf", name_de="Wolf", type=FoeType.objects.create(name_en="Beasts")
    )
    test.foe = foe
    test.element = plot_element(test.campaign, foe)
    # The campaign page's foe list is not seeded: only plot foes are.
    CampaignFoe.objects.create(campaign=test.campaign, foe=foe, health=4)


def objects_by_role(table):
    objects = list(table.tableobject_set.prefetch_related("controlled_by"))
    return {
        "maps": [o for o in objects if o.kind == "map"],
        "tokens": [o for o in objects if o.kind == "token"],
        "notes": [o for o in objects if o.kind == "note"],
    }


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class SeedDefaultTableTests(TestCase):
    def setUp(self):
        create_table_world(self)
        add_backdrop_npc_and_foe(self)

    def create_table(self, language="en"):
        self.client.force_login(self.gm)
        response = self.client.post(
            reverse("table:create", kwargs={"campaign_slug": self.campaign.slug}),
            {"name": "Fresh"},
            HTTP_ACCEPT_LANGUAGE=language,
        )
        self.assertEqual(response.status_code, 302)
        return Table.objects.get(name="Fresh", campaign=self.campaign)

    def test_new_table_gets_the_starting_layout(self):
        table = self.create_table()
        parts = objects_by_role(table)

        (battlemap,) = parts["maps"]
        self.assertEqual(battlemap.layer, "map")
        self.assertTrue(battlemap.locked)
        self.assertFalse(battlemap.hidden)
        self.assertEqual(battlemap.data["grid"]["enabled"], False)
        self.assertEqual(battlemap.data["grid"]["size"], 64)
        self.assertEqual((battlemap.width, battlemap.height), (MAP_SIDE, MAP_SIDE / 2))
        self.assertEqual((battlemap.x, battlemap.y), (-MAP_SIDE / 2, -MAP_SIDE / 4))

        pcs = [t for t in parts["tokens"] if not t.hidden]
        self.assertEqual(
            {(t.character_id, tuple(t.controller_ids())) for t in pcs},
            {
                (self.character.pk, (self.player.pk,)),
                (self.other_character.pk, (self.other_player.pk,)),
            },
        )
        self.assertEqual({t.layer for t in pcs}, {"tokens"})
        self.assertEqual(len({t.y for t in pcs}), 1)
        centres = sorted(t.x + t.width / 2 for t in pcs)
        self.assertAlmostEqual(sum(centres) / len(centres), 0)
        self.assertTrue(all(t.data["border"]["width"] == 3 for t in pcs))

        welcome = next(n for n in parts["notes"] if not n.hidden)
        self.assertIn("Table campaign", welcome.data["text"])
        self.assertIn("Tokens", welcome.data["text"])
        self.assertLess(welcome.x, battlemap.x + 100)
        self.assertLess(welcome.y, battlemap.y + 100)

        gm_note = next(n for n in parts["notes"] if n.hidden)
        self.assertIn("only visible to you", gm_note.data["text"])
        self.assertGreater(gm_note.x, battlemap.x + battlemap.width)
        hidden = [t for t in parts["tokens"] if t.hidden]
        self.assertEqual(
            {(t.character_id, t.foe_id) for t in hidden},
            {(self.npc.pk, None), (None, self.foe.pk)},
        )
        self.assertTrue(all(t.controller_ids() == [] for t in hidden))
        self.assertTrue(all(t.x >= gm_note.x and t.y > gm_note.y for t in hidden))
        self.assertEqual(
            {o.created_by_id for o in table.tableobject_set.all()}, {self.gm.pk}
        )

    def test_notes_use_the_creating_users_language(self):
        table = self.create_table(language="de")
        texts = " ".join(n.data["text"] for n in objects_by_role(table)["notes"])
        self.assertIn("Willkommen", texts)
        self.assertIn("Spielleitung – nur für dich sichtbar", texts)

    def test_map_is_a_copy_of_the_campaign_image(self):
        table = self.create_table()
        (battlemap,) = objects_by_role(table)["maps"]
        backdrop = self.campaign.backdrop_image.name
        self.assertNotEqual(battlemap.file.name, backdrop)
        self.assertTrue(battlemap.file.name.startswith(f"table/{table.pk}/"))
        with battlemap.file.open("rb") as stored, Image.open(stored) as image:
            self.assertEqual(image.size, (400, 200))

        battlemap.file.delete(save=False)
        battlemap.delete()
        self.assertTrue(default_storage.exists(backdrop))
        table.delete()
        self.assertTrue(default_storage.exists(backdrop))

    @override_settings(TABLE_MAX_IMAGE_PX=100)
    def test_map_goes_through_the_upload_pipeline(self):
        (battlemap,) = objects_by_role(self.create_table())["maps"]
        with battlemap.file.open("rb") as stored, Image.open(stored) as image:
            self.assertEqual(image.size, (100, 50))
        self.assertEqual(battlemap.width, MAP_SIDE)

    def test_campaign_image_is_the_fallback(self):
        self.campaign.backdrop_image = None
        self.campaign.image = SimpleUploadedFile(
            "portrait.png", image_bytes((100, 300)), "image/png"
        )
        self.campaign.save()
        (battlemap,) = objects_by_role(self.create_table())["maps"]
        self.assertAlmostEqual(battlemap.width, MAP_SIDE / 3)
        self.assertEqual(battlemap.height, MAP_SIDE)

    def test_unreadable_campaign_image_is_skipped(self):
        default_storage.delete(self.campaign.backdrop_image.name)
        parts = objects_by_role(self.create_table())
        self.assertEqual(parts["maps"], [])
        self.assertEqual(len(parts["notes"]), 2)
        self.assertEqual(len(parts["tokens"]), 4)

    def test_empty_campaign_gets_the_notes_only(self):
        campaign = Campaign.objects.create(
            name="Empty",
            created_by=self.gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        table = Table.objects.create(campaign=campaign, name="Empty")
        seed_default_table(table, self.gm)
        parts = objects_by_role(table)
        self.assertEqual((parts["maps"], parts["tokens"]), ([], []))
        self.assertEqual(sorted(n.hidden for n in parts["notes"]), [False, True])

    def test_opening_the_first_table_seeds_it(self):
        self.table.delete()
        self.client.force_login(self.player)
        response = self.client.post(
            reverse("table:open", kwargs={"campaign_slug": self.campaign.slug})
        )
        self.assertEqual(response.status_code, 302)
        table = Table.objects.get(campaign=self.campaign)
        parts = objects_by_role(table)
        self.assertEqual(len(parts["maps"]), 1)
        self.assertEqual(len(parts["tokens"]), 4)
        # Opening it again doesn't seed a second time.
        self.client.post(
            reverse("table:open", kwargs={"campaign_slug": self.campaign.slug})
        )
        self.assertEqual(table.tableobject_set.count(), 7)

    def test_failed_seed_leaves_no_file(self):
        before = stored_table_files()
        for url, data in (
            (
                reverse("table:create", kwargs={"campaign_slug": self.campaign.slug}),
                {"name": "Fresh"},
            ),
            (reverse("table:open", kwargs={"campaign_slug": self.campaign.slug}), {}),
        ):
            with self.subTest(url=url):
                self.table.delete()
                self.client.force_login(self.gm)
                with (
                    mock.patch.object(
                        TableObject.objects,
                        "bulk_create",
                        side_effect=RuntimeError("db"),
                    ),
                    self.assertRaises(RuntimeError),
                ):
                    self.client.post(url, data)
                self.assertEqual(stored_table_files(), before)
                self.assertFalse(Table.objects.filter(campaign=self.campaign).exists())
                self.table = Table.objects.create(campaign=self.campaign, name="Ruins")

    def test_existing_tables_are_left_alone(self):
        self.create_table()
        self.assertFalse(self.table.tableobject_set.exists())

    def test_query_count_does_not_grow_with_objects(self):
        def count_queries():
            table = Table.objects.create(campaign=self.campaign, name="Count")
            with CaptureQueriesContext(connection) as queries:
                seed_default_table(table, self.gm)
            return len(queries)

        before = count_queries()
        for index in range(5):
            self.element.foes.add(
                Foe.objects.create(name_en=f"Foe {index}", type=self.foe.type)
            )
            Character.objects.create(
                name=f"NPC {index}",
                created_by=self.gm,
                npc_campaign=self.campaign,
                lineage=self.character.lineage,
                pronoun=self.character.pronoun,
                currency_map=self.character.currency_map,
            )
        after = count_queries()
        # Foes cost nothing extra; a character only the queries for its
        # max health (aspect modifiers).
        per_character = (after - before) / 5
        self.assertLessEqual(per_character, 5)
        self.assertLessEqual(before, 25)


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class SeededTableSocketTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        add_backdrop_npc_and_foe(self)
        self.seeded = Table.objects.create(campaign=self.campaign, name="Seeded")
        seed_default_table(self.seeded, self.gm)

    async def state_for(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.seeded.pk}/",
            headers=[(b"origin", b"http://testserver")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        try:
            return await socket.receive_json_from()
        finally:
            await socket.disconnect()

    async def test_players_never_receive_the_gm_area(self):
        hidden_ids = await database_sync_to_async(
            lambda: {
                str(pk)
                for pk in TableObject.objects.filter(
                    table=self.seeded, hidden=True
                ).values_list("pk", flat=True)
            }
        )()
        self.assertEqual(len(hidden_ids), 3)

        gm_state = await self.state_for(self.gm)
        self.assertEqual(len(gm_state["objects"]), 7)
        self.assertTrue(hidden_ids <= {o["id"] for o in gm_state["objects"]})

        player_state = await self.state_for(self.player)
        player_ids = {o["id"] for o in player_state["objects"]}
        self.assertEqual(len(player_ids), 4)
        self.assertFalse(hidden_ids & player_ids)
        own = [
            o
            for o in player_state["objects"]
            if o["kind"] == "token" and o["controlled_by"] == [self.player.pk]
        ]
        self.assertEqual(len(own), 1)
        (battlemap,) = [o for o in player_state["objects"] if o["kind"] == "map"]
        self.assertTrue(battlemap["url"].endswith(".png"))
