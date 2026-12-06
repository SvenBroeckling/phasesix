"""Copies of a table between a campaign and a master plot (``cloning``), ported from the
pre-switch ``test_plot_table``: mastering a plot with its table, adopting a master with
its table, and the remap of the copies' token sources and plot items."""

import os

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from taflor_server import api

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterFoe
from apps.plots.models import Handout, Location, PlotElement
from apps.rules.models import Foe, FoeType
from apps.table_links.models import ObjectLink
from apps.table_phasesix import bridge
from apps.table_phasesix.cloning import clone_table
from apps.table_phasesix.tests.utils import (
    Table,
    TableObject,
    create_table_world,
    image_bytes,
    make_token,
)
from apps.worlds.models import World

#: The ref kinds whose tokens mirror their source (health and the like).
MIRRORED_KINDS = ("character", "pet", "vehicle")


def stored_table_files():
    root = os.path.join(settings.MEDIA_ROOT, "table")
    return {
        os.path.join(folder, name)
        for folder, _dirs, names in os.walk(root)
        for name in names
    }


def refs(table):
    return {api.source_of(obj) for obj in table.tableobject_set.all()} - {None}


def plot_items(table):
    """``{object name: handout or location}`` of the table's kept plot items."""
    links = ObjectLink.objects.filter(table_object__table=table).exclude(
        handout__isnull=True, location__isnull=True
    )
    return {link.table_object.name: link.handout or link.location for link in links}


def build_plot_table_world(test):
    """A campaign whose table holds a map, a note, an NPC, foe, PC and pet token, and an
    image kept as a handout of the campaign's plot."""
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
    # The campaign's own foe: a master gets a lore copy of it.
    test.homebrew_foe = Foe.objects.create(
        name_en="Ghoul",
        name_de="Ghoul",
        type=test.foe.type,
        is_homebrew=True,
        homebrew_campaign=test.campaign,
    )
    test.pet = CharacterFoe.objects.create(character=test.character, foe=test.foe)
    test.map = api.create_file_object(
        test.table,
        test.gm,
        image_bytes(),
        "image/png",
        320,
        240,
        name="Inn map",
        kind=api.KIND_MAP,
        fields={"locked": True},
    )
    test.note = api.create_object(
        test.table,
        test.gm,
        api.KIND_NOTE,
        {"name": "Clue", "hidden": True, "data": {"text": "Hi"}},
    )
    make_token(test.table, "Innkeeper", character=test.npc)
    make_token(test.table, "Wolf", foe=test.foe)
    make_token(test.table, "Ghoul", foe=test.homebrew_foe)
    make_token(test.table, "Hero", character=test.character)
    make_token(test.table, "Pet", character_foe=test.pet)
    test.letter = Handout.objects.create(plot=test.plot, name="Letter")
    picture = api.create_file_object(
        test.table, test.gm, image_bytes(), "image/png", 0, 0, name="Letter"
    )
    ObjectLink.objects.create(table_object=picture, handout=test.letter)


class CloneTableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_plot_table_world(cls)

    def test_a_copy_follows_the_npc_copies_and_drops_the_players_sources(self):
        npc_copy = self.npc.clone(plot=self.plot, created_by=self.gm)
        copy = clone_table(self.table, plot=self.plot, npc_map={self.npc.pk: npc_copy})

        self.assertEqual(bridge.scope_of(copy).plot, self.plot)
        self.assertEqual(
            refs(copy),
            {
                bridge.source_ref("character", npc_copy.pk),
                bridge.source_ref("foe", self.foe.pk),
                bridge.source_ref("foe", self.homebrew_foe.pk),
            },
        )
        map_copy = copy.tableobject_set.get(kind=api.KIND_MAP)
        self.assertNotEqual(map_copy.file.name, self.map.file.name)
        self.assertTrue(copy.tableobject_set.get(name="Clue").hidden)
        # A plot item of another plot is never linked.
        self.assertEqual(plot_items(copy), {})

        # Deleting the copy deletes its files, not the original's.
        files = stored_table_files()
        with self.captureOnCommitCallbacks(execute=True):
            copy.delete()
        self.assertLess(stored_table_files(), files)
        self.assertTrue(self.map.file.storage.exists(self.map.file.name))

        # NPC tokens without a copy are dropped.
        copy = clone_table(self.table, plot=self.plot)
        self.assertEqual(
            sorted(
                copy.tableobject_set.filter(kind="token").values_list("name", flat=True)
            ),
            ["Ghoul", "Wolf"],
        )


