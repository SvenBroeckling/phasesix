from importlib import import_module

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import translation

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.homebrew.models import make_lore
from apps.plots.models import Plot, PlotElement
from apps.rules.models import (
    Extension,
    Foe,
    FoeAction,
    FoeType,
    Lineage,
    Template,
    TemplateCategory,
)
from apps.table_phasesix.tests.utils import (
    TableObject,
    linked_record,
    make_table,
    make_token,
)

backfill = import_module("apps.plots.migrations.0032_backfill_master_foe_lore")


class MasterFoeLoreBackfillTests(TestCase):
    """The one-shot migration that turns an older master's campaign foes into its lore."""

    @classmethod
    def setUpTestData(cls):
        cls.gm = User.objects.create_user("backfill-gm", is_staff=True)
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="backfill-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="Moorland", identifier="backfill-world", type="w"
        )
        cls.pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")
        cls.lineage = Lineage.objects.create(
            name_de="Mensch",
            template=Template.objects.create(
                name_de="Mensch",
                category=TemplateCategory.objects.create(name_de="Abstammung"),
            ),
        )
        cls.campaign = cls.create_campaign("Source")
        cls.campaign_plot = cls.campaign.get_or_create_plot()
        cls.pc = cls.create_character("Player", campaign=cls.campaign)

        cls.foe_type = foe_type = FoeType.objects.create(name_de="Tiere")
        cls.ferret = Foe.objects.create(
            name_de="Frettchen",
            name_en="Ferret",
            type=foe_type,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
            created_by=cls.gm,
        )
        cls.ferret.extensions.add(cls.world)
        FoeAction.objects.create(foe=cls.ferret, name_de="Beißen")
        cls.spider = Foe.objects.create(
            name_de="Spinne",
            type=foe_type,
            is_homebrew=True,
            homebrew_character=cls.pc,
        )
        cls.wolf = Foe.objects.create(name_de="Wolf", type=foe_type)

        campaign_element = PlotElement.objects.create(
            plot=cls.campaign_plot, name="Cellar"
        )
        campaign_element.foes.add(cls.ferret, cls.wolf)

        cls.master = cls.create_master("Inventur mit Leiche")
        cls.element = PlotElement.objects.create(plot=cls.master, name="Cellar")
        cls.element.foes.add(cls.ferret, cls.wolf)
        cls.npc = cls.create_character("Hermit", plot=cls.master)
        cls.element.npc.add(cls.npc)
        cls.npc.characterfoe_set.create(foe=cls.spider)
        table = make_table(cls.master, "Cellar")
        cls.token = make_token(table, "Ferret", foe=cls.ferret)

    @classmethod
    def create_campaign(cls, name):
        return Campaign.objects.create(
            name=name,
            created_by=cls.gm,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )

    @classmethod
    def create_character(cls, name, **fields):
        return Character.objects.create(
            name=name,
            created_by=cls.gm,
            lineage=cls.lineage,
            pronoun=cls.pronoun,
            currency_map=cls.currency,
            **fields,
        )

    @classmethod
    def create_master(cls, name, **fields):
        return Plot.objects.create(
            name=name,
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            homebrew_campaign=cls.campaign,
            created_by=cls.gm,
            **fields,
        )

    def run_backfill(self, masters=None):
        ids, log = backfill.masters_to_backfill(
            Plot, masters or {self.master.pk: "Inventur mit Leiche"}
        )
        copy_log, copies = backfill.copy_foes_into_lore(ids)
        return log + copy_log, copies

    def test_the_master_gets_lore_copies_and_links_them(self):
        _log, copies = self.run_backfill()

        mapping = copies[self.master.pk]
        self.assertEqual(set(mapping), {self.ferret, self.spider})
        ferret, spider = mapping[self.ferret], mapping[self.spider]
        self.assertEqual(
            list(self.master.lore()[Foe]), sorted([ferret, spider], key=lambda f: f.pk)
        )
        for original, copy in mapping.items():
            copy.refresh_from_db()
            self.assertEqual(copy.homebrew_plot, self.master)
            self.assertIsNone(copy.homebrew_campaign)
            self.assertIsNone(copy.homebrew_character)
            self.assertEqual(copy.copied_from_id, original.pk)
        self.assertEqual(ferret.name_en, "Ferret")
        self.assertEqual(list(ferret.extensions.all()), [self.world])
        self.assertEqual(
            list(ferret.foeaction_set.values_list("name_de", flat=True)), ["Beißen"]
        )
        self.assertEqual(set(self.element.foes.all()), {ferret, self.wolf})
        self.assertEqual(self.npc.characterfoe_set.get().foe, spider)
        token = TableObject.objects.get(pk=self.token.pk)
        self.assertEqual(linked_record(token), ferret)
        self.assertEqual(token.source["id"], str(ferret.pk))

    def test_it_runs_with_translations_deactivated_as_in_migrate(self):
        with translation.override(None):
            log, copies = self.run_backfill()

        self.assertEqual(len(copies[self.master.pk]), 2)
        self.assertIn("'Frettchen' ->", log[0])

    def test_the_campaign_plot_and_the_originals_stay_unchanged(self):
        self.run_backfill()

        self.ferret.refresh_from_db()
        self.spider.refresh_from_db()
        self.assertEqual(self.ferret.homebrew_campaign, self.campaign)
        self.assertIsNone(self.ferret.homebrew_plot)
        self.assertEqual(self.spider.homebrew_character, self.pc)
        self.assertEqual(self.ferret.foeaction_set.count(), 1)
        self.assertEqual(
            set(Foe.objects.filter(plotelement__plot=self.campaign_plot)),
            {self.ferret, self.wolf},
        )
        self.wolf.refresh_from_db()
        self.assertFalse(self.wolf.is_homebrew)

    def test_a_second_run_changes_nothing(self):
        self.run_backfill()
        foes = list(Foe.objects.order_by("pk").values())
        actions = FoeAction.objects.count()

        log, copies = self.run_backfill()

        self.assertEqual(copies, {})
        self.assertEqual(
            log, [f"Master {self.master.pk} 'Inventur mit Leiche': no foes to copy."]
        )
        self.assertEqual(list(Foe.objects.order_by("pk").values()), foes)
        self.assertEqual(FoeAction.objects.count(), actions)

    def test_existing_lore_of_another_master_is_not_copied(self):
        other = self.create_master("Other")
        lore = make_lore(
            Foe.objects.create(name_de="Moorgeist", type=self.foe_type), other
        )
        self.element.foes.add(lore)

        _log, copies = self.run_backfill()

        self.assertNotIn(lore, copies[self.master.pk])
        self.assertIn(lore, self.element.foes.all())

    def test_a_plot_with_another_name_is_skipped(self):
        log, copies = self.run_backfill({self.master.pk: "Bernstedt"})

        self.assertEqual(copies, {})
        self.assertEqual(
            log,
            [
                f"Plot {self.master.pk} is 'Inventur mit Leiche', not 'Bernstedt', "
                "skipped."
            ],
        )
        self.assertEqual(set(self.element.foes.all()), {self.ferret, self.wolf})

    def test_an_adopted_master_is_skipped(self):
        self.create_master(
            "Inventur mit Leiche",
            campaign=self.create_campaign("Adopter"),
            cloned_from=self.master,
        )

        log, copies = self.run_backfill()

        self.assertEqual(copies, {})
        self.assertEqual(
            log,
            [f"Master {self.master.pk} 'Inventur mit Leiche' has adopters, skipped."],
        )
        self.assertFalse(Foe.objects.filter(homebrew_plot=self.master).exists())

    def test_a_campaign_plot_is_skipped(self):
        log, copies = self.run_backfill(
            {self.campaign_plot.pk: self.campaign_plot.name}
        )

        self.assertEqual(copies, {})
        self.assertEqual(
            log, [f"Plot {self.campaign_plot.pk} is not a master, skipped."]
        )

    def test_a_missing_plot_is_skipped_quietly(self):
        missing = Plot.objects.order_by("-pk").first().pk + 1000

        self.assertEqual(
            backfill.masters_to_backfill(Plot, {missing: "Bernstedt"}), ([], [])
        )
