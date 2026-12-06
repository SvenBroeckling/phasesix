"""``bridge``: from campaigns, plots and records to games, tables and table objects."""

from unittest.mock import patch

from django.test import TestCase
from taflor_server import api
from taflor_server.api import SourceRef

from apps.plots.models import Handout, Plot
from apps.rules.models import Foe, FoeType
from apps.table_links.models import ObjectLink
from apps.table_phasesix import bridge
from apps.table_phasesix.tests.utils import (
    TableObject,
    create_table_world,
    linked_record,
    make_table,
    make_token,
)


class BridgeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        foe_type = FoeType.objects.create(name_en="Beasts")
        cls.wolf = Foe.objects.create(name_en="Wolf", name_de="Wolf", type=foe_type)
        cls.bear = Foe.objects.create(name_en="Bear", name_de="Bär", type=foe_type)
        cls.handout = Handout.objects.create(plot=cls.master, name="Letter")
        cls.other_handout = Handout.objects.create(plot=cls.master, name="Map")
        cls.hero = make_token(cls.table, "Hero", character=cls.character)
        cls.wolf_token = make_token(cls.table, "Wolf", foe=cls.wolf)
        cls.master_wolf = make_token(cls.master_table, "Wolf", foe=cls.wolf)
        cls.letter = make_token(cls.master_table, "Letter", handout=cls.handout)

    def test_refs_lead_to_their_records_and_back(self):
        ref = bridge.ref_of(self.wolf)
        self.assertEqual(ref, SourceRef("phasesix", "foe", str(self.wolf.pk)))
        self.assertEqual(bridge.record_of(ref), self.wolf)
        self.assertEqual(bridge.ref_of(self.character).kind, "character")
        self.assertIsNone(bridge.ref_of(self.handout))
        for ref in (
            SourceRef("standin", "foe", str(self.wolf.pk)),
            SourceRef("phasesix", "dragon", "1"),
            SourceRef("phasesix", "foe", "²"),
            SourceRef("phasesix", "foe", "999999"),
            None,
        ):
            with self.subTest(ref=ref):
                self.assertIsNone(bridge.record_of(ref))

    def test_objects_of_a_record_are_its_tokens_or_kept_images(self):
        self.assertEqual(
            set(bridge.objects_of(self.wolf)), {self.wolf_token, self.master_wolf}
        )
        self.assertEqual(
            list(bridge.objects_of(self.wolf, tables=[self.table])), [self.wolf_token]
        )
        self.assertEqual(list(bridge.objects_of(self.handout)), [self.letter])
        self.assertEqual(list(bridge.objects_of(self.other_handout)), [])
        self.assertEqual(list(bridge.objects_of(self.campaign)), [])
        self.assertEqual(
            set(bridge.objects_of_any([self.character, self.handout])),
            {self.hero, self.letter},
        )
        self.assertEqual(bridge.sourced_pks("foe"), {self.wolf.pk})
        self.assertEqual(
            bridge.sourced_pks("foe", tables=[self.master_table]), {self.wolf.pk}
        )
        self.assertEqual(bridge.sourced_pks("foe", ids=[self.bear.pk]), set())
        self.assertEqual(
            set(bridge.tokens_of_kind("foe", ids=[self.wolf.pk, self.bear.pk])),
            {self.wolf_token, self.master_wolf},
        )
        # A source whose id is no pk names no record, and nothing fails on it.
        TableObject.objects.create(
            table=self.table,
            kind=api.KIND_TOKEN,
            source=bridge.SourceRef("phasesix", "foe", "wolf-2").as_dict(),
        )
        self.assertEqual(bridge.sourced_pks("foe"), {self.wolf.pk})
        self.assertEqual(bridge.plot_item_of(self.letter), self.handout)
        self.assertIsNone(bridge.plot_item_of(self.wolf_token))

    def test_repoint_moves_tokens_and_kept_images_on_the_given_tables(self):
        changed = bridge.repoint("foe", {self.wolf.pk: self.bear.pk}, [self.table])
        self.assertEqual(changed, 1)
        self.assertEqual(linked_record(self.wolf_token), self.bear)
        self.assertEqual(linked_record(self.master_wolf), self.wolf)

        bridge.repoint("handout", {self.handout.pk: self.other_handout.pk})
        self.assertEqual(linked_record(self.letter), self.other_handout)

        # None unlinks: the token keeps its place without a source, the image its link row.
        bridge.repoint("foe", {self.wolf.pk: None})
        self.assertIsNone(
            api.source_of(TableObject.objects.get(pk=self.master_wolf.pk))
        )
        bridge.repoint("handout", {self.other_handout.pk: None})
        self.assertFalse(ObjectLink.objects.exists())

        with self.assertRaises(ValueError):
            bridge.repoint("campaign", {1: 2})

    def test_a_duplicated_kept_image_stays_the_handout(self):
        copy = TableObject.objects.create(
            table=self.master_table, kind=api.KIND_IMAGE, name="Letter"
        )
        api.objects_duplicated.send(
            sender=None,
            table=self.master_table,
            copies=[(self.letter, copy), (self.master_wolf, self.wolf_token)],
            user=self.staff,
        )
        self.assertEqual(linked_record(copy), self.handout)
        self.assertEqual(ObjectLink.objects.count(), 2)

    def test_the_game_follows_its_campaign_and_plots(self):
        game = bridge.game_of(self.campaign)
        self.assertEqual((game.name, game.public_view), ("Table campaign", False))
        plot = Plot.objects.create(
            name="Campaign plot",
            created_by=self.gm,
            campaign=self.campaign,
            world_extension_id=self.campaign.world_extension_id,
            epoch_extension_id=self.campaign.epoch_extension_id,
        )
        make_table(plot, "Plot copy")

        self.campaign.name = "Renamed"
        self.campaign.visibility = self.campaign.Visibility.PUBLIC
        self.campaign.save()
        game.refresh_from_db()
        self.assertEqual((game.name, game.public_view), ("Renamed", True))
        self.assertIs(bridge.game_of(plot).public_view, True)

        # Hiding the campaign again ends public viewing.
        self.campaign.visibility = self.campaign.Visibility.PARTICIPANTS
        self.campaign.save()
        self.assertIs(bridge.game_of(self.campaign).public_view, False)

        self.master.name = "Renamed master"
        self.master.save()
        self.assertEqual(bridge.game_of(self.master).name, "Renamed master")
        self.assertIs(bridge.game_of(self.master).public_view, False)
        # A name longer than a game's is cut to fit.
        self.assertEqual(len(bridge.game_values(Plot(name="x" * 300))["name"]), 128)

    def test_a_player_joining_or_leaving_tells_the_campaigns_tables(self):
        with patch.object(api, "members_changed") as changed:
            with self.captureOnCommitCallbacks(execute=True):
                self.character.campaign = None
                self.character.save()
            self.assertEqual(changed.call_count, 1)
            self.assertEqual(changed.call_args.args[0].pk, self.table.pk)
            changed.reset_mock()
            with self.captureOnCommitCallbacks(execute=True):
                self.character.campaign = self.campaign
                self.character.save()
                self.character.save()
            self.assertEqual(changed.call_count, 1)
            changed.reset_mock()
            with self.captureOnCommitCallbacks(execute=True):
                self.character.description = "Grew up by the sea."
                self.character.save()
            changed.assert_not_called()

    def test_the_master_table_url_is_the_newest_tables(self):
        self.assertEqual(
            bridge.master_table_url(self.master),
            f"/curators_desk/plots/{self.master.pk}/table/{self.master_table.pk}/",
        )
        other = Plot.objects.create(
            name="Empty",
            created_by=self.staff,
            world_extension_id=self.master.world_extension_id,
            epoch_extension_id=self.master.epoch_extension_id,
        )
        self.assertIsNone(bridge.master_table_url(other))
