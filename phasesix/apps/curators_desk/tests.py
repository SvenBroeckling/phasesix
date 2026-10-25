import base64
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from phasesix.ai import parse_json_object


class CuratorsDeskAccessTests(TestCase):
    STAFF_ONLY_URLS = (
        "roll_statistics",
        "template_statistics",
        "templates_by_id",
        "translation_status",
        "review_homebrew",
    )

    def setUp(self):
        self.client.force_login(User.objects.create_user("player"))

    def test_dashboard_requires_staff(self):
        response = self.client.get(reverse("curators_desk:dashboard"))

        self.assertEqual(response.status_code, 302)

    def test_every_curators_desk_page_requires_staff(self):
        for name in self.STAFF_ONLY_URLS:
            with self.subTest(name=name):
                response = self.client.get(reverse(f"curators_desk:{name}"))

                self.assertEqual(response.status_code, 302)

    def test_staff_can_open_every_curators_desk_page(self):
        self.client.force_login(User.objects.create_user("curator", is_staff=True))

        for name in self.STAFF_ONLY_URLS:
            with self.subTest(name=name):
                response = self.client.get(reverse(f"curators_desk:{name}"))

                self.assertEqual(response.status_code, 200)


class RollStatisticsViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import WeaponType
        from apps.campaigns.models import Roll
        from apps.rules.models import Attribute, Skill

        cls.curator = User.objects.create_user("curator", is_staff=True)
        cls.strength = Attribute.objects.create(
            name_de="Stärke", name_en="Strength", identifier="str", kind="phy"
        )
        cls.mind = Attribute.objects.create(
            name_de="Geist", name_en="Mind", identifier="mind", kind="per"
        )
        cls.charm = Attribute.objects.create(
            name_de="Charme", name_en="Charm", identifier="cha", kind="per"
        )
        Skill.objects.create(
            name_de="Klettern",
            name_en="Climbing",
            kind="p",
            reference_attribute_1=cls.strength,
            reference_attribute_2=cls.mind,
        )
        cls.weapon_type = WeaponType.objects.create(name_de="Klingen")
        # Same name in both languages: its rolls count once.
        cls.create_weapon("Dolch", "Dolch")
        cls.create_weapon("Kurzschwert", "Short Sword")
        cls.create_weapon("Keule", None)

        headers = (
            ["Stärke"] * 2
            + ["Strength"]
            + ["Mind"]
            + ["Klettern"] * 4
            + ["Dolch"] * 2
            + ["Short Sword"] * 3
            + ["Keule"]
            + ["Unbekannt", "", None]
        )
        for header in headers:
            Roll.objects.create(header=header, results_csv="5,3")

    @classmethod
    def create_weapon(cls, name_de, name_en):
        from apps.armory.models import Weapon

        return Weapon.objects.create(
            name_de=name_de, name_en=name_en, type=cls.weapon_type, weight=1, price=1
        )

    def setUp(self):
        self.client.force_login(self.curator)

    def get_categories(self):
        response = self.client.get(reverse("curators_desk:roll_statistics"))
        self.assertEqual(response.status_code, 200)
        # Attributes, skills, weapons, spells
        return response, response.context["object_list"]

    def test_counts_rolls_under_the_german_and_english_name(self):
        _response, (attributes, skills, weapons, _spells) = self.get_categories()

        self.assertEqual(
            [(e["rank"], e["object"], e["roll_count"]) for e in attributes["top"]],
            [(1, self.strength, 3), (2, self.mind, 1)],
        )
        self.assertEqual(attributes["unrolled"], [self.charm])
        self.assertEqual(attributes["roll_total"], 4)
        self.assertEqual(attributes["rolled_count"], 2)
        self.assertEqual(attributes["object_count"], 3)
        self.assertEqual(attributes["max_count"], 3)
        self.assertEqual(skills["roll_total"], 4)
        self.assertEqual(
            [(str(e["object"]), e["roll_count"]) for e in weapons["top"]],
            [("Kurzschwert", 3), ("Dolch", 2), ("Keule", 1)],
        )

    def test_folds_entries_beyond_the_top_ranks(self):
        from apps.curators_desk.views import RollStatisticsView

        with patch.object(RollStatisticsView, "top_count", 2):
            response, (_attributes, _skills, weapons, _spells) = self.get_categories()

        self.assertEqual(
            [str(e["object"]) for e in weapons["top"]], ["Kurzschwert", "Dolch"]
        )
        self.assertEqual(
            [(e["rank"], str(e["object"])) for e in weapons["more"]], [(3, "Keule")]
        )
        self.assertContains(response, "Show 1 more rolled entry")

    def test_renders_ranked_panels_with_relative_bars(self):
        response, _categories = self.get_categories()

        self.assertContains(response, 'class="roll-stats-panel', count=4)
        self.assertContains(
            response,
            '<meter class="roll-stats-meter" min="0" max="4" value="4" aria-hidden="true">',
            count=1,
        )
        self.assertContains(response, "1 entry never rolled")
        self.assertContains(response, "<li>Charme</li>", html=True)
        # No spells exist, so that panel says so instead of listing anything.
        self.assertContains(response, "Nothing rolled yet.", count=1)
        self.assertNotContains(response, "style=")

    def test_query_count_does_not_grow_with_the_number_of_entries(self):
        url = reverse("curators_desk:roll_statistics")
        # Session, user, four categories and one grouped roll count.
        with self.assertNumQueries(7):
            self.client.get(url)

        for index in range(10):
            self.create_weapon(f"Speer {index}", f"Spear {index}")

        with self.assertNumQueries(7):
            response = self.client.get(url)
        self.assertEqual(response.context["object_list"][2]["object_count"], 13)

    def test_requires_staff(self):
        self.client.force_login(User.objects.create_user("player"))

        response = self.client.get(reverse("curators_desk:roll_statistics"))

        self.assertEqual(response.status_code, 302)


