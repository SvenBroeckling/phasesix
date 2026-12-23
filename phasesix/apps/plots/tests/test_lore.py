from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.armory.models import CurrencyMap, Item, ItemType, ProtectionType
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.homebrew.models import make_lore
from apps.plots.lore import copy_homebrew, repoint
from apps.plots.models import Plot, PlotElement
from apps.potions.models import Recipe, RecipeCategory, RecipeDifficulty
from apps.rules.models import (
    Extension,
    Foe,
    FoeAction,
    FoeFeature,
    FoeProtection,
    FoeType,
    Lineage,
    Template,
    TemplateCategory,
)
from apps.table_phasesix import bridge
from apps.table_phasesix.tests.utils import linked_record, make_table, make_token
from apps.worlds.models import World


class PlotLoreTestCase(TestCase):
    """A master whose elements, NPC and table use its plot lore."""

    @classmethod
    def setUpTestData(cls):
        cls.gm = User.objects.create_user("lore-gm", is_staff=True)
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="lore-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="Moorland", identifier="lore-world", type="w"
        )
        # The generic world, which create_data offers everyone.
        World.objects.create(
            name_de="Generic",
            brand_name_de="Generic",
            slug="lore-generic",
            extension=cls.world,
            is_default=True,
            is_active=False,
        )
        cls.master = Plot.objects.create(
            name="Master",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.gm,
        )
        cls.element = PlotElement.objects.create(plot=cls.master, name="Act one")

        foe_type = FoeType.objects.create(name_de="Geister")
        cls.foe = make_lore(
            Foe.objects.create(
                name_de="Moorgeist",
                name_en="Bog ghost",
                type=foe_type,
                image="foe_images/bog-ghost.png",
                created_by=cls.gm,
            ),
            cls.master,
        )
        cls.foe.extensions.add(cls.world)
        cls.homebrew_action = make_lore(
            FoeAction.objects.create(
                foe=cls.foe, name_de="Heulen", effect_de="Erschreckt alle."
            ),
            cls.master,
        )
        cls.action = FoeAction.objects.create(foe=cls.foe, name_de="Schweben")
        cls.feature = make_lore(
            FoeFeature.objects.create(
                foe=cls.foe,
                name_de="Zerfällt im Licht",
                name_en="Fades in light",
                description_de="Verschwindet bei Tageslicht.",
                kind=FoeFeature.Kind.REACTION,
                ordering=3,
            ),
            cls.master,
        )
        cls.protection = make_lore(
            FoeProtection.objects.create(
                foe=cls.foe,
                protection_type=ProtectionType.objects.create(name_de="Geisterschutz"),
                value=3,
            ),
            cls.master,
        )
        cls.canon_foe = Foe.objects.create(name_de="Wolf", type=foe_type)
        cls.element.foes.add(cls.foe, cls.canon_foe)

        category = TemplateCategory.objects.create(name_de="Abstammung")
        cls.lineage = make_lore(
            Lineage.objects.create(name_de="Moorvolk", rules_de="Atmet nicht."),
            cls.master,
        )
        cls.template = make_lore(
            Template.objects.create(
                name_de="Moorblut", category=category, variant_of=cls.lineage
            ),
            cls.master,
        )
        cls.item = make_lore(
            Item.objects.create(
                name_de="Moorlaterne",
                rules_de="Zeigt Geister.",
                rules_en="Shows ghosts.",
                type=ItemType.objects.create(name_de="Werkzeug"),
                weight=1,
                price=1,
                created_by=cls.gm,
            ),
            cls.master,
        )
        cls.recipe = make_lore(
            Recipe.objects.create(
                name_de="Moortrank",
                category=RecipeCategory.objects.create(name_de="Tränke"),
                difficulty=RecipeDifficulty.objects.create(name_de="Leicht"),
                expected_amount=1,
            ),
            cls.master,
        )
        cls.recipe.recipeingredient_set.create(ingredient=cls.item, quantity=2)

        cls.pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")
        cls.npc = cls.create_npc("Hermit")
        cls.element.npc.add(cls.npc)
        cls.npc.characteritem_set.create(item=cls.item)
        cls.npc.characterfoe_set.create(foe=cls.foe)
        cls.npc.contact_set.create(name="Ferryman", occupation=cls.template)
        cls.npc.characterrecipe_set.create(recipe=cls.recipe)

        table = make_table(cls.master, "Moor")
        make_token(table, "Ghost", foe=cls.foe)
        make_token(table, "Wolf", foe=cls.canon_foe)

    @classmethod
    def create_npc(cls, name, **fields):
        return Character.objects.create(
            name=name,
            plot=cls.master,
            created_by=cls.gm,
            lineage=cls.lineage,
            pronoun=cls.pronoun,
            currency_map=cls.currency,
            **fields,
        )

    def create_campaign(self, name="Adopter", with_plot=True):
        campaign = Campaign.objects.create(
            name=name,
            created_by=self.gm,
            world_extension=self.world,
            epoch_extension=self.epoch,
            currency_map=self.currency,
        )
        if with_plot:
            campaign.get_or_create_plot()
        return campaign

    def adopt(self, campaign):
        self.client.force_login(self.gm)
        url = reverse(
            "campaigns:xhr_assign_plot",
            kwargs={"pk": campaign.pk, "plot_pk": self.master.pk},
        )
        response = self.client.post(f"{url}?scope=switch")
        self.assertEqual(response.status_code, 200, response.content)
        campaign.refresh_from_db()
        return campaign.plot

    def master_lore(self):
        return [obj for queryset in self.master.lore().values() for obj in queryset]

    def assert_links_only_copies(self, campaign, plot):
        """Nothing of the campaign links master lore; its own copies instead."""
        npc = plot.plot_npc_set.get()
        foe = Foe.objects.get(homebrew_campaign=campaign)
        lineage = Lineage.objects.get(homebrew_campaign=campaign)
        template = Template.objects.get(homebrew_campaign=campaign)
        item = Item.objects.get(homebrew_campaign=campaign)
        recipe = Recipe.objects.get(homebrew_campaign=campaign)

        self.assertCountEqual(
            Foe.objects.filter(plotelement__plot=plot), [foe, self.canon_foe]
        )
        self.assertEqual(npc.lineage, lineage)
        self.assertEqual(
            list(npc.characteritem_set.values_list("item", flat=True)), [item.pk]
        )
        self.assertEqual(
            list(npc.characterfoe_set.values_list("foe", flat=True)), [foe.pk]
        )
        self.assertEqual(npc.contact_set.get().occupation, template)
        self.assertEqual(npc.characterrecipe_set.get().recipe, recipe)
        tokens = bridge.tables_of(campaign).get().tableobject_set
        self.assertEqual(linked_record(tokens.get(name="Ghost")), foe)
        self.assertEqual(tokens.get(name="Ghost").source["id"], str(foe.pk))
        self.assertEqual(linked_record(tokens.get(name="Wolf")), self.canon_foe)


