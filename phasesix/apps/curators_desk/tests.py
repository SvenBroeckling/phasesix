import base64
import io
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation
from django.utils.html import strip_tags
from PIL import Image

from apps.armory.models import Item, ItemType
from apps.characters.models import Character, Pronoun
from apps.plots.canon import flatten, plot_homebrew
from apps.plots.models import Plot, PlotElement
from apps.plots.tests.test_canon import TRANSLATOR, CanonTestCase, echo_english
from apps.rules.models import (
    Extension,
    Foe,
    FoeAction,
    FoeResistanceOrWeakness,
    FoeType,
    Lineage,
)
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
        self.assertContains(response, "1 weiteren gewürfelten Eintrag zeigen")

    def test_renders_ranked_panels_with_relative_bars(self):
        response, _categories = self.get_categories()

        self.assertContains(response, 'class="roll-stats-panel', count=4)
        self.assertContains(
            response,
            '<meter class="roll-stats-meter" min="0" max="4" value="4" aria-hidden="true">',
            count=1,
        )
        self.assertContains(response, "1 Eintrag nie gewürfelt")
        self.assertContains(response, "<li>Charme</li>", html=True)
        # No spells exist, so that panel says so instead of listing anything.
        self.assertContains(response, "Noch nichts gewürfelt.", count=1)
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

        curator = User.objects.create_user("curator", is_staff=True)
        curator.profile.may_use_ai = True
        curator.profile.save()
        self.client.force_login(curator)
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
        # A real PNG: the refreshed edit panel shows a thumbnail of the image.
        buffer = io.BytesIO()
        Image.new("RGB", (4, 4), "#3b5a7a").save(buffer, "PNG")
        png = buffer.getvalue()
        with patch("phasesix.ai.OpenAI") as openai:
            openai.return_value.images.generate.return_value = SimpleNamespace(
                data=[SimpleNamespace(b64_json=base64.b64encode(png).decode())]
            )
            self.post("generate_homebrew_image", {f"{self.prefix}-name_en": "Rope"})

        self.item.refresh_from_db()
        with self.item.image.open("rb") as image:
            self.assertEqual(image.read(), png)

    def test_staff_without_ai_permission_may_not_use_the_ai(self):
        self.client.force_login(User.objects.create_user("staff", is_staff=True))

        with patch("phasesix.ai.OpenAI") as openai:
            for url_name, data in (
                ("translate_homebrew", {f"{self.prefix}-name_de": "Seil"}),
                ("generate_homebrew_image", {f"{self.prefix}-name_en": "Rope"}),
            ):
                with self.subTest(url_name=url_name):
                    self.assertEqual(self.post(url_name, data).status_code, 403)

        openai.assert_not_called()
        self.item.refresh_from_db()
        self.assertFalse(self.item.image)


class TemplateStatisticsViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.rules.models import (
            Attribute,
            Extension,
            Template,
            TemplateCategory,
            TemplateModifier,
        )

        cls.curator = User.objects.create_user("curator", is_staff=True)
        cls.extension = Extension.objects.create(
            name_de="Gaslicht", name_en="Gaslight", identifier="gaslight", type="e"
        )
        category = TemplateCategory.objects.create(name_de="Kampf", name_en="Combat")
        cls.strength = Attribute.objects.create(
            name_de="Stärke", name_en="Strength", identifier="strength", kind="phy"
        )
        cls.wits = Attribute.objects.create(
            name_de="Witz", name_en="Wits", identifier="wits", kind="per"
        )
        cls.unused = Attribute.objects.create(
            name_de="Ungenutzt", name_en="Unused", identifier="unused", kind="phy"
        )
        cls.brawler = Template.objects.create(
            name_de="Raufbold", name_en="Brawler", category=category, cost=3
        )
        cls.brawler.extensions.add(cls.extension)
        cls.scholar = Template.objects.create(
            name_de="Gelehrter", name_en="Scholar", category=category, cost=2
        )
        cls.hermit = Template.objects.create(
            name_de="Einsiedler", name_en="Hermit", category=category, cost=1
        )
        cls.homebrew = Template.objects.create(
            name_de="Hausregel",
            name_en="House rule",
            category=category,
            is_homebrew=True,
        )
        for template, attribute, value in (
            (cls.brawler, cls.strength, 2),
            (cls.scholar, cls.strength, 2),
            (cls.hermit, cls.strength, -1),
            (cls.scholar, cls.wits, 1),
        ):
            TemplateModifier.objects.create(
                template=template, attribute=attribute, attribute_modifier=value
            )
        TemplateModifier.objects.create(
            template=cls.brawler, aspect="base_max_health", aspect_modifier=3
        )

    def setUp(self):
        from django.conf import settings

        self.client.force_login(self.curator)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"

    def get(self, **params):
        with translation.override("en"):
            return self.client.get(reverse("curators_desk:template_statistics"), params)

    def rows(self, response):
        return {
            name: row
            for name, row in zip(
                self.names(response), response.context["rows"], strict=True
            )
        }

    def names(self, response):
        with translation.override("en"):
            return [str(row["name"]) for row in response.context["rows"]]

    def test_attribute_rows_aggregate_modifiers_and_templates(self):
        response = self.get(section="attributes")

        strength = self.rows(response)["Strength"]
        self.assertEqual(strength["count"], 3)
        self.assertEqual(strength["sum"], 3)
        self.assertEqual(strength["positive_sum"], 4)
        self.assertEqual((strength["min"], strength["max"]), (-1, 2))
        self.assertCountEqual(
            strength["template_ids"],
            [self.brawler.id, self.scholar.id, self.hermit.id],
        )
        self.assertCountEqual(
            strength["positive_template_ids"], [self.brawler.id, self.scholar.id]
        )
        self.assertEqual(strength["min_template_ids"], [self.hermit.id])
        self.assertCountEqual(
            strength["max_template_ids"], [self.brawler.id, self.scholar.id]
        )

    def test_entries_without_modifiers_are_listed_as_unserved(self):
        response = self.get(section="attributes")

        unused = self.rows(response)["Unused"]
        self.assertEqual((unused["count"], unused["sum"]), (0, 0))
        self.assertIsNone(unused["min"])
        self.assertIsNone(unused["max"])
        self.assertEqual(response.context["unserved_count"], 1)
        self.assertContains(response, '<tr class="template-stats-unserved">')

    def test_aspects_section_is_the_default_and_shows_aspect_labels(self):
        from apps.rules.models import CHARACTER_ASPECT_CHOICES

        response = self.get()

        self.assertEqual(response.context["section"], "aspects")
        rows = self.rows(response)
        self.assertEqual(len(rows), len(CHARACTER_ASPECT_CHOICES))
        self.assertEqual(rows["max health"]["sum"], 3)

    def test_extension_filter_limits_the_templates(self):
        response = self.get(section="attributes", e=self.extension.id)

        self.assertEqual(response.context["active_extension"], self.extension)
        strength = self.rows(response)["Strength"]
        self.assertEqual(strength["count"], 1)
        self.assertEqual(strength["template_ids"], [self.brawler.id])
        self.assertEqual(self.rows(response)["Wits"]["count"], 0)

    def test_invalid_parameters_fall_back_to_defaults(self):
        response = self.get(section="bogus", sort="bogus", dir="up", e="abc")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["section"], "aspects")
        self.assertEqual(response.context["sort"], "sum")
        self.assertEqual(response.context["direction"], "desc")
        self.assertIsNone(response.context["active_extension"])

    def test_default_sort_is_sum_descending(self):
        response = self.get(section="attributes")

        self.assertEqual(self.names(response), ["Strength", "Wits", "Unused"])

    def test_sort_ascending_puts_missing_values_last(self):
        response = self.get(section="attributes", sort="max", dir="asc")

        self.assertEqual(self.names(response), ["Wits", "Strength", "Unused"])
        self.assertContains(response, 'aria-sort="ascending"')

    def test_sort_by_name(self):
        response = self.get(section="attributes", sort="name")

        self.assertEqual(self.names(response), ["Strength", "Unused", "Wits"])
        self.assertEqual(response.context["direction"], "asc")

    def test_active_sort_header_toggles_its_direction(self):
        response = self.get(section="attributes", sort="max", dir="desc")

        columns = {column["key"]: column for column in response.context["columns"]}
        self.assertEqual(columns["max"]["aria_sort"], "descending")
        self.assertEqual(columns["max"]["next_dir"], "asc")
        self.assertEqual(columns["min"]["aria_sort"], "none")
        self.assertEqual(columns["min"]["next_dir"], "desc")
        self.assertEqual(columns["name"]["next_dir"], "asc")

    def test_markup_uses_the_site_modal_and_keeps_the_query(self):
        response = self.get(section="attributes", e=self.extension.id)

        content = response.content.decode()
        self.assertNotIn("<style", content)
        self.assertNotIn("info-modal", content)
        self.assertNotIn('style="', content)
        self.assertContains(
            response,
            f'data-modal-url="{reverse("curators_desk:templates_by_id")}'
            f'?ids={self.brawler.id}"',
        )
        self.assertContains(
            response, f"?section=skills&amp;e={self.extension.id}", html=False
        )
        self.assertContains(response, 'name="section" value="attributes"')
        self.assertContains(response, f'<option value="{self.extension.id}" selected>')

    def test_query_count_does_not_grow_with_templates(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from apps.rules.models import Template, TemplateModifier

        self.get(section="attributes")
        with CaptureQueriesContext(connection) as before:
            self.get(section="attributes")

        category = self.brawler.category
        for index in range(5):
            template = Template.objects.create(name_de=f"T{index}", category=category)
            TemplateModifier.objects.create(
                template=template, attribute=self.wits, attribute_modifier=index
            )
        with CaptureQueriesContext(connection) as after:
            self.get(section="attributes")

        self.assertEqual(len(after), len(before))

    def test_template_list_links_published_templates(self):
        with translation.override("en"):
            response = self.client.get(
                reverse("curators_desk:templates_by_id"),
                {"ids": f"{self.scholar.id},{self.homebrew.id},x,"},
            )

        self.assertEqual(response.status_code, 200)
        with translation.override("en"):
            names = [str(template) for template in response.context["templates"]]
        self.assertEqual(names, ["House rule", "Scholar"])
        self.assertContains(response, f'href="{self.scholar.get_absolute_url()}"')
        self.assertNotContains(response, self.homebrew.get_absolute_url())
        self.assertContains(response, "Homebrew")

    def test_template_list_is_empty_without_ids(self):
        response = self.client.get(reverse("curators_desk:templates_by_id"))

        self.assertEqual(list(response.context["templates"]), [])
        self.assertContains(response, "No templates.")

    def test_non_staff_users_are_redirected(self):
        self.client.force_login(User.objects.create_user("player"))

        for name in ("template_statistics", "templates_by_id"):
            with self.subTest(name=name):
                response = self.client.get(
                    reverse(f"curators_desk:{name}"), {"section": "skills", "ids": "1"}
                )

                self.assertEqual(response.status_code, 302)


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


class HomebrewReviewQueueTests(TestCase):
    """The review homebrew pane is a queue: sections per model, compact entries, lazy edit panels."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import ItemType
        from apps.rules.models import Extension

        cls.curator = User.objects.create_user("curator", is_staff=True)
        # Accepting and keeping need the AI permission.
        cls.curator.profile.may_use_ai = True
        cls.curator.profile.save()
        cls.creator = User.objects.create_user("brewer")
        cls.extension = Extension.objects.create(
            name_de="Kern", name_en="Core", identifier="core", type="x"
        )
        cls.item_type = ItemType.objects.create(name_de="Ausrüstung", name_en="Gear")

    def setUp(self):
        self.client.force_login(self.curator)

    def create_item(self, name, **kwargs):
        from apps.armory.models import Item

        fields = {"is_homebrew": True, "created_by": self.creator, **kwargs}
        item = Item.objects.create(
            name_de=name, type=self.item_type, weight=1, price=1, **fields
        )
        item.extensions.set([self.extension])
        return item

    @staticmethod
    def form_data(obj, **changes):
        from apps.curators_desk.forms import get_homebrew_review_form_class

        model_name = type(obj).__name__
        form = get_homebrew_review_form_class(type(obj))(
            instance=obj, prefix=f"{model_name}-{obj.pk}"
        )
        data = {"model_name": model_name, "object_id": obj.pk}
        for name in form.fields:
            value = form[name].value()
            if name != "image" and value is not None and value is not False:
                data[form.add_prefix(name)] = value
        data.update({form.add_prefix(name): value for name, value in changes.items()})
        return data

    def pane(self):
        return self.client.get(reverse("curators_desk:review_homebrew"))

    def test_pane_lists_waiting_homebrew_per_model_with_counts(self):
        self.create_item("Seil")
        self.create_item("Fackel")
        self.create_item("Kiste", keep_as_homebrew=True)
        self.create_item("Laterne", is_homebrew=False)

        response = self.pane()

        tables = response.context["homebrew_tables"]
        self.assertEqual([table["model_name"] for table in tables], ["Item"])
        self.assertEqual(
            [str(item) for item in tables[0]["objects"]], ["Seil", "Fackel"]
        )
        summary = response.context["summary"]
        self.assertEqual(summary["total"], 2)
        self.assertEqual([m["model_name"] for m in summary["waiting"]], ["Item"])
        self.assertIn("Weapon", [m["model_name"] for m in summary["clear"]])
        self.assertContains(response, 'id="homebrew-table-Item"')
        self.assertNotContains(response, 'id="homebrew-table-Weapon"')
        self.assertContains(response, "Ausrüstung")
        self.assertContains(response, "brewer")
        self.assertContains(response, "Kein englischer Name")
        self.assertNotContains(response, "Kiste")
        self.assertNotContains(response, "Laterne")

    def test_plot_lore_is_not_queued(self):
        from apps.homebrew.models import make_lore
        from apps.plots.models import Plot
        from apps.rules.models import Extension

        master = Plot.objects.create(
            name="Master",
            player_abstract="",
            gm_description="",
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="queue-epoch", type="e"
            ),
            world_extension=Extension.objects.create(
                name_de="World", identifier="queue-world", type="w"
            ),
            created_by=self.curator,
        )
        make_lore(self.create_item("Moorlaterne"), master)
        self.create_item("Seil")

        response = self.pane()

        tables = response.context["homebrew_tables"]
        self.assertEqual([str(item) for item in tables[0]["objects"]], ["Seil"])
        self.assertEqual(response.context["summary"]["total"], 1)
        self.assertNotContains(response, "Moorlaterne")

    def test_empty_queue_shows_all_clear(self):
        response = self.pane()

        self.assertEqual(response.context["homebrew_tables"], [])
        self.assertContains(response, "Alles erledigt")
        self.assertNotContains(response, "<section")

    def test_edit_forms_load_lazily_and_queries_do_not_grow_with_entries(self):
        self.create_item("Seil")
        with CaptureQueriesContext(connection) as one:
            self.pane()
        self.create_item("Fackel")
        self.create_item("Kiste")
        with CaptureQueriesContext(connection) as three:
            response = self.pane()

        self.assertEqual(len(three), len(one))
        self.assertNotContains(response, "<form")
        self.assertContains(response, 'hx-trigger="show.bs.collapse once', count=3)

    def test_edit_form_pairs_german_and_english_fields(self):
        item = self.create_item("Seil")

        response = self.client.get(
            reverse("curators_desk:update_homebrew"),
            {"model_name": "Item", "object_id": item.pk},
        )

        self.assertContains(response, f'id="homebrew-form-body-Item-{item.pk}"')
        pairs = [
            (german.name, english.name)
            for german, english, _wide in response.context["object"].review_field_rows
            if english
        ]
        self.assertIn(("name_de", "name_en"), pairs)
        self.assertIn(("description_de", "description_en"), pairs)
        # Short fields share a row, long ones span the panel.
        wide = {
            field.name: is_wide
            for field, _english, is_wide in response.context["object"].review_field_rows
        }
        self.assertFalse(wide["weight"])
        self.assertTrue(wide["extensions"])
        # The entry summary is refreshed out of band.
        self.assertContains(
            response,
            f'id="homebrew-entry-summary-Item-{item.pk}" class="homebrew-entry-summary" hx-swap-oob="true"',
        )
        # Accept and keep post on their own and swap the whole section.
        self.assertContains(response, 'value="accept"')
        self.assertContains(response, 'hx-target="#homebrew-table-Item"', count=2)

    def test_edit_form_rejects_unknown_objects(self):
        url = reverse("curators_desk:update_homebrew")

        self.assertEqual(
            self.client.get(url, {"model_name": "Item", "object_id": 0}).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(url, {"model_name": "User", "object_id": 1}).status_code,
            400,
        )

    def test_edit_form_requires_staff(self):
        item = self.create_item("Seil")
        self.client.force_login(self.creator)

        response = self.client.get(
            reverse("curators_desk:update_homebrew"),
            {"model_name": "Item", "object_id": item.pk},
        )

        self.assertEqual(response.status_code, 302)

    def test_accepting_the_last_entry_clears_the_section_and_the_summary(self):
        item = self.create_item("Seil")

        response = self.client.post(
            reverse("curators_desk:update_homebrew"),
            {**self.form_data(item, name_en="Rope"), "post_save_action": "accept"},
        )

        item.refresh_from_db()
        self.assertFalse(item.is_homebrew)
        self.assertEqual(item.name_en, "Rope")
        self.assertContains(response, 'id="homebrew-table-Item"')
        self.assertContains(response, "geprüft.")
        self.assertContains(
            response,
            'id="homebrew-queue-summary" class="homebrew-queue-summary" hx-swap-oob="true"',
        )
        self.assertContains(response, "Alles erledigt")

    def test_keeping_an_entry_leaves_the_others_in_the_section(self):
        item = self.create_item("Seil")
        self.create_item("Fackel")

        response = self.client.post(
            reverse("curators_desk:update_homebrew"),
            {**self.form_data(item), "post_save_action": "keep"},
        )

        item.refresh_from_db()
        self.assertTrue(item.keep_as_homebrew)
        self.assertEqual(
            [str(obj) for obj in response.context["table"]["objects"]], ["Fackel"]
        )
        self.assertEqual(response.context["oob_summary"]["total"], 1)

    def test_invalid_accept_reopens_the_entry_with_its_errors(self):
        item = self.create_item("Seil")

        response = self.client.post(
            reverse("curators_desk:update_homebrew"),
            {**self.form_data(item, name_de=""), "post_save_action": "accept"},
        )

        item.refresh_from_db()
        self.assertTrue(item.is_homebrew)
        self.assertContains(
            response,
            f'id="homebrew-form-Item-{item.pk}"\n           class="collapse show"',
        )
        self.assertContains(response, "is-invalid")


class HomebrewDecisionPathsTests(TestCase):
    """Accept and keep do the same and need the same permission, whether a
    curator decides alone or saves the edit form and decides."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import ItemType
        from apps.rules.models import Extension

        cls.curator = User.objects.create_user("ai-curator", is_staff=True)
        cls.curator.profile.may_use_ai = True
        cls.curator.profile.save()
        cls.staff = User.objects.create_user("staff", is_staff=True)
        cls.item_type = ItemType.objects.create(name_de="Ausrüstung", name_en="Gear")
        cls.extension = Extension.objects.create(
            name_de="Kern", name_en="Core", identifier="core", type="x"
        )

    def create_item(self, **fields):
        from apps.armory.models import Item

        item = Item.objects.create(
            name_de="Seil",
            type=self.item_type,
            weight=1,
            price=1,
            is_homebrew=True,
            **fields,
        )
        item.extensions.set([self.extension])
        return item

    def decide(self, item, action):
        return self.client.post(
            reverse(f"curators_desk:{action}_homebrew"),
            {"model_name": "Item", "object_id": item.pk},
        )

    def save_and_decide(self, item, action):
        return self.client.post(
            reverse("curators_desk:update_homebrew"),
            {
                **HomebrewReviewQueueTests.form_data(item, name_en="Rope"),
                "post_save_action": action,
            },
        )

    def test_both_accept_paths_make_shared_content(self):
        self.client.force_login(self.curator)
        for path in (self.decide, self.save_and_decide):
            with self.subTest(path=path.__name__):
                # Kept earlier, accepted now: it is no longer kept as homebrew.
                item = self.create_item(keep_as_homebrew=True)

                self.assertLess(path(item, "accept").status_code, 300)

                item.refresh_from_db()
                self.assertFalse(item.is_homebrew)
                self.assertFalse(item.keep_as_homebrew)

    def test_both_keep_paths_keep_the_homebrew(self):
        self.client.force_login(self.curator)
        for path in (self.decide, self.save_and_decide):
            with self.subTest(path=path.__name__):
                item = self.create_item()

                self.assertLess(path(item, "keep").status_code, 300)

                item.refresh_from_db()
                self.assertTrue(item.is_homebrew)
                self.assertTrue(item.keep_as_homebrew)

    def test_staff_without_ai_permission_may_neither_accept_nor_keep(self):
        self.client.force_login(self.staff)
        item = self.create_item()

        for path in (self.decide, self.save_and_decide):
            for action in ("accept", "keep"):
                with self.subTest(path=path.__name__, action=action):
                    self.assertEqual(path(item, action).status_code, 403)

        item.refresh_from_db()
        self.assertTrue(item.is_homebrew)
        self.assertFalse(item.keep_as_homebrew)
        self.assertIsNone(item.name_en)

    def test_staff_without_ai_permission_may_still_save(self):
        self.client.force_login(self.staff)
        item = self.create_item()

        form = self.client.get(
            reverse("curators_desk:update_homebrew"),
            {"model_name": "Item", "object_id": item.pk},
        )
        response = self.client.post(
            reverse("curators_desk:update_homebrew"),
            HomebrewReviewQueueTests.form_data(item, name_en="Rope"),
        )

        self.assertNotContains(form, 'name="post_save_action"')
        self.assertEqual(response.status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.name_en, "Rope")
        self.assertTrue(item.is_homebrew)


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
        # A foe of the master's world: foes out of its scope are refused.
        foe.extensions.add(self.world)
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
    """The master editor's header, actions menu, "Edit details" modal and tabs."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap

        cls.curator = User.objects.create_user("header-curator", is_staff=True)
        cls.epoch = Extension.objects.create(
            name_de="Header epoch", identifier="header-epoch", type="e"
        )
        cls.other_epoch = Extension.objects.create(
            name_de="Header other epoch", identifier="header-other-epoch", type="e"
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
        cls.other_extension = Extension.objects.create(
            name_de="Header tech", identifier="header-tech", type="x"
        )
        cls.master = Plot.objects.create(
            name="Header master",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            language="en",
            created_by=cls.curator,
        )
        cls.master.extensions.add(cls.extension)
        cls.foe_type = FoeType.objects.create(name_de="Geister", name_en="Spirits")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.pronoun = Pronoun.objects.create(nominative_de="er", dative_de="ihm")
        cls.lineage = Lineage.objects.create(name_de="Mensch")

    def setUp(self):
        self.client.force_login(self.curator)

    def url(self, name):
        return reverse(f"curators_desk:{name}", kwargs={"pk": self.master.pk})

    def get(self, name="master_plot"):
        return self.client.get(self.url(name), HTTP_ACCEPT_LANGUAGE="en")

    def details_data(self, **changes):
        data = {
            "world_extension": self.world.pk,
            "epoch_extension": self.epoch.pk,
            "extensions": [self.extension.pk],
            "language": "en",
        }
        data.update(changes)
        return data

    def add_parts(self, count):
        """Parts that each link an NPC, a foe, a location and a handout."""
        from apps.plots.models import Handout, Location

        for number in range(count):
            element = PlotElement.objects.create(
                plot=self.master,
                name=f"Part {number}",
                gm_notes=f"Notes **{number}**",
                player_summary=f"Summary {number}",
            )
            element.npc.add(
                Character.objects.create(
                    name=f"NPC {number}",
                    created_by=self.curator,
                    plot=self.master,
                    pronoun=self.pronoun,
                    lineage=self.lineage,
                    currency_map=self.currency,
                )
            )
            element.foes.add(
                Foe.objects.create(name_de=f"Foe {number}", type=self.foe_type)
            )
            element.locations.add(
                Location.objects.create(name=f"Place {number}", description=".")
            )
            element.handouts.add(
                Handout.objects.create(name=f"Letter {number}", description=".")
            )

    def add_lore_foes(self, count):
        from apps.homebrew.models import make_lore

        resistance = FoeResistanceOrWeakness.objects.create(name_de="Feuer")
        for number in range(count):
            foe = make_lore(
                Foe.objects.create(name_de=f"Lore foe {number}", type=self.foe_type),
                self.master,
            )
            foe.created_by = self.curator
            foe.save()
            foe.resistances.add(resistance)
            foe.weaknesses.add(resistance)
            FoeAction.objects.create(foe=foe, name_de="Biss", skill=6)

    def test_header_summarizes_status_and_setting_without_controls(self):
        response = self.get()

        self.assertContains(response, 'id="master-plot-header"')
        self.assertContains(response, "Published")
        self.assertContains(response, "Adopted 0 times")
        for name in ("Header world", "Header epoch", "English", "Header magic"):
            with self.subTest(name=name):
                self.assertContains(response, name)
        self.assertNotContains(response, "Header other world")
        self.assertNotContains(response, 'data-inline-edit-field="world_extension"')
        self.assertNotContains(response, 'data-inline-edit-field="image"')
        self.assertContains(response, "plot-thumbnail-sigil")

    def test_every_action_is_in_the_actions_menu(self):
        response = self.get()

        menu = response.content.decode().split('id="master-plot-actions"')[1]
        menu = menu.split("</ul>")[0]
        for url in (
            self.url("master_plot_details"),
            reverse("plots:toggle_master_published", kwargs={"pk": self.master.pk}),
            reverse("table:create_master_table", kwargs={"pk": self.master.pk}),
            self.url("delete_master_plot"),
        ):
            with self.subTest(url=url):
                self.assertIn(url, menu)
        self.assertIn("Make private", menu)
        self.assertIn("dropdown-divider", menu)

    def test_tabs_keep_their_state_in_the_hash_and_lore_loads_with_its_tab(self):
        self.add_lore_foes(2)

        response = self.get()

        self.assertContains(response, "data-tab-hash")
        self.assertContains(response, 'data-hash="plot"')
        self.assertContains(response, 'data-hash="lore"')
        self.assertContains(response, "data-master-plot-lore-count>2</span>")
        # Without a source campaign there is no canon to show.
        self.assertNotContains(response, 'data-hash="canon"')
        self.assertContains(response, "data-pane-loader")
        self.assertContains(response, self.url("master_plot_lore"))
        self.assertNotContains(response, "Lore foe 0")
        self.assertContains(response, "Visibility marks set here")

    def test_header_refresh_updates_title_menu_and_lore_count_out_of_band(self):
        self.add_lore_foes(1)

        response = self.get("master_plot_header")

        self.assertContains(response, 'id="master-plot-header"')
        self.assertContains(
            response,
            '<span id="master-plot-title" hx-swap-oob="true">Header master</span>',
        )
        self.assertContains(
            response,
            '<span hx-swap-oob="innerHTML:[data-master-plot-lore-count]">1</span>',
        )
        self.assertContains(
            response, 'id="master-plot-actions" class="dropdown" hx-swap-oob="true"'
        )
        self.assertContains(
            response, "refresh-curators-desk-master-plot-lore from:document"
        )
        self.assertNotContains(response, "dramaturgy-spine")

    def test_details_modal_groups_the_settings_with_extension_checkboxes(self):
        response = self.get("master_plot_details")

        self.assertContains(response, 'data-fetch-form="true"')
        for legend in ("Setting", "Language", "Image"):
            with self.subTest(legend=legend):
                self.assertContains(response, f"<legend>{legend}</legend>", html=True)
        self.assertContains(response, 'type="checkbox"', count=2)
        self.assertContains(response, 'type="file"')
        self.assertNotContains(response, '<option value="">---------</option>')

    def test_details_save_together(self):
        response = self.client.post(
            self.url("master_plot_details"),
            self.details_data(
                world_extension=self.other_world.pk,
                epoch_extension=self.other_epoch.pk,
                extensions=[self.other_extension.pk],
                language="de",
            ),
        )

        self.assertRedirects(response, self.url("master_plot"))
        self.master.refresh_from_db()
        self.assertEqual(self.master.world_extension, self.other_world)
        self.assertEqual(self.master.epoch_extension, self.other_epoch)
        self.assertEqual(self.master.language, "de")
        self.assertEqual(list(self.master.extensions.all()), [self.other_extension])

    def test_details_apply_the_worlds_fixed_epoch_and_extensions(self):
        self.other_world.fixed_epoch = self.other_epoch
        self.other_world.save()
        self.other_world.fixed_extensions.add(self.other_extension)

        self.client.post(
            self.url("master_plot_details"),
            self.details_data(world_extension=self.other_world.pk),
        )

        self.master.refresh_from_db()
        self.assertEqual(self.master.epoch_extension, self.other_epoch)
        self.assertEqual(list(self.master.extensions.all()), [self.other_extension])

    def test_invalid_details_show_the_form_again(self):
        response = self.client.post(
            self.url("master_plot_details"),
            self.details_data(world_extension=self.extension.pk),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "is-invalid")
        self.master.refresh_from_db()
        self.assertEqual(self.master.world_extension, self.world)

    def test_inactive_current_setting_stays_choosable(self):
        Extension.objects.filter(pk__in=[self.world.pk, self.extension.pk]).update(
            is_active=False
        )

        response = self.client.post(
            self.url("master_plot_details"), self.details_data(language="de")
        )

        self.assertRedirects(response, self.url("master_plot"))
        self.master.refresh_from_db()
        self.assertEqual(self.master.language, "de")
        self.assertEqual(list(self.master.extensions.all()), [self.extension])

    def test_details_change_and_remove_the_image(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.table.tests.utils import image_bytes

        self.client.post(
            self.url("master_plot_details"),
            self.details_data(
                image=SimpleUploadedFile(
                    "cover.png", image_bytes((64, 36)), "image/png"
                )
            ),
        )
        self.master.refresh_from_db()
        self.assertTrue(self.master.image)
        self.assertContains(self.get(), 'class="plot-thumbnail"')

        self.client.post(
            self.url("master_plot_details"), self.details_data(**{"image-clear": "on"})
        )
        self.master.refresh_from_db()
        self.assertFalse(self.master.image)

    def test_only_staff_open_the_new_views(self):
        self.client.force_login(User.objects.create_user("header-player"))

        for name in ("master_plot_header", "master_plot_details"):
            with self.subTest(name=name):
                self.assertEqual(self.get(name).status_code, 302)
        response = self.client.post(
            self.url("master_plot_details"), self.details_data(language="de")
        )
        self.assertEqual(response.status_code, 302)
        self.master.refresh_from_db()
        self.assertEqual(self.master.language, "en")

    def test_editor_queries_do_not_grow_with_parts_and_links(self):
        self.add_parts(1)
        with CaptureQueriesContext(connection) as one:
            self.get()
        self.add_parts(4)

        with CaptureQueriesContext(connection) as five:
            self.get()

        self.assertEqual(len(five), len(one))

    def test_lore_tab_queries_do_not_grow_with_lore_objects(self):
        self.add_lore_foes(1)
        with CaptureQueriesContext(connection) as one:
            self.get("master_plot_lore")
        self.add_lore_foes(3)

        with CaptureQueriesContext(connection) as four:
            response = self.get("master_plot_lore")

        self.assertContains(response, "data-lore-object", count=4)
        self.assertEqual(len(four), len(one))

    def test_lore_count_is_one_query(self):
        from apps.curators_desk.lore import lore_count

        self.add_lore_foes(2)

        with self.assertNumQueries(1):
            self.assertEqual(lore_count(self.master), 2)


class ExtensionGridTests(TestCase):
    """The extension grid: grouped extension columns, toggle buttons and the toggle POST."""

    @classmethod
    def setUpTestData(cls):
        from apps.rules.models import Extension, Lineage

        cls.curator = User.objects.create_user("grid-curator", is_staff=True)
        cls.extension = Extension.objects.create(
            name_de="Magie", name_en="Magic", identifier="magic", ordering=1
        )
        cls.world = Extension.objects.create(
            name_de="Welt", name_en="World", identifier="world", type="w", ordering=2
        )
        cls.epoch = Extension.objects.create(
            name_de="Antike", name_en="Antiquity", identifier="antique", type="e"
        )
        cls.core = Extension.objects.create(
            name_de="Kern",
            name_en="Core",
            identifier="core",
            is_mandatory=True,
            ordering=3,
        )
        cls.lineage = Lineage.objects.create(name_de="Elf", name_en="Elf")
        cls.lineage.extensions.add(cls.world)

    def setUp(self):
        self.client.force_login(self.curator)
        self.url = reverse("curators_desk:extension_grid", kwargs={"type": "lineage"})

    def toggle(self, extension, obj=None):
        return self.client.post(
            self.url,
            {"object": (obj or self.lineage).id, "extension": extension.id},
            HTTP_HX_REQUEST="true",
        )

    def test_columns_are_grouped_core_epoch_world_extension(self):
        response = self.client.get(self.url)

        groups = response.context["extension_groups"]
        self.assertEqual([g["key"] for g in groups], ["core", "e", "w", "x"])
        self.assertEqual(
            response.context["extensions"],
            [self.core, self.epoch, self.world, self.extension],
        )
        self.assertContains(response, 'scope="colgroup"', count=4)
        # Each group starts once in the group row, the column row and the one data row.
        self.assertContains(response, "extension-grid-group-start", count=12)

    def test_cells_are_toggle_buttons_with_their_state(self):
        response = self.client.get(self.url)

        self.assertContains(response, 'class="extension-grid-toggle"', count=4)
        self.assertContains(
            response, f'id="eg-{self.lineage.id}-{self.world.id}" aria-pressed="true"'
        )
        self.assertContains(
            response,
            f'id="eg-{self.lineage.id}-{self.epoch.id}" aria-pressed="false"',
        )
        self.assertContains(response, f'hx-vals=\'{{"object": "{self.lineage.id}"}}\'')
        self.assertNotContains(response, "text-danger")
        self.assertNotContains(response, "style=")

    def test_type_switcher_marks_the_active_type(self):
        response = self.client.get(self.url)

        self.assertEqual(len(response.context["grid_types"]), 8)
        self.assertContains(response, 'aria-current="true"', count=1)
        label = dict(response.context["grid_types"])["lineage"]
        self.assertContains(
            response,
            f'<button type="button" class="nav-link active" aria-current="true"'
            f' hx-get="{self.url}" hx-target="closest [data-pane-loader]">'
            f"{label}</button>",
            html=True,
        )

    def test_staff_open_every_grid_type(self):
        from apps.curators_desk.views import ExtensionGrid

        for grid_type in ExtensionGrid.MODEL_MAP:
            with self.subTest(grid_type=grid_type):
                response = self.client.get(
                    reverse("curators_desk:extension_grid", kwargs={"type": grid_type})
                )

                self.assertEqual(response.status_code, 200)

    def test_query_count_does_not_grow_with_the_rows(self):
        from apps.rules.models import Lineage

        with self.assertNumQueries(5) as one_row:
            self.client.get(self.url)
        for name in ("Dwarf", "Orc", "Gnome"):
            Lineage.objects.create(name_de=name, name_en=name).extensions.add(self.core)

        with self.assertNumQueries(len(one_row.captured_queries)):
            self.client.get(self.url)

    def test_toggle_adds_and_removes_the_extension(self):
        response = self.toggle(self.epoch)

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.epoch, self.lineage.extensions.all())
        self.assertContains(response, 'aria-pressed="true"')

        response = self.toggle(self.epoch)

        self.assertNotIn(self.epoch, self.lineage.extensions.all())
        self.assertContains(response, 'aria-pressed="false"')

    def test_toggle_response_matches_the_grid_cell(self):
        self.toggle(self.epoch)
        toggle_response = self.toggle(self.epoch).content.decode().strip()

        self.assertTrue(toggle_response.startswith("<button"))
        self.assertIn(toggle_response, self.client.get(self.url).content.decode())

    def test_toggle_rejects_unknown_types_and_objects(self):
        bad_type_url = reverse("curators_desk:extension_grid", kwargs={"type": "nope"})
        cases = (
            (bad_type_url, {"object": self.lineage.id, "extension": self.epoch.id}),
            (self.url, {"object": 0, "extension": self.epoch.id}),
            (self.url, {"object": self.lineage.id, "extension": 0}),
            (self.url, {"object": "x", "extension": self.epoch.id}),
        )
        for url, data in cases:
            with self.subTest(url=url, data=data):
                response = self.client.post(url, data)

                self.assertEqual(response.status_code, 400)
        self.assertEqual(list(self.lineage.extensions.all()), [self.world])

    def test_non_staff_can_neither_open_nor_toggle(self):
        self.client.force_login(User.objects.create_user("grid-player"))

        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.toggle(self.epoch).status_code, 302)
        self.assertEqual(list(self.lineage.extensions.all()), [self.world])


@override_settings(OPENAI_API_KEY="test-key")
class HomebrewBadObjectIdTests(TestCase):
    """Malformed object ids are "not found", not a server error."""

    POST_URLS = (
        "update_homebrew",
        "translate_homebrew",
        "generate_homebrew_image",
        "keep_homebrew",
        "accept_homebrew",
    )

    def setUp(self):
        from apps.armory.models import Item, ItemType

        curator = User.objects.create_user("curator", is_staff=True)
        curator.profile.may_use_ai = True
        curator.profile.save()
        self.client.force_login(curator)
        self.item = Item.objects.create(
            name_de="Seil",
            type=ItemType.objects.create(name_de="Gear"),
            weight=1,
            price=1,
            is_homebrew=True,
        )

    def test_edit_form_with_malformed_object_id_is_not_found(self):
        url = reverse("curators_desk:update_homebrew")
        for data in (
            {"object_id": "abc"},
            {"object_id": "1.5"},
            {"object_id": ""},
            {},
        ):
            with self.subTest(data=data):
                response = self.client.get(url, {"model_name": "Item", **data})

                self.assertEqual(response.status_code, 404)

    def test_actions_with_malformed_object_id_are_not_found(self):
        for name in self.POST_URLS:
            for data in ({"object_id": "abc"}, {"object_id": ""}, {}):
                with self.subTest(name=name, data=data):
                    response = self.client.post(
                        reverse(f"curators_desk:{name}"), {"model_name": "Item", **data}
                    )

                    self.assertEqual(response.status_code, 404)
        self.item.refresh_from_db()
        self.assertTrue(self.item.is_homebrew)
        self.assertFalse(self.item.keep_as_homebrew)

    def test_numeric_object_id_still_works(self):
        url = reverse("curators_desk:update_homebrew")

        response = self.client.get(
            url, {"model_name": "Item", "object_id": self.item.pk}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["object"], self.item)

        response = self.client.post(
            reverse("curators_desk:keep_homebrew"),
            {"model_name": "Item", "object_id": self.item.pk},
        )
        self.assertEqual(response.status_code, 204)
        self.item.refresh_from_db()
        self.assertTrue(self.item.keep_as_homebrew)


class CreateMasterPlotTests(TestCase):
    """Staff create an empty, private master plot on the curators desk."""

    Plot = Plot

    @classmethod
    def setUpTestData(cls):
        cls.curator = User.objects.create_user("new-master-curator", is_staff=True)
        cls.player = User.objects.create_user("new-master-player")
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="new-epoch", type="e"
        )
        cls.other_epoch = Extension.objects.create(
            name_de="Other epoch", identifier="new-other-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="new-world", type="w"
        )
        cls.extension = Extension.objects.create(
            name_de="Magic", identifier="new-magic", type="x"
        )
        cls.fixed_extension = Extension.objects.create(
            name_de="Fixed", identifier="new-fixed", type="x"
        )
        cls.fixed_world = Extension.objects.create(
            name_de="Fixed world",
            identifier="new-fixed-world",
            type="w",
            fixed_epoch=cls.epoch,
        )
        cls.fixed_world.fixed_extensions.add(cls.fixed_extension)
        cls.url = reverse("curators_desk:create_master_plot")

    def setUp(self):
        self.client.force_login(self.curator)

    def data(self, **overrides):
        return {
            "name": "Sunken temple",
            "world_extension": self.world.pk,
            "epoch_extension": self.epoch.pk,
            "extensions": [self.extension.pk],
            "language": "en",
            **overrides,
        }

    def test_tab_offers_the_new_master_button(self):
        response = self.client.get(
            reverse("curators_desk:master_plots"), HTTP_ACCEPT_LANGUAGE="en"
        )

        self.assertContains(response, f'data-modal-url="{self.url}"')
        self.assertContains(response, "New master plot")
        self.assertContains(response, "Create one with “New master plot”")

    def test_modal_shows_the_form(self):
        response = self.client.get(self.url, HTTP_ACCEPT_LANGUAGE="en")

        self.assertContains(response, f'hx-post="{self.url}"')
        for field in ("name", "world_extension", "epoch_extension", "extensions"):
            self.assertContains(response, f'name="{field}"')

    def test_non_staff_cannot_open_or_post(self):
        self.client.force_login(self.player)

        self.assertIn(self.client.get(self.url).status_code, (302, 403))
        self.assertIn(self.client.post(self.url, self.data()).status_code, (302, 403))
        self.client.logout()
        self.assertIn(self.client.post(self.url, self.data()).status_code, (302, 403))
        self.assertFalse(self.Plot.objects.exists())

    def test_create_makes_an_empty_private_master_and_opens_its_editor(self):
        response = self.client.post(self.url, self.data(), HTTP_HX_REQUEST="true")

        master = self.Plot.objects.get()
        editor = reverse("curators_desk:master_plot", kwargs={"pk": master.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Redirect"], editor)
        self.assertTrue(master.is_master)
        self.assertTrue(master.is_homebrew)
        self.assertIsNone(master.homebrew_campaign)
        self.assertEqual(master.created_by, self.curator)
        self.assertEqual(master.name, "Sunken temple")
        self.assertEqual(master.world_extension, self.world)
        self.assertEqual(master.epoch_extension, self.epoch)
        self.assertEqual(master.language, "en")
        self.assertEqual(master.player_abstract, "")
        self.assertEqual(master.gm_description, "")
        self.assertQuerySetEqual(master.extensions.all(), [self.extension])
        self.assertFalse(master.plotelement_set.exists())

    def test_create_without_htmx_redirects_to_the_editor(self):
        response = self.client.post(self.url, self.data())

        master = self.Plot.objects.get()
        self.assertRedirects(
            response,
            reverse("curators_desk:master_plot", kwargs={"pk": master.pk}),
            fetch_redirect_response=False,
        )

    def test_world_with_fixed_epoch_and_extensions_overrides_the_choice(self):
        self.client.post(
            self.url,
            self.data(
                world_extension=self.fixed_world.pk,
                epoch_extension=self.other_epoch.pk,
            ),
        )

        master = self.Plot.objects.get()
        self.assertEqual(master.epoch_extension, self.epoch)
        self.assertQuerySetEqual(master.extensions.all(), [self.fixed_extension])

    def test_world_with_fixed_epoch_needs_no_epoch(self):
        self.client.post(
            self.url, self.data(world_extension=self.fixed_world.pk, epoch_extension="")
        )

        self.assertEqual(self.Plot.objects.get().epoch_extension, self.epoch)

    def test_invalid_input_shows_errors_and_creates_nothing(self):
        for field in ("name", "world_extension", "epoch_extension"):
            with self.subTest(field=field):
                response = self.client.post(
                    self.url,
                    self.data(**{field: ""}),
                    HTTP_HX_REQUEST="true",
                    HTTP_ACCEPT_LANGUAGE="en",
                )

                self.assertEqual(response.status_code, 200)
                self.assertNotIn("HX-Redirect", response)
                self.assertIn(field, response.context["form"].errors)
                self.assertContains(response, "This field is required.")
        self.assertFalse(self.Plot.objects.exists())

    def test_missing_world_and_epoch_both_show_errors(self):
        response = self.client.post(
            self.url, self.data(world_extension="", epoch_extension="")
        )

        errors = response.context["form"].errors
        self.assertIn("world_extension", errors)
        self.assertEqual(len(errors["epoch_extension"]), 1)
        self.assertFalse(self.Plot.objects.exists())

    def test_new_master_works_in_the_editor_and_the_tab(self):
        self.client.post(self.url, self.data())
        master = self.Plot.objects.get()

        editor = self.client.get(
            reverse("curators_desk:master_plot", kwargs={"pk": master.pk})
        )
        tab = self.client.get(
            reverse("curators_desk:master_plots"), HTTP_ACCEPT_LANGUAGE="en"
        )

        self.assertEqual(editor.status_code, 200)
        self.assertContains(
            editor, reverse("table:create_master_table", kwargs={"pk": master.pk})
        )
        for name in ("plots:xhr_master_plot_view", "plots:xhr_master_plot_register"):
            with self.subTest(name=name):
                url = reverse(name, kwargs={"plot_pk": master.pk})
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertContains(tab, "Sunken temple")
        self.assertContains(tab, "Private")
        self.assertEqual(tab.context["masters"][0].adoption_count, 0)

    def test_published_new_master_is_available_to_players(self):
        self.client.post(self.url, self.data())
        master = self.Plot.objects.get()
        self.assertNotIn(master, self.Plot.objects.available_to(self.player))

        self.client.post(
            reverse("plots:toggle_master_published", kwargs={"pk": master.pk})
        )

        self.assertIn(master, self.Plot.objects.available_to(self.player))


class MasterPlotLoreTests(TestCase):
    """Staff manage a master's plot lore on its editor: foes, items and more."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.homebrew.models import make_lore

        cls.curator = User.objects.create_user("lore-curator", is_staff=True)
        cls.player = User.objects.create_user("lore-player")
        cls.epoch = Extension.objects.create(
            name_de="Epoche", identifier="lore-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="Welt", identifier="lore-world", type="w"
        )
        cls.foe_type = FoeType.objects.create(name_de="Geister", name_en="Spirits")
        cls.item_type = ItemType.objects.create(name_de="Kram", name_en="Gear")
        cls.master = Plot.objects.create(
            name="Haunted mill",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.curator,
        )
        cls.other_master = Plot.objects.create(
            name="Other master",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.curator,
        )
        cls.element = PlotElement.objects.create(plot=cls.master, name="Mill pond")
        cls.canon_foe = Foe.objects.create(name_de="Wolf", type=cls.foe_type)
        cls.canon_foe.extensions.add(cls.world)
        cls.lore_foe = make_lore(
            Foe.objects.create(name_de="Müllergeist", type=cls.foe_type), cls.master
        )
        cls.foreign_lore_foe = make_lore(
            Foe.objects.create(name_de="Fremdgeist", type=cls.foe_type),
            cls.other_master,
        )
        cls.lore_item = make_lore(
            Item.objects.create(
                name_de="Mühlstein", type=cls.item_type, weight=1, price=1
            ),
            cls.master,
        )
        currency = CurrencyMap.objects.create(name="Coins")
        cls.npc = Character.objects.create(
            name="Miller",
            created_by=cls.curator,
            plot=cls.master,
            pronoun=Pronoun.objects.create(nominative_de="er", dative_de="ihm"),
            lineage=Lineage.objects.create(name_de="Mensch"),
            currency_map=currency,
        )
        cls.element.npc.add(cls.npc)
        cls.campaign = Campaign.objects.create(
            name="Campaign",
            created_by=cls.curator,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=currency,
        )
        cls.campaign_plot = cls.campaign.get_or_create_plot()
        cls.campaign_element = PlotElement.objects.create(
            plot=cls.campaign_plot, name="Camp"
        )

    def setUp(self):
        self.client.force_login(self.curator)

    def url(self, name, **kwargs):
        return reverse(f"curators_desk:{name}", kwargs={"pk": self.master.pk, **kwargs})

    def foe_data(self, **overrides):
        return {
            "name_de": "Mühlengeist",
            "name_en": "Mill ghost",
            "type": self.foe_type.pk,
            "short_description_de": "Nass",
            "short_description_en": "Wet",
            "health": 9,
            "movement": 4,
            "strength": 2,
            "dexterity": 3,
            "mind": 4,
            "actions": 2,
            "stress_test_succeeded_stress": 1,
            "stress_test_failed_stress": 2,
            "actions-TOTAL_FORMS": 1,
            "actions-INITIAL_FORMS": 0,
            "actions-0-name_de": "Klammern",
            "actions-0-name_en": "Cling",
            "actions-0-skill": 5,
            "actions-0-effect_de": "Hält fest",
            "actions-0-effect_en": "Holds on",
            **overrides,
        }

    def item_data(self, **overrides):
        return {
            "name_de": "Mehlsack",
            "name_en": "Flour sack",
            "description_de": "Schwer",
            "description_en": "Heavy",
            "rarity": "c",
            "type": self.item_type.pk,
            "weight": 2,
            "price": 3,
            "concealment": 0,
            **overrides,
        }

    def lore_urls(self):
        foe = {"object_type": "foe", "lore_pk": self.lore_foe.pk}
        return [
            self.url("master_plot_lore"),
            self.url("create_master_plot_lore", object_type="foe"),
            self.url("update_master_plot_lore", **foe),
            self.url("delete_master_plot_lore", **foe),
        ]

    def test_editor_shows_the_masters_lore_and_create_buttons(self):
        editor = self.client.get(
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )
        # The lore tab loads its section when it is opened.
        self.assertContains(editor, "Plot lore")
        self.assertContains(
            editor,
            reverse("curators_desk:master_plot_lore", kwargs={"pk": self.master.pk}),
        )

        response = self.client.get(
            reverse("curators_desk:master_plot_lore", kwargs={"pk": self.master.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertContains(response, "Müllergeist")
        self.assertContains(response, "Mühlstein")
        self.assertNotContains(response, "Fremdgeist")
        for object_type in ("foe", "item"):
            self.assertContains(
                response, self.url("create_master_plot_lore", object_type=object_type)
            )
        self.assertContains(
            response,
            self.url(
                "update_master_plot_lore", object_type="foe", lore_pk=self.lore_foe.pk
            ),
        )

    def test_non_staff_are_turned_away_from_every_lore_url(self):
        self.client.force_login(self.player)

        for url in self.lore_urls():
            with self.subTest(url=url):
                self.assertIn(self.client.get(url).status_code, (302, 403))
                self.assertIn(
                    self.client.post(url, self.foe_data()).status_code, (302, 403)
                )
        self.assertTrue(Foe.objects.filter(pk=self.lore_foe.pk).exists())
        self.assertFalse(Foe.objects.filter(name_de="Mühlengeist").exists())

    def test_staff_open_every_lore_url(self):
        for url in self.lore_urls():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_create_foe_makes_lore_of_the_master_with_actions(self):
        response = self.client.post(
            self.url("create_master_plot_lore", object_type="foe"), self.foe_data()
        )

        self.assertRedirects(
            response,
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk}),
            fetch_redirect_response=False,
        )
        foe = Foe.objects.get(name_de="Mühlengeist")
        self.assertTrue(foe.is_lore)
        self.assertEqual(foe.homebrew_plot, self.master)
        self.assertIsNone(foe.homebrew_campaign)
        self.assertEqual(foe.created_by, self.curator)
        self.assertEqual(foe.name_en, "Mill ghost")
        self.assertEqual(foe.health, 9)
        self.assertCountEqual(foe.extensions.all(), [self.world, self.epoch])
        action = foe.foeaction_set.get()
        self.assertEqual((action.name_en, action.effect_en), ("Cling", "Holds on"))
        self.assertFalse(foe.plotelement_set.exists())

    def test_create_item_makes_lore_of_the_master(self):
        self.client.post(
            self.url("create_master_plot_lore", object_type="item"), self.item_data()
        )

        item = Item.objects.get(name_de="Mehlsack")
        self.assertEqual(item.homebrew_plot, self.master)
        self.assertTrue(item.is_homebrew)
        self.assertEqual(item.name_en, "Flour sack")
        self.assertIn(item, Item.objects.lore(self.master))
        self.assertNotIn(item, Item.objects.homebrew(campaign=self.campaign))

    def test_create_foe_from_an_element_links_it_there(self):
        url = self.url("create_master_plot_lore", object_type="foe")

        self.client.post(f"{url}?element={self.element.pk}", self.foe_data())

        foe = Foe.objects.get(name_de="Mühlengeist")
        self.assertIn(foe, self.element.foes.all())
        self.assertFalse(self.element.plotelementfoe_set.get(foe=foe).is_visible)

    def test_create_refuses_an_element_of_another_plot(self):
        url = self.url("create_master_plot_lore", object_type="foe")

        response = self.client.post(
            f"{url}?element={self.campaign_element.pk}", self.foe_data()
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(Foe.objects.filter(name_de="Mühlengeist").exists())

    def test_invalid_lore_form_shows_errors_and_creates_nothing(self):
        response = self.client.post(
            self.url("create_master_plot_lore", object_type="foe"),
            self.foe_data(name_de="", type=""),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("name_de", response.context["form"].errors)
        self.assertIn("type", response.context["form"].errors)
        self.assertEqual(Foe.objects.lore(self.master).count(), 1)

    def test_only_foes_and_items_are_created_here(self):
        for object_type in ("weapon", "nonsense"):
            with self.subTest(object_type=object_type):
                url = self.url("create_master_plot_lore", object_type=object_type)
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_edit_changes_the_lore_object_and_its_actions(self):
        action = FoeAction.objects.create(
            foe=self.lore_foe, name_de="Heulen", skill=4, effect_de="Laut"
        )
        url = self.url(
            "update_master_plot_lore", object_type="foe", lore_pk=self.lore_foe.pk
        )

        response = self.client.post(
            url,
            self.foe_data(
                name_de="Müllergeist",
                name_en="Miller's ghost",
                **{
                    "actions-INITIAL_FORMS": 1,
                    "actions-0-id": action.pk,
                    "actions-0-foe": self.lore_foe.pk,
                    "actions-0-name_de": "Heulen",
                    "actions-0-DELETE": "on",
                },
            ),
        )

        self.assertEqual(response.status_code, 302)
        self.lore_foe.refresh_from_db()
        self.assertEqual(self.lore_foe.name_en, "Miller's ghost")
        self.assertTrue(self.lore_foe.is_lore)
        self.assertFalse(self.lore_foe.foeaction_set.exists())

    def test_edit_and_delete_refuse_objects_that_are_not_this_masters_lore(self):
        for foe in (self.foreign_lore_foe, self.canon_foe):
            for name in ("update_master_plot_lore", "delete_master_plot_lore"):
                with self.subTest(foe=foe.name_de, name=name):
                    url = self.url(name, object_type="foe", lore_pk=foe.pk)

                    self.assertEqual(self.client.get(url).status_code, 404)
                    self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(Foe.objects.filter(pk=self.foreign_lore_foe.pk).count(), 1)

    def test_delete_removes_the_lore_and_its_links(self):
        self.element.foes.add(self.lore_foe)
        url = self.url(
            "delete_master_plot_lore", object_type="foe", lore_pk=self.lore_foe.pk
        )

        modal = self.client.get(url, HTTP_ACCEPT_LANGUAGE="en")
        response = self.client.post(url)

        self.assertContains(modal, "Campaigns that adopted the master keep")
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Foe.objects.filter(pk=self.lore_foe.pk).exists())
        self.assertFalse(self.element.foes.exists())

    def test_master_element_foe_picker_offers_lore_and_world_foes(self):
        response = self.client.get(
            reverse("plots:select_plot_foe", kwargs={"pk": self.element.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertEqual(response.context["lore_foes"], [self.lore_foe])
        self.assertIn(self.canon_foe, response.context["foes"])
        self.assertNotIn(self.foreign_lore_foe, response.context["foes"])
        url = self.url("create_master_plot_lore", object_type="foe")
        self.assertContains(response, f"{url}?element={self.element.pk}")

    def test_master_links_its_own_lore_foe_but_not_another_masters(self):
        def assign(foe):
            return self.client.post(
                reverse(
                    "plots:assign_plot_foe",
                    kwargs={"pk": self.element.pk, "foe_pk": foe.pk},
                )
            )

        assign(self.lore_foe)

        self.assertEqual(assign(self.foreign_lore_foe).status_code, 404)
        self.assertEqual(list(self.element.foes.all()), [self.lore_foe])

    def test_campaign_plot_offers_no_master_lore(self):
        foes = Foe.objects.for_plot(self.campaign_plot)

        self.assertIn(self.canon_foe, foes)
        self.assertNotIn(self.lore_foe, foes)
        self.assertNotIn(
            self.lore_foe, Foe.objects.linkable_by_plot(self.campaign_plot)
        )

    def test_master_npc_pickers_offer_the_masters_lore(self):
        for object_type, lore in (("foe", self.lore_foe), ("item", self.lore_item)):
            with self.subTest(object_type=object_type):
                response = self.client.get(
                    reverse(
                        "characters:xhr_character_objects",
                        kwargs={"pk": self.npc.pk, "object_type": object_type},
                    )
                )

                homebrew = response.context["character_object"].get_homebrew_qs()
                self.assertEqual(list(homebrew), [lore])


class LoreFormLabelTests(TestCase):
    """The lore foe form and its action formset label both languages alike."""

    def labels(self, language):
        from apps.curators_desk.lore import lore_form, lore_formset

        with translation.override(language):
            form = lore_form(Foe)
            actions = lore_formset(Foe)
            return (
                [str(form.fields[name].label) for name in ("name_de", "name_en")],
                [
                    str(actions.forms[0].fields[name].label)
                    for name in ("name_de", "name_en")
                ],
                str(actions.empty_form.fields["effect_en"].label),
            )

    def test_labels_follow_the_active_language_of_each_request(self):
        self.assertEqual(
            self.labels("en"),
            (
                ["Name (German)", "Name (English)"],
                ["Name (German)", "Name (English)"],
                "Effect (English)",
            ),
        )
        self.assertEqual(
            self.labels("de"),
            (
                ["Name (Deutsch)", "Name (Englisch)"],
                ["Name (Deutsch)", "Name (Englisch)"],
                "Effekt (Englisch)",
            ),
        )


class MasterPlotCanonPanelTests(CanonTestCase):
    """The "Canon from this plot" panel of the master editor and its confirm modal."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with patch(TRANSLATOR, side_effect=echo_english):
            cls.master = cls.plot.make_master(
                cls.game_master, canon=flatten(plot_homebrew(cls.plot))
            )

    def setUp(self):
        self.client.force_login(self.game_master)

    def confirm_url(self):
        return reverse(
            "curators_desk:master_plot_canon_to_lore", kwargs={"pk": self.master.pk}
        )

    def test_the_editor_shows_the_panel_with_the_canon(self):
        response = self.client.get(
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertContains(response, "data-master-canon-panel")
        self.assertContains(response, "Canon from this plot")
        self.assertContains(response, 'data-hash="canon"')
        self.assertContains(response, f'value="rules.foe:{self.foe.pk}"')
        self.assertContains(response, "curators_desk/js/canon_to_lore.js")

    def test_the_confirm_modal_says_what_happens(self):
        response = self.client.get(
            f"{self.confirm_url()}?object=rules.foe:{self.foe.pk}"
            f"&object=rules.foe:{self.unused_foe.pk}",
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertContains(response, "data-canon-to-lore-object", count=1)
        self.assertContains(response, "Moorgeist")
        self.assertContains(response, "becomes homebrew of Source campaign again")
        self.assertContains(response, f'value="rules.foe:{self.foe.pk}"')
        self.assertContains(response, "No campaign adopted it yet.")

    def test_the_confirm_modal_names_the_adopting_campaigns(self):
        adopter = self.create_campaign("Lanterns in the Fog", self.game_master)
        self.master.clone(campaign=adopter)

        response = self.client.get(
            f"{self.confirm_url()}?object=rules.foe:{self.foe.pk}",
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertIn(
            "Adopting campaigns: Lanterns in the Fog",
            " ".join(strip_tags(response.content.decode()).split()),
        )

    def test_posting_turns_the_canon_into_lore(self):
        response = self.client.post(
            self.confirm_url(), {"object": [f"rules.foe:{self.foe.pk}"]}
        )

        self.assertEqual(response.status_code, 302)
        lore = self.master.lore()[Foe].get()
        self.assertEqual(lore.copied_from, self.foe)
        self.foe.refresh_from_db()
        self.assertTrue(self.foe.is_homebrew)

    def test_unknown_objects_change_nothing(self):
        response = self.client.post(
            self.confirm_url(), {"object": [f"rules.foe:{self.canon_foe.pk}", "x"]}
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.master.lore()[Foe].exists())

    def test_only_staff_may_use_it(self):
        self.client.force_login(self.player)

        response = self.client.post(
            self.confirm_url(), {"object": [f"rules.foe:{self.foe.pk}"]}
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.master.lore()[Foe].exists())