@override_settings(OPENAI_API_KEY="test-key")
class HomebrewAIViewTests(TestCase):
    def setUp(self):
        from apps.armory.models import Item, ItemType

        self.client.force_login(User.objects.create_user("curator", is_staff=True))
        # The English requests below leave English active in this thread
        # (LocaleMiddleware does not reset it), so restore the default afterwards.
        self.addCleanup(translation.deactivate)
        self.item = Item.objects.create(
            name_de="Seil",
            type=ItemType.objects.create(name_de="Gear"),
            weight=1,
            price=1,
            is_homebrew=True,
        )
        self.prefix = f"Item-{self.item.pk}"

    def post(self, url_name, data):
        return self.client.post(
            reverse(f"curators_desk:{url_name}"),
            {"model_name": "Item", "object_id": self.item.pk, **data},
            headers={"accept-language": "en"},
        )

    def test_translation_fills_english_fields(self):
        with patch("phasesix.ai.OpenAI") as openai:
            openai.return_value.responses.create.return_value = SimpleNamespace(
                output_text='Here you go: {"name_de": "Rope"}'
            )
            response = self.post(
                "translate_homebrew", {f"{self.prefix}-name_de": "Seil"}
            )

        self.assertContains(response, 'value="Rope"')
        self.assertIn(
            "Seil", openai.return_value.responses.create.call_args.kwargs["input"]
        )

    def test_failed_translation_shows_form_error(self):
        with (
            patch("phasesix.ai.OpenAI") as openai,
            self.assertLogs("apps.curators_desk.views", level="ERROR") as logs,
        ):
            openai.return_value.responses.create.return_value = SimpleNamespace(
                output_text="no json"
            )
            response = self.post(
                "translate_homebrew", {f"{self.prefix}-name_de": "Seil"}
            )

        self.assertContains(response, "Translation failed")
        self.assertIn("OpenAI translate failed", logs.output[0])

    def test_generated_image_is_saved_on_the_object(self):
        png = b"\x89PNG\r\n\x1a\ngenerated"
        with patch("phasesix.ai.OpenAI") as openai:
            openai.return_value.images.generate.return_value = SimpleNamespace(
                data=[SimpleNamespace(b64_json=base64.b64encode(png).decode())]
            )
            self.post("generate_homebrew_image", {f"{self.prefix}-name_en": "Rope"})

        self.item.refresh_from_db()
        with self.item.image.open("rb") as image:
            self.assertEqual(image.read(), png)