class AdoptLoreTests(PlotLoreTestCase):
    def test_adopting_gives_every_campaign_its_own_copies(self):
        campaign = self.create_campaign()

        plot = self.adopt(campaign)

        self.assert_links_only_copies(campaign, plot)
        for model in (
            Foe,
            FoeAction,
            FoeFeature,
            FoeProtection,
            Lineage,
            Template,
            Item,
            Recipe,
        ):
            copy = model.objects.get(homebrew_campaign=campaign)
            self.assertTrue(copy.is_homebrew)
            self.assertIsNone(copy.homebrew_plot)
            self.assertIsNone(copy.homebrew_character)
            # The copies are the game master's secret until they show them.
            self.assertFalse(copy.visible_to_players)
            self.assertTrue(copy.copied_from.visible_to_players)
        # The master keeps its lore and its links.
        self.assertEqual(len(self.master_lore()), 8)
        self.assertEqual(self.npc.lineage, self.lineage)
        self.assertCountEqual(
            Foe.objects.filter(plotelement__plot=self.master),
            [self.foe, self.canon_foe],
        )

        # The copies keep texts, images, links and child rows.
        foe = Foe.objects.get(homebrew_campaign=campaign)
        self.assertEqual((foe.name_de, foe.name_en), ("Moorgeist", "Bog ghost"))
        self.assertEqual(foe.image.name, "foe_images/bog-ghost.png")
        self.assertNotEqual(foe.slug, self.foe.slug)
        self.assertEqual(list(foe.extensions.all()), [self.world])
        actions = {action.name_de: action for action in foe.foeaction_set.all()}
        self.assertEqual(set(actions), {"Heulen", "Schweben"})
        self.assertEqual(actions["Heulen"].effect_de, "Erschreckt alle.")
        self.assertTrue(actions["Heulen"].is_homebrew)
        self.assertEqual(actions["Heulen"].homebrew_campaign, campaign)
        self.assertIsNone(actions["Heulen"].homebrew_plot)
        self.assertFalse(actions["Schweben"].is_homebrew)
        feature = foe.foefeature_set.get()
        self.assertEqual(
            (
                feature.name_de,
                feature.name_en,
                feature.description_de,
                feature.kind,
                feature.ordering,
                feature.copied_from,
            ),
            (
                "Zerfällt im Licht",
                "Fades in light",
                "Verschwindet bei Tageslicht.",
                "reaction",
                3,
                self.feature,
            ),
        )
        self.assertEqual(self.foe.foefeature_set.get(), self.feature)
        protection = foe.foeprotection_set.get()
        self.assertEqual(
            (protection.protection_type, protection.value, protection.copied_from),
            (self.protection.protection_type, 3, self.protection),
        )
        # Links between lore objects point at the copies.
        template = Template.objects.get(homebrew_campaign=campaign)
        lineage = Lineage.objects.get(homebrew_campaign=campaign)
        self.assertEqual(template.variant_of, lineage)
        self.assertEqual(lineage.rules_de, "Atmet nicht.")
        item = Item.objects.get(homebrew_campaign=campaign)
        self.assertEqual(
            (item.rules_de, item.rules_en), ("Zeigt Geister.", "Shows ghosts.")
        )
        recipe = Recipe.objects.get(homebrew_campaign=campaign)
        self.assertEqual(recipe.recipeingredient_set.get().ingredient, item)
        # Lore child rows are not copied twice.
        self.assertEqual(
            FoeAction.objects.filter(homebrew_campaign=campaign).count(), 1
        )
        self.assertEqual(self.foe.foeaction_set.count(), 2)

        # Campaign plots copied further copy no lore.
        plot.clone(campaign=self.create_campaign("Copy", with_plot=False))
        self.assertEqual(Foe.objects.filter(is_homebrew=True).count(), 2)

        # Every adopter gets its own copies.
        second = self.create_campaign("Second")
        self.adopt(second)
        second_foe = Foe.objects.get(homebrew_campaign=second)
        self.assertNotEqual(foe, second_foe)
        self.assertEqual(Foe.objects.lore(self.master).get(), self.foe)

        # Changing the copies leaves the master alone.
        second_foe.name_de = "Sumpfgeist"
        second_foe.save()
        second_foe.foeaction_set.all().delete()
        Lineage.objects.get(homebrew_campaign=second).delete()
        self.foe.refresh_from_db()
        self.assertEqual(self.foe.name_de, "Moorgeist")
        self.assertEqual(self.foe.foeaction_set.count(), 2)
        self.assertTrue(Character.objects.filter(pk=self.npc.pk).exists())

        # Deleting the master keeps the adopters' plots.
        npc = plot.plot_npc_set.get()
        self.master.delete_with_content()
        npc.refresh_from_db()
        self.assertEqual(npc.lineage.homebrew_campaign, campaign)
        self.assertEqual(npc.characteritem_set.count(), 1)
        self.assertEqual(npc.characterfoe_set.count(), 1)
        self.assertEqual(Foe.objects.filter(plotelement__plot=plot).count(), 2)
        self.assertIsNotNone(
            linked_record(
                bridge.tables_of(campaign).get().tableobject_set.get(name="Ghost")
            )
        )

    def test_a_new_campaign_from_the_master_gets_its_own_copies(self):
        self.client.force_login(self.gm)
        url = reverse(
            "campaigns:create_data",
            kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
        )

        response = self.client.post(
            f"{url}?plot_pk={self.master.pk}",
            {
                "name": "From master",
                "currency_map": self.currency.pk,
                "starting_template_points": 50,
            },
        )

        self.assertEqual(response.status_code, 302)
        campaign = Campaign.objects.get(name="From master")
        self.assert_links_only_copies(campaign, campaign.plot)