class MasterTableTests(TestCase):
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

    def target_campaign(self):
        target = Campaign.objects.create(
            name="Target",
            created_by=self.gm,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        target.get_or_create_plot()
        return target

    def assign(self, campaign, master, table=None):
        self.client.force_login(self.gm)
        url = reverse(
            "campaigns:xhr_assign_plot",
            kwargs={"pk": campaign.pk, "plot_pk": master.pk},
        )
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(f"{url}?table={table}" if table else url)

    def assert_no_shared_mirrored_refs(self, *tables):
        """A1 (Taflor parity C15): a character, pet or vehicle is never the source of
        tokens on two of ``tables``, so a master table's tokens never mirror a
        campaign's characters."""
        seen = {}
        for table in tables:
            for ref in refs(table):
                if ref.kind in MIRRORED_KINDS:
                    self.assertNotIn(ref, seen, f"{ref} on {seen.get(ref)} and {table}")
                    seen[ref] = table

    def test_mastering_and_adopting_copy_the_table_with_its_own_sources(self):
        master = self.plot.make_master(self.gm, with_table=True)
        without = self.plot.make_master(self.gm, name="Without table")
        self.assertFalse(without.has_table)
        master_table = bridge.tables_of(master).get()
        master_npc = master.plot_npc_set.get()
        ghoul = master.lore_copies[self.homebrew_foe]
        self.assertEqual(
            refs(master_table),
            {
                bridge.source_ref("character", master_npc.pk),
                bridge.source_ref("foe", self.foe.pk),
                bridge.source_ref("foe", ghoul.pk),
            },
        )
        self.assertEqual(plot_items(master_table), {"Letter": master.handouts.get()})
        # Only a foe of the rules stays shared; foe tokens keep their own health.
        self.assertEqual(
            refs(self.table) & refs(master_table),
            {bridge.source_ref("foe", self.foe.pk)},
        )

        # Adopting it gives a campaign without a table a copy with its own NPC copies.
        target = self.target_campaign()
        self.assertEqual(self.assign(target, master).status_code, 200)
        target.refresh_from_db()
        adopted = bridge.tables_of(target).get()
        npc = target.plot.plot_npc_set.get()
        self.assertIn(bridge.source_ref("character", npc.pk), refs(adopted))
        self.assertEqual(plot_items(adopted), {"Letter": target.plot.handouts.get()})
        self.assert_no_shared_mirrored_refs(self.table, master_table, adopted)
        # The master keeps its table.
        self.assertTrue(master.has_table)

        # Now the campaign has a table: adopting again asks first ...
        self.assertEqual(self.assign(target, master).status_code, 409)
        # ... "keep" adopts the plot without its table ...
        self.assertEqual(self.assign(target, master, "keep").status_code, 200)
        self.assertEqual(list(bridge.tables_of(target)), [adopted])
        # ... and "overwrite" replaces the campaign's tables.
        self.assertEqual(self.assign(target, master, "overwrite").status_code, 200)
        self.assertFalse(Table.objects.filter(pk=adopted.pk).exists())
        target.refresh_from_db()
        replaced = bridge.tables_of(target).get()
        self.assertIn(
            bridge.source_ref("character", target.plot.plot_npc_set.get().pk),
            refs(replaced),
        )
        self.assert_no_shared_mirrored_refs(self.table, master_table, replaced)

        # A new campaign from the master gets its table too.
        url = reverse(
            "campaigns:create_data",
            kwargs={
                "world_pk": self.campaign.world_extension_id,
                "epoch_pk": self.campaign.epoch_extension_id,
            },
        )
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                f"{url}?plot_pk={master.pk}",
                {
                    "name": "From master",
                    "currency_map": self.campaign.currency_map_id,
                    "starting_template_points": 50,
                },
            )
        self.assertEqual(response.status_code, 302)
        campaign = Campaign.objects.get(name="From master")
        table = bridge.tables_of(campaign).get()
        self.assertIn(
            bridge.source_ref("character", campaign.plot.plot_npc_set.get().pk),
            refs(table),
        )
        self.assert_no_shared_mirrored_refs(self.table, master_table, replaced, table)

        # Deleting the master deletes its table and files.
        files = stored_table_files()
        with self.captureOnCommitCallbacks(execute=True):
            master.delete_with_content()
        self.assertFalse(Table.objects.filter(pk=master_table.pk).exists())
        self.assertLess(stored_table_files(), files)
        self.assertTrue(TableObject.objects.filter(table=self.table).exists())
        self.assertEqual(plot_items(self.table), {"Letter": self.letter})
        self.assertFalse(Location.objects.filter(plot=self.plot).exists())