class ParseJsonObjectTests(SimpleTestCase):
    def test_extracts_object_from_surrounding_text(self):
        self.assertEqual(parse_json_object('Sure! {"a": 1} Done.'), {"a": 1})

    def test_strict_mode_rejects_trailing_commas(self):
        with self.assertRaises(ValueError):
            parse_json_object('{"a": [1, 2,],}')

    def test_tolerant_mode_unwraps_fences_and_trailing_commas(self):
        text = 'Result:\n```json\n{"a": [1, 2,],}\n```'

        self.assertEqual(parse_json_object(text, tolerant=True), {"a": [1, 2]})

    def test_text_without_object_is_invalid(self):
        with self.assertRaises(ValueError):
            parse_json_object("nothing here", tolerant=True)


class MasterPlotCuratorsDeskTests(TestCase):
    """Staff list and edit master plots on the curators desk, outside any campaign."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.plots.models import Handout, Location, Plot, PlotElement
        from apps.rules.models import Extension, Lineage

        cls.curator = User.objects.create_user("master-curator", is_staff=True)
        cls.other_curator = User.objects.create_user("other-curator", is_staff=True)
        cls.player = User.objects.create_user("master-player")
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="master-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="master-world", type="w"
        )
        cls.other_world = Extension.objects.create(
            name_de="Other world", identifier="master-other-world", type="w"
        )
        currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign_fields = {
            "world_extension": cls.world,
            "epoch_extension": cls.epoch,
            "currency_map": currency,
        }
        cls.campaign = Campaign.objects.create(
            name="Source campaign", created_by=cls.curator, **cls.campaign_fields
        )
        cls.plot = Plot.objects.create(
            name="Haunted manor",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.curator,
            campaign=cls.campaign,
        )
        element = PlotElement.objects.create(plot=cls.plot, name="Arrival")
        element.handouts.add(Handout.objects.create(name="Letter", description="."))
        element.locations.add(Location.objects.create(name="Hall", description="."))
        npc = Character.objects.create(
            name="Butler",
            created_by=cls.curator,
            plot=cls.plot,
            pronoun=Pronoun.objects.create(nominative_de="they", dative_de="them"),
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=currency,
        )
        element.npc.add(npc)
        cls.Plot = Plot

    def setUp(self):
        self.master = self.plot.make_master(self.curator, name="Manor master")
        self.master_element = self.master.plotelement_set.get()
        self.client.force_login(self.curator)

    def master_urls(self):
        location = self.master_element.locations.get()
        npc = self.master_element.npc.get()
        return [
            ("curators_desk:master_plots", {}),
            ("curators_desk:master_plot", {"pk": self.master.pk}),
            ("curators_desk:delete_master_plot", {"pk": self.master.pk}),
            ("plots:xhr_master_plot_view", {"plot_pk": self.master.pk}),
            ("plots:xhr_master_plot_register", {"plot_pk": self.master.pk}),
            (
                "plots:xhr_master_plot_element",
                {"plot_pk": self.master.pk, "pk": self.master_element.pk},
            ),
            (
                "plots:xhr_master_plot_sidebar",
                {"plot_pk": self.master.pk, "kind": "location", "pk": location.pk},
            ),
            (
                "plots:xhr_master_plot_sidebar",
                {"plot_pk": self.master.pk, "kind": "npc", "pk": npc.pk},
            ),
        ]

    def master_field_urls(self):
        """The inline field endpoints of a master and its parts, with a POST each."""
        return [
            (
                "plots:inline_plot_field",
                {"pk": self.master.pk},
                {"field": "world_extension", "value": self.other_world.pk},
            ),
            (
                "plots:inline_plot_element_field",
                {"pk": self.master_element.pk},
                {"field": "gm_notes", "value": "Fog"},
            ),
        ]

    def test_staff_open_every_master_url(self):
        for name, kwargs in self.master_urls():
            with self.subTest(name=name, kwargs=kwargs):
                response = self.client.get(reverse(name, kwargs=kwargs))

                self.assertEqual(response.status_code, 200)

    def test_master_npc_sidebar_embeds_the_panel_for_curators(self):
        npc = self.master_element.npc.get()
        response = self.client.get(
            reverse(
                "plots:xhr_master_plot_sidebar",
                kwargs={"plot_pk": self.master.pk, "kind": "npc", "pk": npc.pk},
            )
        )
        panel_url = reverse("table:character_panel", kwargs={"pk": npc.pk})

        self.assertTrue(response.context["show_game_values"])
        # No campaign socket on the curators desk: the panel shows its own rolls.
        self.assertContains(response, f'src="{panel_url}?toasts=1"')
        panel = self.client.get(f"{panel_url}?toasts=1")
        self.assertEqual(panel.status_code, 200)
        self.assertNotContains(panel, "data-embedded")
        for fragment in ("status", "character", "combat", "gear", "notes"):
            with self.subTest(fragment=fragment):
                url = reverse(
                    "characters:xhr_detail_fragment",
                    kwargs={"pk": npc.pk, "fragment_template": fragment},
                )
                self.assertContains(panel, f'hx-get="{url}"')
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_non_staff_are_turned_away_from_every_master_url(self):
        self.client.force_login(self.player)

        for name, kwargs in self.master_urls():
            with self.subTest(name=name, kwargs=kwargs):
                url = reverse(name, kwargs=kwargs)

                self.assertIn(self.client.get(url).status_code, (302, 403))
                self.assertIn(self.client.post(url).status_code, (302, 403))
        for name, kwargs, data in self.master_field_urls():
            with self.subTest(name=name):
                url = reverse(name, kwargs=kwargs)

                self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertTrue(self.Plot.objects.filter(pk=self.master.pk).exists())
        self.master.refresh_from_db()
        self.assertEqual(self.master.world_extension, self.world)

    def test_staff_save_every_master_field_url(self):
        for name, kwargs, data in self.master_field_urls():
            with self.subTest(name=name):
                response = self.client.post(reverse(name, kwargs=kwargs), data)

                self.assertEqual(response.status_code, 200)

    def test_master_urls_do_not_open_campaign_plots(self):
        for name in ("curators_desk:master_plot", "plots:xhr_master_plot_view"):
            key = "pk" if name.startswith("curators") else "plot_pk"
            with self.subTest(name=name):
                url = reverse(name, kwargs={key: self.plot.pk})

                self.assertEqual(self.client.get(url).status_code, 404)

    def test_tab_lists_masters_with_their_source_and_adoptions(self):
        from apps.campaigns.models import Campaign

        adopter = Campaign.objects.create(
            name="Adopter", created_by=self.player, **self.campaign_fields
        )
        self.master.clone(campaign=adopter, owner=self.player)

        response = self.client.get(
            reverse("curators_desk:master_plots"), HTTP_ACCEPT_LANGUAGE="en"
        )

        self.assertContains(response, "Manor master")
        self.assertContains(response, "Source campaign")
        self.assertContains(response, "Published")
        self.assertContains(response, "Adopted once")
        self.assertContains(
            response,
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk}),
        )
        self.assertNotContains(
            response, reverse("curators_desk:master_plot", kwargs={"pk": self.plot.pk})
        )

    def test_tab_links_the_master_table(self):
        from apps.table.models import Table

        table = Table.objects.create(plot=self.master, name="Manor table")

        response = self.client.get(reverse("curators_desk:master_plots"))

        self.assertContains(response, reverse("table:detail", kwargs={"pk": table.pk}))
        self.assertNotContains(
            response,
            reverse("table:create_master_table", kwargs={"pk": self.master.pk}),
        )

    def test_master_without_a_table_offers_to_create_one(self):
        response = self.client.get(
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk})
        )

        self.assertContains(
            response,
            reverse("table:create_master_table", kwargs={"pk": self.master.pk}),
        )

    def test_editor_shows_the_master_without_campaign_controls(self):
        response = self.client.get(
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertContains(response, "Arrival")
        self.assertContains(response, "Butler")
        # Details are edited in place, not in a details form.
        self.assertNotContains(response, "spine-drawer-form")
        self.assertContains(
            response,
            reverse("plots:inline_plot_field", kwargs={"pk": self.master.pk}),
        )
        self.assertContains(
            response,
            reverse("plots:xhr_master_plot_view", kwargs={"plot_pk": self.master.pk}),
        )
        self.assertNotContains(response, "Player preview")
        self.assertNotContains(response, "Master this plot")
        self.assertNotContains(response, "Remove plot")

    def test_editing_a_master_element_leaves_the_campaign_plot_alone(self):
        response = self.client.post(
            reverse(
                "plots:inline_plot_element_field", kwargs={"pk": self.master_element.pk}
            ),
            {"field": "name", "value": "Arrival at night"},
        )

        self.assertEqual(response.status_code, 200)
        self.master_element.refresh_from_db()
        self.assertEqual(self.master_element.name, "Arrival at night")
        self.assertEqual(self.plot.plotelement_set.get().name, "Arrival")

    def test_editing_the_campaign_plot_leaves_the_master_alone(self):
        element = self.plot.plotelement_set.get()

        response = self.client.post(
            reverse("plots:inline_plot_element_field", kwargs={"pk": element.pk}),
            {"field": "name", "value": "Changed in campaign"},
        )

        self.assertEqual(response.status_code, 200)

        self.master_element.refresh_from_db()
        self.assertEqual(self.master_element.name, "Arrival")

    def test_staff_add_parts_and_links_to_a_master(self):
        from apps.rules.models import Foe, FoeType

        foe = Foe.objects.create(
            name_de="Ghost", type=FoeType.objects.create(name_en="Spirits")
        )
        self.client.post(
            reverse(
                "plots:quick_create_plot_element", kwargs={"plot_pk": self.master.pk}
            )
        )
        self.client.post(
            reverse(
                "plots:assign_plot_foe",
                kwargs={"pk": self.master_element.pk, "foe_pk": foe.pk},
            )
        )
        response = self.client.post(
            reverse(
                "plots:create_handout",
                kwargs={"plot_element_pk": self.master_element.pk},
            ),
            {"name": "Map", "description": "Old map"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.master.plotelement_set.count(), 2)
        self.assertEqual(self.master_element.foes.get(), foe)
        self.assertCountEqual(
            self.master_element.handouts.values_list("name", flat=True),
            ["Letter", "Map"],
        )
        self.assertEqual(self.plot.plotelement_set.get().handouts.count(), 1)

    def test_other_staff_manage_the_npcs_of_a_master(self):
        npc = self.master_element.npc.get()
        self.client.force_login(self.other_curator)

        response = self.client.post(
            reverse(
                "plots:update_plot_npc",
                kwargs={"plot_element_pk": self.master_element.pk, "pk": npc.pk},
            ),
            {"name": "Old butler", "description": "Grim"},
        )

        self.assertEqual(response.status_code, 302)
        npc.refresh_from_db()
        self.assertEqual(npc.name, "Old butler")
        self.assertTrue(npc.may_edit(self.other_curator))
        self.assertFalse(npc.may_edit(self.player))
        self.assertEqual(self.plot.plotelement_set.get().npc.get().name, "Butler")

    def test_world_field_moves_the_master_to_another_world(self):
        response = self.client.post(
            reverse("plots:inline_plot_field", kwargs={"pk": self.master.pk}),
            {"field": "world_extension", "value": self.other_world.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.master.refresh_from_db()
        self.assertEqual(self.master.world_extension, self.other_world)
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.world_extension, self.world)

    def test_publish_toggle_controls_who_can_adopt_the_master(self):
        from apps.campaigns.models import Campaign

        empty = Campaign.objects.create(
            name="Empty", created_by=self.player, **self.campaign_fields
        )
        toggle = reverse("plots:toggle_master_published", kwargs={"pk": self.master.pk})
        dramaturgy = reverse(
            "campaigns:xhr_campaign_fragment",
            kwargs={"pk": empty.pk, "fragment_template": "dramaturgy"},
        )

        self.client.post(toggle)
        self.assertNotIn(self.master, self.Plot.objects.available_to(self.player))
        self.client.force_login(self.player)
        self.assertNotContains(self.client.get(dramaturgy), "Manor master")

        self.client.force_login(self.curator)
        self.client.post(toggle)
        self.assertIn(self.master, self.Plot.objects.available_to(self.player))
        self.client.force_login(self.player)
        self.assertContains(self.client.get(dramaturgy), "Manor master")

    def test_delete_removes_the_master_but_not_adopted_copies(self):
        from apps.campaigns.models import Campaign

        adopter = Campaign.objects.create(
            name="Adopter", created_by=self.player, **self.campaign_fields
        )
        copy = self.master.clone(campaign=adopter, owner=self.player)
        url = reverse("curators_desk:delete_master_plot", kwargs={"pk": self.master.pk})

        modal = self.client.get(url, HTTP_ACCEPT_LANGUAGE="en")
        response = self.client.post(url)

        self.assertContains(modal, "The campaign that adopted it keeps its copy.")
        self.assertRedirects(
            response,
            reverse("curators_desk:dashboard") + "#master-plots",
            fetch_redirect_response=False,
        )
        self.assertFalse(self.Plot.objects.filter(pk=self.master.pk).exists())
        copy.refresh_from_db()
        self.assertEqual(copy.plotelement_set.get().npc.get().name, "Butler")
        self.assertTrue(self.Plot.objects.filter(pk=self.plot.pk).exists())

    def test_campaign_plot_view_keeps_its_campaign_controls(self):
        location = self.plot.plotelement_set.get().locations.get()

        response = self.client.get(
            reverse(
                "plots:xhr_campaign_plot_view",
                kwargs={"campaign_pk": self.campaign.pk, "plot_pk": self.plot.pk},
            ),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertContains(response, "Player preview")
        self.assertContains(response, "Master this plot")
        self.assertContains(
            response,
            reverse("campaigns:xhr_remove_plot_modal", kwargs={"pk": self.campaign.pk}),
        )
        self.assertContains(
            response,
            reverse(
                "campaigns:xhr_location_sidebar",
                kwargs={"campaign_pk": self.campaign.pk, "pk": location.pk},
            ),
        )
        self.assertNotContains(response, "xhr_master_plot")


class TranslationStatusViewTests(TestCase):
    URL = "curators_desk:translation_status"

    @classmethod
    def setUpTestData(cls):
        from apps.rules.models import Attribute

        cls.curator = User.objects.create_user("curator", is_staff=True)

        def attribute(identifier, name_de, name_en, **descriptions):
            return Attribute.objects.create(
                identifier=identifier,
                kind="per",
                name_de=name_de,
                name_en=name_en,
                **descriptions,
            )

        cls.translated = attribute("str", "Stärke", "Strength")
        cls.missing_en = attribute("mind", "Geist", "")
        cls.missing_de = attribute("cha", "", "Charm")
        cls.short_en = attribute(
            "dex",
            "Geschick",
            "Dexterity",
            description_de="Wie flink und genau die Hände arbeiten.",
            description_en="Hands.",
        )
        # Exactly half as long is not suspicious yet.
        cls.half_en = attribute(
            "per",
            "Wahrnehmung",
            "Perception",
            description_de="abcdefghij",
            description_en="abcde",
        )

    def setUp(self):
        self.client.force_login(self.curator)
        # English requests leave English active in this thread; restore the default.
        self.addCleanup(translation.deactivate)

    def get(self, **params):
        response = self.client.get(reverse(self.URL), params, HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.status_code, 200)
        return response

    def test_detects_missing_and_short_translations(self):
        from apps.curators_desk.utils import translation_issues, with_translation_status
        from apps.rules.models import Attribute

        with translation.override("en"):
            issues = {
                obj.identifier: [
                    (str(i["field"]), i["status"], i.get("percent"))
                    for i in translation_issues(obj)
                ]
                for obj in with_translation_status(Attribute.objects.all())
            }

        self.assertEqual(
            issues,
            {
                "str": [],
                "mind": [("name", "missing_en", None)],
                "cha": [("name", "missing_de", None)],
                "dex": [("description", "short_en", 15)],
                "per": [],
            },
        )

    def test_files_are_only_checked_for_presence(self):
        from apps.curators_desk.utils import translation_issues, with_translation_status
        from apps.rulebook.models import Book, Chapter

        book = Book.objects.create(name_de="Regeln", name_en="Rules")
        Chapter.objects.create(
            book=book,
            identifier="combat",
            fa_icon_class="fas fa-book",
            name_de="Kampf",
            name_en="Combat",
            rules_file_de="rulebook/a_very_long_german_file_name.md",
            rules_file_en="rulebook/en.md",
        )
        Chapter.objects.create(
            book=book,
            identifier="magic",
            fa_icon_class="fas fa-book",
            name_de="Magie",
            name_en="Magic",
            rules_file_de="rulebook/magie.md",
        )

        statuses = {
            chapter.identifier: [i["status"] for i in translation_issues(chapter)]
            for chapter in with_translation_status(Chapter.objects.all())
        }

        self.assertEqual(statuses, {"combat": [], "magic": ["missing_en"]})

    def test_lists_only_open_entries_of_the_selected_model(self):
        response = self.get(model="rules.attribute")

        selected = response.context["selected"]
        self.assertEqual(selected["label"], "rules.attribute")
        self.assertEqual((selected["open"], selected["total"]), (3, 5))
        self.assertEqual(
            [obj.identifier for obj in selected["objects"]], ["mind", "cha", "dex"]
        )
        self.assertIn(
            "rules.attribute", [m["label"] for m in response.context["open_models"]]
        )
        self.assertContains(response, "Name: EN missing")
        self.assertContains(response, "Name: DE missing")
        self.assertContains(response, "Description: EN short (15% of DE)")
        self.assertContains(
            response,
            reverse("admin:rules_attribute_change", args=[self.missing_en.pk]),
        )
        self.assertNotContains(
            response, reverse("admin:rules_attribute_change", args=[self.translated.pk])
        )

    def test_defaults_to_the_first_model_with_open_entries(self):
        response = self.get(model="unknown.model")

        context = response.context
        self.assertEqual(context["selected"], context["open_models"][0])
        self.assertTrue(all(m["open"] == 0 for m in context["done_models"]))
        self.assertEqual(
            context["open_total"], sum(m["open"] for m in context["open_models"])
        )

    def test_complete_model_shows_an_all_clear_state(self):
        from apps.rules.models import Attribute

        Attribute.objects.exclude(pk=self.translated.pk).delete()

        response = self.get(model="rules.attribute")

        self.assertEqual(response.context["selected"]["objects"], [])
        self.assertIn(
            "rules.attribute", [m["label"] for m in response.context["done_models"]]
        )
        self.assertContains(response, "is translated.")

    def test_renders_navigation_without_hand_built_modal_or_inline_style(self):
        response = self.get(model="rules.attribute")

        self.assertNotContains(response, "info-modal")
        self.assertNotContains(response, "style=")
        self.assertContains(response, 'class="list-group atmospheric-navigation"')
        self.assertContains(response, 'id="translation-model-select"')
        self.assertContains(response, 'aria-current="true"', count=1)

    def test_query_count_is_one_per_translated_model(self):
        from apps.curators_desk.utils import get_models_with_translations
        from apps.rules.models import Attribute

        # Session, user, one count per translated model and the selected model's list.
        expected = len(get_models_with_translations()) + 3
        with self.assertNumQueries(expected):
            self.get(model="rules.attribute")

        for index in range(10):
            Attribute.objects.create(
                identifier=f"x{index}", kind="per", name_de=f"X{index}", name_en=""
            )

        with self.assertNumQueries(expected):
            response = self.get(model="rules.attribute")
        self.assertEqual(response.context["selected"]["open"], 13)

    def test_requires_staff(self):
        self.client.force_login(User.objects.create_user("player"))

        response = self.client.get(reverse(self.URL))

        self.assertEqual(response.status_code, 302)


class MasterPlotHeaderTests(TestCase):
    """The master's metadata are inline controls in the curators desk header."""

    @classmethod
    def setUpTestData(cls):
        from apps.plots.models import Plot
        from apps.rules.models import Extension

        cls.curator = User.objects.create_user("header-curator", is_staff=True)
        cls.epoch = Extension.objects.create(
            name_de="Header epoch", identifier="header-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="Header world", identifier="header-world", type="w"
        )
        cls.other_world = Extension.objects.create(
            name_de="Header other world", identifier="header-other-world", type="w"
        )
        cls.extension = Extension.objects.create(
            name_de="Header magic", identifier="header-magic", type="x"
        )
        cls.master = Plot.objects.create(
            name="Header master",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.curator,
        )
        cls.master.extensions.add(cls.extension)

    def setUp(self):
        self.client.force_login(self.curator)

    def get_page(self):
        return self.client.get(
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def test_metadata_save_themselves_through_the_field_endpoint(self):
        response = self.get_page()

        field_url = reverse("plots:inline_plot_field", kwargs={"pk": self.master.pk})
        # Five header controls and the plot's name, abstract and GM description.
        self.assertContains(response, f'data-inline-edit-url="{field_url}"', count=8)
        self.assertContains(
            response,
            'data-inline-edit-event-after="refresh-curators-desk-master-plot">',
        )
        for field in ("world_extension", "epoch_extension", "language", "extensions"):
            with self.subTest(field=field):
                self.assertContains(response, f'data-inline-edit-field="{field}"')
                self.assertContains(response, f'id="master-plot-{field}"')
        self.assertContains(
            response,
            f'<option value="{self.world.pk}" selected>Header world</option>',
            html=True,
        )
        self.assertContains(
            response,
            f'<option value="{self.other_world.pk}">Header other world</option>',
            html=True,
        )
        self.assertContains(
            response,
            f'<option value="{self.extension.pk}" selected>Header magic</option>',
            html=True,
        )
        self.assertContains(response, "multiple")
        # A master always has a world and an epoch.
        self.assertNotContains(response, '<option value="">---------</option>')

    def test_image_is_a_picker_with_a_sigil_and_no_remove_action_without_one(self):
        response = self.get_page()

        self.assertContains(response, 'data-inline-edit-field="image"')
        self.assertContains(response, 'type="file"')
        self.assertContains(response, "plot-thumbnail-sigil")
        self.assertNotContains(response, "data-inline-edit-clear")

    def test_image_can_be_removed(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.table.tests.utils import image_bytes

        self.master.image = SimpleUploadedFile(
            "cover.png", image_bytes((64, 36)), "image/png"
        )
        self.master.save()

        response = self.get_page()

        self.assertContains(response, "data-inline-edit-clear")
        self.assertContains(response, 'class="plot-thumbnail"')
        self.assertNotContains(response, "plot-thumbnail-sigil")

    def test_refresh_also_updates_the_page_title(self):
        response = self.get_page()

        self.assertContains(
            response, '<span id="master-plot-title">Header master</span>'
        )
        self.assertContains(response, 'hx-select-oob="#master-plot-title"')
        self.assertContains(
            response, 'hx-trigger="refresh-curators-desk-master-plot from:document"'
        )
