from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterFoe
from apps.plots.forms import MasterPlotForm
from apps.plots.models import Plot, PlotElement
from apps.rules.models import Foe, FoeType
from apps.table.cloning import clone_table
from apps.table.models import Combat, Combatant, Table, TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    disconnect_sockets,
    image_bytes,
    stored_table_files,
)


def read(field_file):
    with field_file.open("rb") as file:
        return file.read()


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


class PlotTableModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_plot_table_world(cls)

    def test_a_table_belongs_to_a_campaign_or_a_plot(self):
        for fields in ({}, {"campaign": self.campaign, "plot": self.plot}):
            with self.subTest(fields=fields), transaction.atomic():
                with self.assertRaises(IntegrityError):
                    Table.objects.create(name="Wrong", **fields)

    def test_clone_copies_table_settings_and_cloth_as_own_file(self):
        copy = clone_table(self.table, plot=self.plot)

        self.assertIsNone(copy.campaign)
        self.assertEqual(copy.plot, self.plot)
        self.assertEqual(copy.name, self.table.name)
        self.assertEqual(copy.background_color, "#123456")
        self.assertEqual(copy.settings, self.table.settings)
        self.assertEqual(copy.as_dict()["pattern"]["key"], "damask")
        self.assertEqual(copy.start_view, self.table.start_view)
        self.assertTrue(copy.cloth_image)
        self.assertNotEqual(copy.cloth_image.name, self.table.cloth_image.name)
        self.assertEqual(read(copy.cloth_image), read(self.table.cloth_image))

    def test_clone_keeps_objects_and_copies_their_files(self):
        copy = clone_table(self.table, plot=self.plot, npc_map={self.npc.pk: self.npc})

        map_copy = copy.tableobject_set.get(kind="map")
        self.assertNotEqual(map_copy.pk, self.map.pk)
        self.assertNotEqual(map_copy.file.name, self.map.file.name)
        self.assertTrue(map_copy.file.name.startswith(f"table/{copy.pk}/"))
        self.assertEqual(read(map_copy.file), read(self.map.file))
        for field in ("name", "layer", "x", "y", "width", "height", "z", "locked"):
            self.assertEqual(getattr(map_copy, field), getattr(self.map, field))
        self.assertEqual(map_copy.data, self.map.data)
        note = copy.tableobject_set.get(kind="note")
        self.assertTrue(note.hidden)
        self.assertEqual(note.data, {"text": "Hi"})

    def test_clone_drops_player_tokens_remaps_npcs_and_clears_controllers(self):
        npc_copy = self.npc.clone(plot=self.plot, created_by=self.gm)

        copy = clone_table(self.table, plot=self.plot, npc_map={self.npc.pk: npc_copy})

        tokens = copy.tableobject_set.filter(kind="token")
        self.assertEqual(
            sorted(tokens.values_list("name", flat=True)), ["Innkeeper", "Wolf"]
        )
        npc_token = tokens.get(name="Innkeeper")
        self.assertEqual(npc_token.character, npc_copy)
        self.assertEqual(npc_token.controller_ids(), [])
        foe_token = tokens.get(name="Wolf")
        self.assertEqual(foe_token.foe, self.foe)
        self.assertEqual(foe_token.data, {"health": {"value": 3}})
        self.assertFalse(Combat.objects.filter(table=copy).exists())

    def test_clone_drops_npc_tokens_without_a_copy(self):
        copy = clone_table(self.table, plot=self.plot)

        self.assertEqual(
            list(
                copy.tableobject_set.filter(kind="token").values_list("name", flat=True)
            ),
            ["Wolf"],
        )

    def test_failed_clone_removes_the_copied_files(self):
        before = stored_table_files()
        broken = TableObject(table=self.table, kind="image", z=99, data={})
        broken.file.name = "table/missing.png"
        broken.save()

        with self.assertRaises(FileNotFoundError):
            clone_table(self.table, plot=self.plot)

        self.assertEqual(stored_table_files(), before)
        self.assertEqual(Table.objects.filter(plot=self.plot).count(), 0)

    def test_deleting_a_plot_table_deletes_its_files(self):
        copy = clone_table(self.table, plot=self.plot)
        files = {
            copy.cloth_image.name.removeprefix("table/"),
            copy.tableobject_set.get(kind="map").file.name.removeprefix("table/"),
        }
        self.assertLessEqual(files, stored_table_files())

        with self.captureOnCommitCallbacks(execute=True):
            copy.delete()

        self.assertFalse(files & stored_table_files())
        self.assertTrue(self.map.file.storage.exists(self.map.file.name))


class PlotMasterTableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_plot_table_world(cls)

    def master_url(self):
        return reverse("plots:master_plot", kwargs={"pk": self.plot.pk})

    def test_master_without_table_option_has_no_table(self):
        master = self.plot.make_master(self.gm)

        self.assertFalse(master.has_table)

    def test_master_with_table_copies_it_with_the_masters_npcs(self):
        master = self.plot.make_master(self.gm, with_table=True)

        self.assertTrue(master.has_table)
        table = master.tables.get()
        master_npc = master.plot_npc_set.get()
        tokens = table.tableobject_set.filter(kind="token")
        self.assertEqual(tokens.get(name="Innkeeper").character, master_npc)
        self.assertFalse(tokens.filter(name__in=["Hero", "Pet"]).exists())
        self.assertTrue(table.tableobject_set.filter(kind="map").exists())
        # The campaign's table is untouched.
        self.assertEqual(self.table.tableobject_set.count(), 6)

    def test_form_offers_the_table_only_when_the_campaign_has_one(self):
        self.assertIn("with_table", MasterPlotForm(has_table=True).fields)
        self.assertNotIn("with_table", MasterPlotForm().fields)

        self.client.force_login(self.gm)
        response = self.client.get(self.master_url())
        self.assertContains(response, 'name="with_table"')
        self.table.delete()
        response = self.client.get(self.master_url())
        self.assertNotContains(response, 'name="with_table"')

    def test_master_view_passes_the_table_option(self):
        self.client.force_login(self.gm)

        self.client.post(self.master_url(), {"name": "With table", "with_table": "on"})
        self.client.post(self.master_url(), {"name": "Without table"})

        self.assertTrue(Plot.objects.get(name="With table").has_table)
        self.assertFalse(Plot.objects.get(name="Without table").has_table)

    def test_deleting_the_master_deletes_its_table_and_files(self):
        master = self.plot.make_master(self.gm, with_table=True)
        table = master.tables.get()
        files = {table.cloth_image.name.removeprefix("table/")}
        files.add(
            table.tableobject_set.get(kind="map").file.name.removeprefix("table/")
        )

        with self.captureOnCommitCallbacks(execute=True):
            master.delete_with_content()

        self.assertFalse(Table.objects.filter(pk=table.pk).exists())
        self.assertFalse(files & stored_table_files())


class AdoptPlotTableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_plot_table_world(cls)
        cls.master = cls.plot.make_master(cls.gm, with_table=True)
        cls.target = Campaign.objects.create(
            name="Target",
            created_by=cls.gm,
            world_extension=cls.campaign.world_extension,
            epoch_extension=cls.campaign.epoch_extension,
            currency_map=cls.campaign.currency_map,
        )
        cls.target.get_or_create_plot()

    def assign(self, table=None):
        self.client.force_login(self.gm)
        url = reverse(
            "campaigns:xhr_assign_plot",
            kwargs={"pk": self.target.pk, "plot_pk": self.master.pk},
        )
        return self.client.post(f"{url}?table={table}" if table else url)

    def assert_adopted_table(self, table):
        npc = self.target.plot.plot_npc_set.get()
        self.assertEqual(
            table.tableobject_set.get(kind="token", name="Innkeeper").character, npc
        )
        self.assertTrue(table.tableobject_set.filter(kind="map").exists())

    def test_assigning_to_a_campaign_without_table_clones_it(self):
        response = self.assign()

        self.assertEqual(response.status_code, 200)
        self.target.refresh_from_db()
        self.assert_adopted_table(self.target.table_set.get())
        # The master keeps its own table.
        self.assertTrue(self.master.has_table)

    def test_assigning_to_a_campaign_with_table_asks_first(self):
        own = Table.objects.create(campaign=self.target, name="Own")

        response = self.assign()

        self.assertEqual(response.status_code, 409)
        self.assertEqual(list(self.target.table_set.all()), [own])
        self.assertEqual(self.target.plot.cloned_from, None)

    def test_overwrite_replaces_the_campaigns_tables(self):
        own = Table.objects.create(campaign=self.target, name="Own")

        response = self.assign("overwrite")

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Table.objects.filter(pk=own.pk).exists())
        self.target.refresh_from_db()
        self.assertEqual(self.target.plot.cloned_from, self.master)
        self.assert_adopted_table(self.target.table_set.get())

    def test_keep_adopts_the_plot_without_its_table(self):
        own = Table.objects.create(campaign=self.target, name="Own")

        response = self.assign("keep")

        self.assertEqual(response.status_code, 200)
        self.target.refresh_from_db()
        self.assertEqual(self.target.plot.cloned_from, self.master)
        self.assertEqual(list(self.target.table_set.all()), [own])

    def test_question_modal_offers_overwrite_and_keep(self):
        Table.objects.create(campaign=self.target, name="Own")
        self.client.force_login(self.gm)

        response = self.client.get(
            reverse(
                "campaigns:xhr_assign_plot_table",
                kwargs={"pk": self.target.pk, "plot_pk": self.master.pk},
            )
        )

        self.assertContains(response, "?table=overwrite")
        self.assertContains(response, "?table=keep")

    def test_question_modal_is_for_the_campaigns_gm_only(self):
        self.client.force_login(self.player)

        response = self.client.get(
            reverse(
                "campaigns:xhr_assign_plot_table",
                kwargs={"pk": self.target.pk, "plot_pk": self.master.pk},
            )
        )

        self.assertEqual(response.status_code, 403)

    def test_plot_choice_asks_only_when_both_have_a_table(self):
        self.target.plot.delete_with_content()
        self.client.force_login(self.gm)
        url = reverse(
            "campaigns:xhr_campaign_fragment",
            kwargs={"pk": self.target.pk, "fragment_template": "dramaturgy"},
        )
        question = reverse(
            "campaigns:xhr_assign_plot_table",
            kwargs={"pk": self.target.pk, "plot_pk": self.master.pk},
        )

        response = self.client.get(url)
        self.assertContains(response, "fa-chess-board")
        self.assertNotContains(response, question)
        Table.objects.create(campaign=self.target, name="Own")
        response = self.client.get(url)
        self.assertContains(response, question)

    def test_new_campaign_from_a_plot_gets_its_table(self):
        self.client.force_login(self.gm)
        url = reverse(
            "campaigns:create_data",
            kwargs={
                "world_pk": self.campaign.world_extension_id,
                "epoch_pk": self.campaign.epoch_extension_id,
            },
        )

        response = self.client.post(
            f"{url}?plot_pk={self.master.pk}",
            {
                "name": "From master",
                "currency_map": self.campaign.currency_map_id,
                "starting_template_points": 50,
            },
        )

        self.assertEqual(response.status_code, 302)
        campaign = Campaign.objects.get(name="From master")
        table = campaign.table_set.get()
        npc = campaign.plot.plot_npc_set.get()
        self.assertEqual(
            table.tableobject_set.get(kind="token", name="Innkeeper").character, npc
        )


class PlotTableAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_plot_table_world(cls)
        cls.master = cls.plot.make_master(cls.gm, with_table=True)
        cls.plot_table = cls.master.tables.get()

    def test_plot_tables_are_not_reachable_through_table_views(self):
        self.client.force_login(self.gm)
        for name in ("detail", "sources", "props", "plot"):
            with self.subTest(name=name):
                response = self.client.get(
                    reverse(f"table:{name}", kwargs={"pk": self.plot_table.pk})
                )
                self.assertEqual(response.status_code, 404)

    def test_plot_tables_are_not_listed_in_campaigns(self):
        self.client.force_login(self.gm)

        response = self.client.get(
            reverse("table:list", kwargs={"campaign_slug": self.campaign.slug})
        )

        self.assertNotIn(self.plot_table, response.context["tables"])
        self.assertFalse(self.plot_table.may_view(self.gm))
        self.assertFalse(self.plot_table.is_gm(self.gm))


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PlotTableConsumerTests(TransactionTestCase):
    def setUp(self):
        build_plot_table_world(self)
        self.plot_table = self.plot.make_master(self.gm, with_table=True).tables.get()
        self.sockets = []

    async def test_plot_table_socket_is_rejected(self):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.plot_table.pk}/",
            headers=[(b"origin", b"http://testserver")],
        )
        socket.scope["user"] = self.gm

        connected, _code = await socket.connect()

        self.assertTrue(connected)
        self.assertEqual(
            await socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )
        await socket.disconnect()