class CopyHomebrewTests(PlotLoreTestCase):
    def test_machinery_installed_on_an_npcs_vehicle_counts_as_used_inside(self):
        from apps.plots.lore import used_elsewhere
        from apps.vehicles.models import (
            Vehicle,
            VehicleMachinery,
            VehicleMount,
            VehicleType,
        )

        vehicle = Vehicle.objects.create(
            name_de="Moorkutsche",
            type=VehicleType.objects.create(name_de="Kutsche"),
        )
        mount = VehicleMount.objects.create(vehicle=vehicle, kind="weapon")
        gun = VehicleMachinery.objects.create(name_de="Bolzenwerfer")
        self.npc.charactervehicle_set.create(vehicle=vehicle).install(mount, gun)

        self.assertFalse(used_elsewhere(gun, [], [self.master.pk]))
        # A character of no plot or campaign of these: used elsewhere.
        drifter = Character.objects.create(
            name="Drifter",
            created_by=self.gm,
            lineage=self.lineage,
            pronoun=self.pronoun,
            currency_map=self.currency,
        )
        drifter.charactervehicle_set.create(vehicle=vehicle).install(mount, gun)
        self.assertTrue(used_elsewhere(gun, [], [self.master.pk]))

    def test_a_lineage_and_its_variants_stay_together(self):
        """No scene or NPC names the second variant."""
        from apps.plots.lore import used_elsewhere

        lineage = Lineage.objects.create(
            name_de="Echsen", is_homebrew=True, homebrew_campaign=self.create_campaign()
        )
        for name, brewed in (("Natter", True), ("Viper", True), ("Fremd", False)):
            Template.objects.create(
                name_de=name,
                category=self.template.category,
                is_homebrew=brewed,
                variant_of=lineage,
                image=f"template_images/{name}.png",
                image_copyright="Painter",
            )
        natter = Template.objects.get(name_de="Natter")
        natter.world_images.create(
            world=self.world, image="template_images/w.png", image_copyright="Weaver"
        )
        mapping = copy_homebrew([natter, lineage], plot=self.master)
        self.assertEqual(
            {
                (t.name_de, t.homebrew_plot, t.image.name, t.image_copyright)
                for t in mapping[lineage].variants.all()
            },
            {
                (name, self.master, f"template_images/{name}.png", "Painter")
                for name in ("Natter", "Viper")
            },
        )
        self.assertEqual(lineage.variants.count(), 3)
        row = mapping[natter].world_images.get()
        self.assertEqual(
            (row.world, row.image.name, row.image_copyright),
            (self.world, "template_images/w.png", "Weaver"),
        )
        self.assertEqual(natter.world_images.count(), 1)

        self.assertTrue(used_elsewhere(natter, [], []))
        self.assertFalse(used_elsewhere(natter, [], [], [lineage]))

    def test_a_lore_vehicle_comes_with_its_rows_and_the_npcs_installation(self):
        from apps.vehicles.models import (
            Vehicle,
            VehicleMachinery,
            VehicleMount,
            VehicleType,
        )

        vehicle = make_lore(
            Vehicle.objects.create(
                name_de="Moorkutsche",
                type=VehicleType.objects.create(name_de="Kutsche"),
            ),
            self.master,
        )
        vehicle.vehicleprotection_set.create(
            protection_type=ProtectionType.objects.first()
            or ProtectionType.objects.create(name_de="Normal"),
            value=1,
        )
        vehicle.vehiclestation_set.create(kind="steering")
        mounts = [
            VehicleMount.objects.create(vehicle=vehicle, kind="weapon", ordering=n)
            for n in (1, 2)
        ]
        gun = make_lore(
            VehicleMachinery.objects.create(name_de="Bolzenwerfer"), self.master
        )
        owned = self.npc.charactervehicle_set.create(vehicle=vehicle)
        owned.install(mounts[1], gun)

        campaign = self.create_campaign()
        mapping = copy_homebrew([vehicle, gun], campaign=campaign)
        repoint(mapping, npcs=[self.npc.pk])

        copy = mapping[vehicle]
        self.assertEqual(copy.homebrew_campaign, campaign)
        self.assertEqual(
            (
                copy.vehicleprotection_set.count(),
                copy.vehiclestation_set.count(),
                copy.vehiclemount_set.count(),
            ),
            (1, 1, 2),
        )
        owned.refresh_from_db()
        installed = owned.charactervehiclemachinery_set.get()
        self.assertEqual(owned.vehicle, copy)
        self.assertEqual(installed.machinery, mapping[gun])
        # The mount at the same place of the copy (the second).
        self.assertEqual(installed.mount, list(copy.vehiclemount_set.all())[1])

    def test_copies_go_to_exactly_one_owner(self):
        campaign = self.create_campaign()

        with self.assertRaises(ValueError):
            copy_homebrew([self.item])
        with self.assertRaises(ValueError):
            copy_homebrew([self.item], campaign=campaign, plot=self.master)

        # Lore copies need a master, not a campaign plot.
        brewed = Item.objects.create(
            name_de="Seil",
            type=self.item.type,
            weight=1,
            price=1,
            is_homebrew=True,
            homebrew_campaign=campaign,
        )
        other_master = Plot.objects.create(
            name="Other master",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            created_by=self.gm,
        )
        with self.assertRaises(ValidationError):
            copy_homebrew([brewed], plot=campaign.plot)
        copy = copy_homebrew([brewed], plot=other_master)[brewed]
        self.assertEqual(copy.homebrew_plot, other_master)
        self.assertIsNone(copy.homebrew_campaign)
        brewed.refresh_from_db()
        self.assertIsNotNone(brewed.homebrew_campaign)

    def test_repointing_npcs_takes_the_same_queries_for_more_npcs(self):
        campaign = self.create_campaign()
        mapping = copy_homebrew(self.master_lore(), campaign=campaign)
        others = [self.create_npc(f"Drifter {n}") for n in range(3)]

        def queries(npcs):
            with CaptureQueriesContext(connection) as context:
                repoint(mapping, npcs=[npc.pk for npc in npcs])
            return len(context.captured_queries)

        self.assertEqual(queries([self.npc]), queries(others))
        for npc in others:
            npc.refresh_from_db()
            self.assertEqual(npc.lineage, mapping[self.lineage])
