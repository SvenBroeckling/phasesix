from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterFoe
from apps.plots.forms import MasterPlotForm
from apps.plots.models import Plot, PlotElement
from apps.rules.models import Foe, FoeType
from apps.table.cloning import clone_table
from apps.table.models import Combat, Combatant, Table, TableObject
from apps.table.tests.utils import (
    create_table_world,
    image_bytes,
    stored_table_files,
)
from apps.worlds.models import World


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

    def test_clone_keeps_objects_and_copies_their_files(self):
        self.table.saved_views.create(
            user=self.gm, key="v1", name="Gate", x=1, y=2, scale=1
        )
        npc_copy = self.npc.clone(plot=self.plot, created_by=self.gm)

        copy = clone_table(self.table, plot=self.plot, npc_map={self.npc.pk: npc_copy})

        # Settings and cloth, the cloth as a file of its own.
        self.assertIsNone(copy.campaign)
        self.assertEqual(copy.plot, self.plot)
        self.assertEqual(copy.name, self.table.name)
        self.assertEqual(copy.background_color, "#123456")
        self.assertEqual(copy.settings, self.table.settings)
        self.assertEqual(copy.as_dict()["pattern"]["key"], "damask")
        self.assertEqual(copy.start_view, self.table.start_view)
        # Saved views are their users', not the table's.
        self.assertFalse(copy.saved_views.exists())
        self.assertTrue(copy.cloth_image)
        self.assertNotEqual(copy.cloth_image.name, self.table.cloth_image.name)
        self.assertEqual(read(copy.cloth_image), read(self.table.cloth_image))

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

        # Player tokens are dropped, NPCs remapped, controllers and combats cleared.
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

        # Deleting a plot table deletes its files, not the original's.
        files = {
            copy.cloth_image.name.removeprefix("table/"),
            map_copy.file.name.removeprefix("table/"),
        }
        self.assertLessEqual(files, stored_table_files())
        with self.captureOnCommitCallbacks(execute=True):
            copy.delete()
        self.assertFalse(files & stored_table_files())
        self.assertTrue(self.map.file.storage.exists(self.map.file.name))

        # NPC tokens without a copy are dropped.
        copy = clone_table(self.table, plot=self.plot)
        self.assertEqual(
            list(
                copy.tableobject_set.filter(kind="token").values_list("name", flat=True)
            ),
            ["Wolf"],
        )
        copy.delete()

        # A failed clone removes the files it copied.
        before = stored_table_files()
        broken = TableObject(table=self.table, kind="image", z=99, data={})
        broken.file.name = "table/missing.png"
        broken.save()
        with self.assertRaises(FileNotFoundError):
            clone_table(self.table, plot=self.plot)
        self.assertEqual(stored_table_files(), before)
        self.assertEqual(Table.objects.filter(plot=self.plot).count(), 0)


class PlotMasterTableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_plot_table_world(cls)

    def master_url(self):
        return reverse("plots:master_plot", kwargs={"pk": self.plot.pk})

    def test_master_with_table_copies_it_with_the_masters_npcs(self):
        self.assertIn("with_table", MasterPlotForm(has_table=True).fields)
        self.assertNotIn("with_table", MasterPlotForm().fields)
        self.client.force_login(self.gm)
        response = self.client.get(self.master_url())
        self.assertIn("with_table", response.context["form"].fields)

        self.client.post(self.master_url(), {"name": "With table", "with_table": "on"})
        self.client.post(self.master_url(), {"name": "Without table"})

        self.assertFalse(Plot.objects.get(name="Without table").has_table)
        master = Plot.objects.get(name="With table")
        self.assertTrue(master.has_table)
        table = master.tables.get()
        master_npc = master.plot_npc_set.get()
        tokens = table.tableobject_set.filter(kind="token")
        self.assertEqual(tokens.get(name="Innkeeper").character, master_npc)
        self.assertFalse(tokens.filter(name__in=["Hero", "Pet"]).exists())
        self.assertTrue(table.tableobject_set.filter(kind="map").exists())
        # The campaign's table is untouched.
        self.assertEqual(self.table.tableobject_set.count(), 6)

        # Deleting the master deletes its table and files.
        files = {table.cloth_image.name.removeprefix("table/")}
        files.add(
            table.tableobject_set.get(kind="map").file.name.removeprefix("table/")
        )
        with self.captureOnCommitCallbacks(execute=True):
            master.delete_with_content()
        self.assertFalse(Table.objects.filter(pk=table.pk).exists())
        self.assertFalse(files & stored_table_files())

        # Without a campaign table the form offers no table.
        self.table.delete()
        response = self.client.get(self.master_url())
        self.assertNotIn("with_table", response.context["form"].fields)


class AdoptPlotTableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_plot_table_world(cls)
        # The generic world, which create_data offers everyone.
        World.objects.create(
            name_de="Generic",
            brand_name_de="Generic",
            slug="table-generic",
            extension=cls.campaign.world_extension,
            is_default=True,
            is_active=False,
        )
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

        # Now that the campaign has a table, adopting again asks first, in a
        # question for the campaign's GM only ...
        own = self.target.table_set.get()
        plot = self.target.plot
        self.assertEqual(self.assign().status_code, 409)
        self.assertEqual(list(self.target.table_set.all()), [own])
        self.assertEqual(Campaign.objects.get(pk=self.target.pk).plot, plot)
        self.client.force_login(self.player)
        question = reverse(
            "campaigns:xhr_assign_plot_table",
            kwargs={"pk": self.target.pk, "plot_pk": self.master.pk},
        )
        self.assertEqual(self.client.get(question).status_code, 403)

        # ... then "keep" adopts the plot without its table ...
        self.assertEqual(self.assign("keep").status_code, 200)
        self.target.refresh_from_db()
        self.assertEqual(self.target.plot.cloned_from, self.master)
        self.assertEqual(list(self.target.table_set.all()), [own])

        # ... and "overwrite" replaces the campaign's tables.
        self.assertEqual(self.assign("overwrite").status_code, 200)
        self.assertFalse(Table.objects.filter(pk=own.pk).exists())
        self.target.refresh_from_db()
        self.assertEqual(self.target.plot.cloned_from, self.master)
        self.assert_adopted_table(self.target.table_set.get())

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
