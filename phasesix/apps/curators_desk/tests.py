import base64
import io
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation
from django.utils.html import escape
from PIL import Image

from apps.armory.models import Item, ItemType, ProtectionType
from apps.characters.models import Character, Pronoun
from apps.curators_desk.lore import master_canon_groups
from apps.plots.canon import flatten, plot_homebrew, plot_npcs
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
from apps.table_phasesix.tests.utils import make_table
from apps.worlds.models import World
from phasesix.ai import parse_json_object
from phasesix.test_utils import formset_data


def master_world(extension, **fields):
    """A public community master world bringing ``extension``, for the master
    plot world choices (``apps.plots.forms.master_world_extensions``)."""
    fields.setdefault("visibility", World.Visibility.PUBLIC)
    return World.objects.create(
        name_de=extension.name_de,
        brand_name_de=extension.name_de,
        slug=extension.identifier,
        extension=extension,
        is_master_world=True,
        **fields,
    )


class CuratorsDeskAccessTests(TestCase):
    STAFF_ONLY_URLS = (
        "roll_statistics",
        "template_statistics",
        "templates_by_id",
        "translation_status",
        "review_homebrew",
    )

    def setUp(self):
        self.player = User.objects.create_user("player")
        self.client.force_login(self.player)

    def test_staff_can_open_every_curators_desk_page(self):
        # Every curators' desk URL turns players and visitors away.
        from django.urls.converters import IntConverter

        from apps.curators_desk.urls import urlpatterns

        for pattern in urlpatterns:
            kwargs = {
                name: 1 if isinstance(converter, IntConverter) else "foe"
                for name, converter in pattern.pattern.converters.items()
            }
            url = reverse(f"curators_desk:{pattern.name}", kwargs=kwargs)
            for logged_in in (True, False):
                if not logged_in:
                    self.client.logout()
                with self.subTest(url=url, logged_in=logged_in):
                    self.assertEqual(self.client.get(url).status_code, 302)
                    self.assertEqual(self.client.post(url).status_code, 302)
            self.client.force_login(self.player)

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

    def test_folds_entries_beyond_the_top_ranks(self):
        from apps.curators_desk.views import RollStatisticsView

        with patch.object(RollStatisticsView, "top_count", 2):
            response, (attributes, skills, weapons, _spells) = self.get_categories()

        # Rolls count under the German and the English name.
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
            [("Kurzschwert", 3), ("Dolch", 2)],
        )
        self.assertEqual(
            [(e["rank"], str(e["object"])) for e in weapons["more"]], [(3, "Keule")]
        )
        self.assertContains(response, "1 weiteren gewürfelten Eintrag zeigen")

        # Session, user, four categories and one grouped roll count.
        url = reverse("curators_desk:roll_statistics")
        with self.assertNumQueries(7):
            self.client.get(url)
        for index in range(10):
            self.create_weapon(f"Speer {index}", f"Spear {index}")
        with self.assertNumQueries(7):
            response = self.client.get(url)
        self.assertEqual(response.context["object_list"][2]["object_count"], 13)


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

    def test_the_image_prompt_follows_the_objects_world(self):
        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.rules.models import Extension
        from apps.worlds.models import World

        buffer = io.BytesIO()
        Image.new("RGB", (4, 4), "#3b5a7a").save(buffer, "PNG")
        png = base64.b64encode(buffer.getvalue()).decode()

        def prompt():
            with patch("phasesix.ai.OpenAI") as openai:
                openai.return_value.images.generate.return_value = SimpleNamespace(
                    data=[SimpleNamespace(b64_json=png)]
                )
                self.post("generate_homebrew_image", {f"{self.prefix}-name_en": "Rope"})
            return openai.return_value.images.generate.call_args.kwargs["prompt"]

        # Without a world: the item alone.
        self.assertTrue(prompt().startswith("Create a square (1:1) illustration"))
        # The world of its world extension: that world's image prompt first.
        world_extension = Extension.objects.create(
            name_de="Welt", identifier="ai-world", type="w"
        )
        World.objects.create(
            name_de="Welt",
            slug="ai-world",
            extension=world_extension,
            image_prompt="Ink and ember.",
        )
        self.item.extensions.add(world_extension)
        text = prompt()
        self.assertTrue(
            text.startswith('Follow the image style guide of the world "Welt"')
        )
        self.assertLess(text.index("Ink and ember."), text.index("Rope"))
        # A campaign's homebrew: the campaign's own world comes first.
        own = World.objects.create(
            name_de="Moor", slug="ai-moor", image_prompt="Watercolour moor."
        )
        self.item.homebrew_campaign = Campaign.objects.create(
            name="Moor",
            created_by=User.objects.create_user("ai-gm"),
            world=own,
            world_extension=world_extension,
            epoch_extension=Extension.objects.create(
                name_de="Epoche", identifier="ai-epoch", type="e"
            ),
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        self.item.save()
        text = prompt()
        self.assertIn("Watercolour moor.", text)
        self.assertNotIn("Ink and ember.", text)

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

    def test_extension_filter_limits_the_templates(self):
        from apps.rules.models import (
            CHARACTER_ASPECT_CHOICES,
            Template,
            TemplateModifier,
        )

        # Without a filter, attribute rows aggregate modifiers and templates.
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
        # Entries without modifiers are listed as unserved.
        unused = self.rows(response)["Unused"]
        self.assertEqual((unused["count"], unused["sum"]), (0, 0))
        self.assertIsNone(unused["min"])
        self.assertIsNone(unused["max"])
        self.assertEqual(response.context["unserved_count"], 1)

        response = self.get(section="attributes", e=self.extension.id)

        self.assertEqual(response.context["active_extension"], self.extension)
        strength = self.rows(response)["Strength"]
        self.assertEqual(strength["count"], 1)
        self.assertEqual(strength["template_ids"], [self.brawler.id])
        self.assertEqual(self.rows(response)["Wits"]["count"], 0)

        # Invalid parameters fall back to the aspects section and the sum sort.
        response = self.get(section="bogus", sort="bogus", dir="up", e="abc")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["section"], "aspects")
        self.assertEqual(response.context["sort"], "sum")
        self.assertEqual(response.context["direction"], "desc")
        self.assertIsNone(response.context["active_extension"])
        rows = self.rows(response)
        self.assertEqual(len(rows), len(CHARACTER_ASPECT_CHOICES))
        self.assertEqual(rows["Max health"]["sum"], 3)

        # The query count does not grow with the templates.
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

    def test_sort_by_name(self):
        response = self.get(section="attributes", sort="name")

        self.assertEqual(self.names(response), ["Strength", "Unused", "Wits"])
        self.assertEqual(response.context["direction"], "asc")
        # The default sort is the sum, descending.
        response = self.get(section="attributes")
        self.assertEqual(self.names(response), ["Strength", "Wits", "Unused"])
        # Ascending puts missing values last.
        response = self.get(section="attributes", sort="max", dir="asc")
        self.assertEqual(self.names(response), ["Wits", "Strength", "Unused"])
        # The active sort header toggles its direction.
        response = self.get(section="attributes", sort="max", dir="desc")
        columns = {column["key"]: column for column in response.context["columns"]}
        self.assertEqual(columns["max"]["aria_sort"], "descending")
        self.assertEqual(columns["max"]["next_dir"], "asc")
        self.assertEqual(columns["min"]["aria_sort"], "none")
        self.assertEqual(columns["min"]["next_dir"], "desc")
        self.assertEqual(columns["name"]["next_dir"], "asc")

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
        response = self.client.get(reverse("curators_desk:templates_by_id"))
        self.assertEqual(list(response.context["templates"]), [])


class ParseJsonObjectTests(SimpleTestCase):
    def test_strict_mode_rejects_trailing_commas(self):
        self.assertEqual(parse_json_object('Sure! {"a": 1} Done.'), {"a": 1})
        with self.assertRaises(ValueError):
            parse_json_object('{"a": [1, 2,],}')

    def test_tolerant_mode_unwraps_fences_and_trailing_commas(self):
        text = 'Result:\n```json\n{"a": [1, 2,],}\n```'

        self.assertEqual(parse_json_object(text, tolerant=True), {"a": [1, 2]})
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
        from apps.homebrew.models import make_lore
        from apps.plots.models import Plot
        from apps.rules.models import Extension

        self.assertEqual(self.pane().context["homebrew_tables"], [])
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
        # Plot lore is not queued.
        make_lore(self.create_item("Moorlaterne"), master)
        self.create_item("Seil")
        self.create_item("Fackel")
        self.create_item("Kiste", keep_as_homebrew=True)
        self.create_item("Laterne", is_homebrew=False)

        with CaptureQueriesContext(connection) as two:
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
        # The edit forms load lazily, so the queries do not grow with the entries.
        self.assertNotContains(response, "<form")
        self.create_item("Eimer")
        self.create_item("Leiter")
        with CaptureQueriesContext(connection) as four:
            self.pane()
        self.assertEqual(len(four), len(two))

    def test_edit_form_rejects_unknown_objects(self):
        url = reverse("curators_desk:update_homebrew")
        item = self.create_item("Seil")

        response = self.client.get(url, {"model_name": "Item", "object_id": item.pk})

        rows = response.context["object"].review_field_rows
        pairs = [
            (german.name, english.name) for german, english, _wide in rows if english
        ]
        self.assertIn(("name_de", "name_en"), pairs)
        self.assertIn(("description_de", "description_en"), pairs)
        # Short fields share a row, long ones span the panel.
        wide = {field.name: is_wide for field, _english, is_wide in rows}
        self.assertFalse(wide["weight"])
        self.assertTrue(wide["extensions"])

        self.assertEqual(
            self.client.get(url, {"model_name": "Item", "object_id": 0}).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(url, {"model_name": "User", "object_id": 1}).status_code,
            400,
        )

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

        # Accepting the last entry clears the section and the summary.
        last = Item.objects.get(name_de="Fackel")
        response = self.client.post(
            reverse("curators_desk:update_homebrew"),
            {**self.form_data(last, name_en="Torch"), "post_save_action": "accept"},
        )
        last.refresh_from_db()
        self.assertFalse(last.is_homebrew)
        self.assertEqual(last.name_en, "Torch")
        self.assertEqual(list(response.context["table"]["objects"]), [])
        self.assertEqual(response.context["oob_summary"]["total"], 0)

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
            # Kept earlier, accepted now: it is no longer kept as homebrew.
            # Keeping keeps the homebrew.
            for action, kept, homebrew in (
                ("accept", True, False),
                ("keep", False, True),
            ):
                with self.subTest(path=path.__name__, action=action):
                    item = self.create_item(keep_as_homebrew=kept)

                    self.assertLess(path(item, action).status_code, 300)

                    item.refresh_from_db()
                    self.assertEqual(item.is_homebrew, homebrew)
                    self.assertEqual(item.keep_as_homebrew, homebrew)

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
        master_world(cls.other_world)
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
        element.handouts.add(
            Handout.objects.create(plot=element.plot, name="Letter", description=".")
        )
        element.locations.add(
            Location.objects.create(plot=element.plot, name="Hall", description=".")
        )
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
        from apps.armory.models import Item, ItemType

        self.master = self.plot.make_master(self.curator, name="Manor master")
        self.master_element = self.master.plotelement_set.get()
        self.lore_item = Item.objects.create(
            name_de="Manor key",
            rules_de="Opens the [[manor|Manor]].",
            type=ItemType.objects.create(name_de="Keys"),
            weight=0,
            price=0,
            is_homebrew=True,
            homebrew_plot=self.master,
        )
        self.client.force_login(self.curator)

    def master_urls(self):
        location = self.master_element.locations.get()
        npc = self.master_element.npc.get()
        return [
            ("curators_desk:master_plots", {}),
            ("curators_desk:play_order", {"extension_pk": self.world.pk}),
            ("curators_desk:play_order_sidebar", {"extension_pk": self.world.pk}),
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
            (
                "plots:xhr_master_plot_sidebar",
                {"plot_pk": self.master.pk, "kind": "item", "pk": self.lore_item.pk},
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
        # The master NPC sidebar embeds the character panel with game values.
        npc = self.master_element.npc.get()
        response = self.client.get(
            reverse(
                "plots:xhr_master_plot_sidebar",
                kwargs={"plot_pk": self.master.pk, "kind": "npc", "pk": npc.pk},
            )
        )
        self.assertTrue(response.context["show_game_values"])
        panel_url = reverse("table:character_panel", kwargs={"pk": npc.pk})
        # In an iframe: the curators desk page has no campaign socket, the panel
        # page has its own, so its rolls (the custom roll too) go out (SB1).
        self.assertContains(
            response,
            f'<iframe class="character-panel-embed-frame" src="{panel_url}?toasts=1"',
        )
        self.assertEqual(self.client.get(f"{panel_url}?toasts=1").status_code, 200)
        for fragment in ("status", "character", "combat", "gear", "notes"):
            with self.subTest(fragment=fragment):
                url = reverse(
                    "characters:xhr_detail_fragment",
                    kwargs={"pk": npc.pk, "fragment_template": fragment},
                )
                self.assertEqual(self.client.get(url).status_code, 200)
        # The item sidebar shows the item's rules and opens the master's own
        # lore only.
        from apps.armory.models import Item

        url = reverse(
            "plots:xhr_master_plot_sidebar",
            kwargs={
                "plot_pk": self.master.pk,
                "kind": "item",
                "pk": self.lore_item.pk,
            },
        )
        self.assertContains(self.client.get(url), "Opens the Manor.")
        foreign = Item.objects.create(
            name_de="Campaign key",
            type=self.lore_item.type,
            weight=0,
            price=0,
            is_homebrew=True,
            homebrew_campaign=self.campaign,
        )
        url = reverse(
            "plots:xhr_master_plot_sidebar",
            kwargs={"plot_pk": self.master.pk, "kind": "item", "pk": foreign.pk},
        )
        self.assertEqual(self.client.get(url).status_code, 404)
        # Master URLs do not open campaign plots.
        for name in ("curators_desk:master_plot", "plots:xhr_master_plot_view"):
            key = "pk" if name.startswith("curators") else "plot_pk"
            with self.subTest(name=name):
                url = reverse(name, kwargs={key: self.plot.pk})

                self.assertEqual(self.client.get(url).status_code, 404)

        # Players are turned away from every master URL.
        self.client.force_login(self.player)
        for name, kwargs in self.master_urls():
            with self.subTest(name=name, kwargs=kwargs, user="player"):
                url = reverse(name, kwargs=kwargs)

                self.assertIn(self.client.get(url).status_code, (302, 403))
                self.assertIn(self.client.post(url).status_code, (302, 403))
        for name, kwargs, data in self.master_field_urls():
            with self.subTest(name=name, user="player"):
                url = reverse(name, kwargs=kwargs)

                self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertTrue(self.Plot.objects.filter(pk=self.master.pk).exists())
        self.master.refresh_from_db()
        self.assertEqual(self.master.world_extension, self.world)

    def test_staff_set_the_play_order_of_one_world(self):
        # The posted masters get the places 1 to n, the world's other masters
        # none; another world's order stays. A master of another world or one
        # named twice is refused and nothing changes.
        fields = {
            "player_abstract": "",
            "gm_description": "",
            "epoch_extension": self.epoch,
            "created_by": self.curator,
        }
        second = self.Plot.objects.create(
            name="Second", world_extension=self.world, play_order=1, **fields
        )
        third = self.Plot.objects.create(
            name="Third", world_extension=self.world, play_order=2, **fields
        )
        elsewhere = self.Plot.objects.create(
            name="Elsewhere", world_extension=self.other_world, play_order=1, **fields
        )
        url = reverse(
            "curators_desk:play_order", kwargs={"extension_pk": self.world.pk}
        )

        response = self.client.post(url, {"plot": [third.pk, self.master.pk]})

        self.assertRedirects(
            response,
            reverse("curators_desk:dashboard") + "#master-plots",
            fetch_redirect_response=False,
        )
        orders = dict(self.Plot.objects.templates().values_list("pk", "play_order"))
        self.assertEqual(
            orders,
            {self.master.pk: 2, second.pk: None, third.pk: 1, elsewhere.pk: 1},
        )
        for plots in ([elsewhere.pk], [second.pk, second.pk]):
            with self.subTest(plots=plots):
                response = self.client.post(url, {"plot": plots})

                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
                self.assertEqual(
                    dict(self.Plot.objects.templates().values_list("pk", "play_order")),
                    orders,
                )
        # The tab groups the masters by world, the worlds by name and the
        # generic world last; within a world the placed masters by place,
        # then the others by name. The generic world has no play order.
        generic = Extension.objects.create(
            name_de="Generic", identifier="master-generic", type="w"
        )
        World.objects.create(
            name_de="Generic", slug="generic", extension=generic, is_default=True
        )
        own = self.Plot.objects.create(name="Own", world_extension=generic, **fields)
        abbey = self.Plot.objects.create(
            name="abbey", world_extension=self.world, **fields
        )
        response = self.client.get(reverse("curators_desk:master_plots"))
        groups = response.context["groups"]
        self.assertEqual(response.context["master_count"], 6)
        self.assertEqual(
            [(g.world, g.masters, g.ordered_count, g.is_generic) for g in groups],
            [
                (self.other_world, [elsewhere], 1, False),
                (self.world, [third, self.master, abbey, second], 2, False),
                (generic, [own], 0, True),
            ],
        )
        # The unplaced masters of a world with an order are marked optional
        # (free order): abbey and Second, not Own in the generic world.
        self.assertContains(response, "master-plot-place is-free", count=2)

    def test_staff_sort_chronicles_in_the_world_page_sidebar(self):
        # The world page offers the sidebar to staff only. Each move saves
        # the whole order, within the ordered list and between the lists;
        # a plot of another world is refused. Non-staff, even the world's
        # author, are sent away and change nothing.
        world = World.objects.get(extension=self.other_world)
        World.objects.filter(pk=world.pk).update(created_by=self.player)
        fields = {
            "player_abstract": "",
            "gm_description": "",
            "epoch_extension": self.epoch,
            "created_by": self.curator,
            "world_extension": self.other_world,
        }
        first = self.Plot.objects.create(name="First", play_order=1, **fields)
        second = self.Plot.objects.create(name="Second", play_order=2, **fields)
        loose = self.Plot.objects.create(name="Loose", **fields)
        url = reverse(
            "curators_desk:play_order_sidebar",
            kwargs={"extension_pk": self.other_world.pk},
        )
        world_url = reverse("worlds:detail", kwargs={"slug": world.slug})

        self.assertContains(self.client.get(world_url), url)
        for plots, expected in (
            ([second.pk, first.pk], {first.pk: 2, second.pk: 1, loose.pk: None}),
            (
                [second.pk, loose.pk],
                {first.pk: None, second.pk: 1, loose.pk: 2},
            ),
        ):
            with self.subTest(plots=plots):
                response = self.client.post(url, {"plot": plots})

                self.assertEqual(response.json(), {"status": "ok"})
                orders = dict(
                    self.Plot.objects.filter(
                        world_extension=self.other_world
                    ).values_list("pk", "play_order")
                )
                self.assertEqual(orders, expected)
        response = self.client.post(url, {"plot": [self.master.pk]})
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())

        self.client.force_login(self.player)
        self.assertNotContains(self.client.get(world_url), url)
        self.assertEqual(self.client.post(url, {"plot": [first.pk]}).status_code, 302)
        self.assertEqual(
            dict(
                self.Plot.objects.filter(world_extension=self.other_world).values_list(
                    "pk", "play_order"
                )
            ),
            expected,
        )

    def test_staff_save_every_master_field_url(self):
        self.Plot.objects.filter(pk=self.master.pk).update(play_order=1)
        for name, kwargs, data in self.master_field_urls():
            with self.subTest(name=name):
                response = self.client.post(reverse(name, kwargs=kwargs), data)

                self.assertEqual(response.status_code, 200)
        # The world field moves the master, not its source plot, and the
        # master leaves its old world's play order; a save in place keeps it.
        self.master = self.Plot.objects.get(pk=self.master.pk)
        self.assertEqual(self.master.world_extension, self.other_world)
        self.assertIsNone(self.master.play_order)
        self.master.play_order = 2
        self.master.save(update_fields=["play_order"])
        self.master.save()
        self.assertEqual(self.Plot.objects.get(pk=self.master.pk).play_order, 2)
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.world_extension, self.world)
        # Editing a master element leaves the campaign plot alone, and back.
        element = self.plot.plotelement_set.get()
        for edited, untouched in (
            (self.master_element, element),
            (element, self.master_element),
        ):
            with self.subTest(edited=edited.plot.name):
                untouched_name = untouched.name
                response = self.client.post(
                    reverse(
                        "plots:inline_plot_element_field", kwargs={"pk": edited.pk}
                    ),
                    {"field": "name", "value": f"Changed in {edited.plot.name}"},
                )

                self.assertEqual(response.status_code, 200)
                edited.refresh_from_db()
                untouched.refresh_from_db()
                self.assertEqual(edited.name, f"Changed in {edited.plot.name}")
                self.assertEqual(untouched.name, untouched_name)

    def test_tab_links_the_master_table(self):

        from apps.campaigns.models import Campaign

        table = make_table(self.master, "Manor table")
        adopter = Campaign.objects.create(
            name="Adopter", created_by=self.player, **self.campaign_fields
        )
        self.master.clone(campaign=adopter, owner=self.player)

        response = self.client.get(reverse("curators_desk:master_plots"))

        # The tab lists masters only, with how often they were adopted.
        (group,) = response.context["groups"]
        self.assertEqual(group.masters, [self.master])
        self.assertEqual(group.masters[0].adoption_count, 1)

        desk_table_url = reverse(
            "curators_desk:master_table",
            kwargs={"pk": self.master.pk, "table_pk": table.pk},
        )
        self.assertEqual(group.masters[0].table_url, desk_table_url)
        self.assertContains(response, desk_table_url)
        self.assertNotContains(
            response,
            reverse("table:create_master_table", kwargs={"pk": self.master.pk}),
        )

    def test_staff_keep_pregens_on_a_master(self):
        from apps.plots.visibility import PlotContent

        register_url = reverse(
            "plots:xhr_master_plot_register", kwargs={"plot_pk": self.master.pk}
        )
        # An empty group invites the first one.
        self.assertEqual(self.client.get(register_url).context["content"].pregens, [])
        create_url = reverse("plots:create_pregen", kwargs={"plot_pk": self.master.pk})
        response = self.client.post(create_url, {"name": "Wanderer"})
        self.assertEqual(response.status_code, 302)
        pregen = self.master.pregens().get()
        npc = self.master_element.npc.get()
        switch_url = reverse(
            "plots:switch_pregen", kwargs={"plot_pk": self.master.pk, "pk": npc.pk}
        )
        self.client.force_login(self.other_curator)
        self.assertEqual(self.client.post(f"{switch_url}?to=pregen").status_code, 200)

        self.assertEqual(
            PlotContent(self.master, None, self.curator).pregens, [npc, pregen]
        )
        sidebar = reverse(
            "plots:xhr_master_plot_sidebar",
            kwargs={"plot_pk": self.master.pk, "kind": "pregen", "pk": pregen.pk},
        )
        self.assertEqual(self.client.get(sidebar).status_code, 200)
        self.client.force_login(self.player)
        for url, method in (
            (create_url, self.client.post),
            (sidebar, self.client.get),
            (f"{switch_url}?to=npc", self.client.post),
        ):
            with self.subTest(url=url):
                self.assertIn(method(url).status_code, (403, 404))
        self.assertTrue(Character.objects.get(pk=npc.pk).is_pregen)

    def test_other_staff_manage_the_npcs_of_a_master(self):
        from apps.rules.models import Foe, FoeType

        npc = self.master_element.npc.get()
        self.client.force_login(self.other_curator)
        # Staff add parts and links to a master; foes out of its scope are refused.
        foe = Foe.objects.create(
            name_de="Ghost", type=FoeType.objects.create(name_en="Spirits")
        )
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

    def test_delete_removes_the_master_but_not_adopted_copies(self):
        from apps.campaigns.models import Campaign

        adopter = Campaign.objects.create(
            name="Adopter", created_by=self.player, **self.campaign_fields
        )
        copy = self.master.clone(campaign=adopter, owner=self.player)
        url = reverse("curators_desk:delete_master_plot", kwargs={"pk": self.master.pk})

        modal = self.client.get(url, headers={"accept-language": "en"})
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
        response = self.client.get(
            reverse(self.URL), params, headers={"accept-language": "en"}
        )
        self.assertEqual(response.status_code, 200)
        return response

    def test_detects_missing_and_short_translations(self):
        from apps.curators_desk.utils import translation_issues, with_translation_status
        from apps.rulebook.models import Book, Chapter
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

        # Files are only checked for presence.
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

    def test_renders_navigation_without_hand_built_modal_or_inline_style(self):
        from apps.curators_desk.utils import get_models_with_translations
        from apps.rules.models import Attribute

        # Session, user, one count per translated model and the selected model's list.
        expected = len(get_models_with_translations()) + 3
        with self.assertNumQueries(expected):
            response = self.get(model="rules.attribute")

        self.assertNotContains(response, "info-modal")
        self.assertNotContains(response, "style=")
        self.assertContains(response, 'class="list-group atmospheric-navigation"')
        self.assertContains(response, 'id="translation-model-select"')
        self.assertContains(response, 'aria-current="true"', count=1)
        # Only the open entries of the selected model are listed.
        selected = response.context["selected"]
        self.assertEqual(selected["label"], "rules.attribute")
        self.assertEqual((selected["open"], selected["total"]), (3, 5))
        self.assertEqual(
            [obj.identifier for obj in selected["objects"]], ["mind", "cha", "dex"]
        )
        self.assertIn(
            "rules.attribute", [m["label"] for m in response.context["open_models"]]
        )

        # An unknown model falls back to the first one with open entries.
        context = self.get(model="unknown.model").context
        self.assertEqual(context["selected"], context["open_models"][0])
        self.assertTrue(all(m["open"] == 0 for m in context["done_models"]))
        self.assertEqual(
            context["open_total"], sum(m["open"] for m in context["open_models"])
        )

        for index in range(10):
            Attribute.objects.create(
                identifier=f"x{index}", kind="per", name_de=f"X{index}", name_en=""
            )
        with self.assertNumQueries(expected):
            response = self.get(model="rules.attribute")
        self.assertEqual(response.context["selected"]["open"], 13)

        # A complete model is listed as done.
        Attribute.objects.exclude(pk=self.translated.pk).delete()
        response = self.get(model="rules.attribute")
        self.assertEqual(response.context["selected"]["objects"], [])
        self.assertIn(
            "rules.attribute", [m["label"] for m in response.context["done_models"]]
        )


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
        master_world(cls.other_world)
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
        cls.protection_type = ProtectionType.objects.create(name_de="Normaler Schutz")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.pronoun = Pronoun.objects.create(nominative_de="er", dative_de="ihm")
        cls.lineage = Lineage.objects.create(name_de="Mensch")

    def setUp(self):
        self.client.force_login(self.curator)

    def url(self, name):
        return reverse(f"curators_desk:{name}", kwargs={"pk": self.master.pk})

    def get(self, name="master_plot"):
        return self.client.get(self.url(name), headers={"accept-language": "en"})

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
                Location.objects.create(
                    plot=element.plot, name=f"Place {number}", description="."
                )
            )
            element.handouts.add(
                Handout.objects.create(
                    plot=element.plot, name=f"Letter {number}", description="."
                )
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
            foe.foefeature_set.create(name_de="Rudel", description_de="Zu viert.")
            foe.foeprotection_set.create(protection_type=self.protection_type)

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
        self.assertNotContains(response, "dramaturgy-spine")
        self.assertIsNone(response.context["unshared_world"])

        # A private or inactive master world is pointed out; the generic one
        # (the default world, inactive) is not.
        world = master_world(self.world, visibility=World.Visibility.PRIVATE)
        for fields, unshared in (
            ({}, world),
            ({"visibility": World.Visibility.PUBLIC, "is_active": False}, world),
            ({"is_active": True}, None),
            ({"is_default": True, "is_active": False}, None),
        ):
            World.objects.filter(pk=world.pk).update(**fields)
            with self.subTest(**fields):
                response = self.get("master_plot_header")

                self.assertEqual(response.context["unshared_world"], unshared)

    def test_details_modal_groups_the_settings_with_extension_checkboxes(self):
        response = self.get("master_plot_details")

        self.assertContains(response, 'data-fetch-form="true"')
        for legend in ("Setting", "Language", "Image", "Backdrop image"):
            with self.subTest(legend=legend):
                self.assertContains(response, f"<legend>{legend}</legend>", html=True)
        self.assertContains(response, 'name="extensions"', count=2)
        self.assertContains(response, 'type="file"', count=2)
        self.assertNotContains(response, '<option value="">---------</option>')

    def test_details_set_the_content_warnings_in_the_authors_order(self):
        from apps.content_warnings.lists import plot_warnings
        from apps.content_warnings.models import (
            ContentWarning,
            ContentWarningCategory,
        )

        category = ContentWarningCategory.objects.create(
            identifier="desk-test", name_de="Testkategorie", ordering=1
        )
        moons, tides, wells = (
            ContentWarning.objects.create(
                identifier=f"desk-{name}", name_de=name, category=category, ordering=n
            )
            for n, name in enumerate(("Testmonde", "Testgezeiten", "Testbrunnen"))
        )

        def warnings():
            return [entry.warning for entry in plot_warnings(self.master)]

        # Ticked in catalogue order; the positions decide, an unnumbered one
        # goes last.
        self.client.post(
            self.url("master_plot_details"),
            self.details_data(
                content_warnings=[moons.pk, tides.pk, wells.pk],
                **{
                    f"content_warnings-position-{wells.pk}": "1",
                    f"content_warnings-position-{moons.pk}": "2",
                },
            ),
        )
        self.assertEqual(warnings(), [wells, moons, tides])
        form = self.get("master_plot_details").context["form"]
        self.assertEqual(form.initial["content_warnings"], [wells, moons, tides])
        header = self.client.get(self.url("master_plot_header"))
        self.assertContains(header, "data-content-warning-labels")

        response = self.client.post(
            self.url("master_plot_details"),
            self.details_data(content_warnings=[moons.pk, "999999999"]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("content_warnings", response.context["form"].errors)
        # Digits other than 0 to 9 are refused, not a server error.
        response = self.client.post(
            self.url("master_plot_details"),
            self.details_data(content_warnings=["²"]),
        )
        self.assertIn("content_warnings", response.context["form"].errors)
        self.assertEqual(warnings(), [wells, moons, tides])
        # Unticking all of them clears the list.
        self.client.post(self.url("master_plot_details"), self.details_data())
        self.assertEqual(warnings(), [])

    def test_details_ask_for_own_characters_only_with_pregens(self):
        form = self.get("master_plot_details").context["form"]
        self.assertNotIn("custom_characters_allowed", form.fields)
        Character.objects.create(
            name="Wanderer",
            created_by=self.curator,
            plot=self.master,
            is_pregen=True,
            pronoun=self.pronoun,
            lineage=self.lineage,
            currency_map=self.currency,
        )
        self.assertIn(
            "custom_characters_allowed",
            self.get("master_plot_details").context["form"].fields,
        )

        response = self.client.post(
            self.url("master_plot_details"), self.details_data()
        )

        self.assertRedirects(response, self.url("master_plot"))
        self.master.refresh_from_db()
        self.assertFalse(self.master.custom_characters_allowed)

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
        # Back in its first world, no master world but still the current one.
        Plot.objects.filter(pk=self.master.pk).update(world_extension=self.world)

        # The image and the backdrop are changed and removed with the details.
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.table_phasesix.tests.utils import image_bytes

        self.client.post(
            self.url("master_plot_details"),
            self.details_data(
                image=SimpleUploadedFile(
                    "cover.png", image_bytes((64, 36)), "image/png"
                ),
                backdrop_image=SimpleUploadedFile(
                    "banner.png", image_bytes((128, 36)), "image/png"
                ),
            ),
        )
        self.master.refresh_from_db()
        self.assertTrue(self.master.image)
        self.assertTrue(self.master.backdrop_image)
        # The editor draws the backdrop behind its page header (base.html).
        page = self.client.get(self.url("master_plot"))
        self.assertEqual(page.context["object"], self.master)
        self.assertContains(page, "in-page-header has-backdrop")
        self.client.post(
            self.url("master_plot_details"),
            self.details_data(**{"backdrop_image-clear": "on"}),
        )
        self.master.refresh_from_db()
        self.assertFalse(self.master.backdrop_image)
        self.assertTrue(self.master.image)
        self.client.post(
            self.url("master_plot_details"), self.details_data(**{"image-clear": "on"})
        )
        self.master.refresh_from_db()
        self.assertFalse(self.master.image)

    def test_details_set_and_clear_the_further_epochs_whose_foes_the_plot_offers(
        self,
    ):
        ancient = Extension.objects.create(
            name_de="Header antiquity", identifier="header-ancient", type="e"
        )
        retired = Extension.objects.create(
            name_de="Header retired",
            identifier="header-retired",
            type="e",
            is_active=False,
        )
        legionary = Foe.objects.create(name_de="Legionär", type=self.foe_type)
        legionary.extensions.add(ancient)
        element = PlotElement.objects.create(plot=self.master, name="Rome")

        def picker():
            response = self.client.get(
                reverse("plots:select_plot_foe", kwargs={"pk": element.pk})
            )
            return set(response.context["picker"].group("foes").all)

        # The selectable epochs but the master's own.
        form = self.get("master_plot_details").context["form"]
        self.assertEqual(
            set(form.fields["epoch_extensions"].queryset),
            {self.other_epoch, ancient},
        )
        self.assertNotIn(legionary, picker())

        response = self.client.post(
            self.url("master_plot_details"),
            self.details_data(epoch_extensions=[ancient.pk, self.other_epoch.pk]),
        )
        self.assertRedirects(response, self.url("master_plot"))
        self.assertEqual(
            set(self.master.epoch_extensions.all()), {ancient, self.other_epoch}
        )
        self.assertIn(legionary, picker())

        # Refused, nothing saved: an inactive epoch, a world, the own epoch.
        for refused in (retired, self.world, self.epoch):
            with self.subTest(refused=refused.identifier):
                response = self.client.post(
                    self.url("master_plot_details"),
                    self.details_data(
                        language="de", epoch_extensions=[ancient.pk, refused.pk]
                    ),
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn("epoch_extensions", response.context["form"].errors)
                self.master.refresh_from_db()
                self.assertEqual(self.master.language, "en")
        # One retired since stays through a save of something else, and stays
        # choosable; a newly retired one is not offered.
        Extension.objects.filter(pk=self.other_epoch.pk).update(is_active=False)
        response = self.client.post(
            self.url("master_plot_details"),
            self.details_data(
                language="de", epoch_extensions=[ancient.pk, self.other_epoch.pk]
            ),
        )
        self.assertRedirects(response, self.url("master_plot"))
        self.master.refresh_from_db()
        self.assertEqual(self.master.language, "de")
        self.assertEqual(
            set(self.master.epoch_extensions.all()), {ancient, self.other_epoch}
        )
        form = self.get("master_plot_details").context["form"]
        self.assertNotIn(retired, form.fields["epoch_extensions"].queryset)
        Extension.objects.filter(pk=self.other_epoch.pk).update(is_active=True)
        # Moving to an epoch that was a further one drops it from them.
        self.client.post(
            self.url("master_plot_details"),
            self.details_data(
                epoch_extension=ancient.pk,
                epoch_extensions=[ancient.pk, self.other_epoch.pk],
            ),
        )
        self.assertEqual(list(self.master.epoch_extensions.all()), [self.other_epoch])
        # The inline editor saves them alone, by the same rules.
        url = reverse("plots:inline_plot_field", kwargs={"pk": self.master.pk})
        response = self.client.post(
            url, {"field": "epoch_extensions", "value": [self.epoch.pk]}
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["value"], [self.epoch.pk])
        response = self.client.post(
            url, {"field": "epoch_extensions", "value": [ancient.pk]}
        )
        self.assertEqual(response.status_code, 400)
        # The inline epoch leaves the further epochs too.
        response = self.client.post(
            url, {"field": "epoch_extension", "value": self.epoch.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(self.master.epoch_extensions.exists())
        self.master.epoch_extensions.add(self.other_epoch)
        # Unticking all of them clears them.
        self.client.post(self.url("master_plot_details"), self.details_data())
        self.assertFalse(self.master.epoch_extensions.exists())

    def test_invalid_details_show_the_form_again(self):
        response = self.client.post(
            self.url("master_plot_details"),
            self.details_data(world_extension=self.extension.pk),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "is-invalid")
        self.master.refresh_from_db()
        self.assertEqual(self.master.world_extension, self.world)
        # Only master worlds are offered, but the current world stays valid.
        stray = Extension.objects.create(
            name_de="Stray world", identifier="header-stray-world", type="w"
        )
        form = self.get("master_plot_details").context["form"]
        self.assertEqual(
            set(form.fields["world_extension"].queryset), {self.world, self.other_world}
        )
        response = self.client.post(
            self.url("master_plot_details"),
            self.details_data(world_extension=stray.pk),
        )
        self.assertEqual(response.status_code, 200)

        # An inactive current setting stays choosable.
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

        # The details save together.
        response = self.client.post(
            self.url("master_plot_details"),
            self.details_data(
                world_extension=self.other_world.pk,
                epoch_extension=self.other_epoch.pk,
                extensions=[self.other_extension.pk],
                language="en",
            ),
        )
        self.assertRedirects(response, self.url("master_plot"))
        self.master.refresh_from_db()
        self.assertEqual(self.master.world_extension, self.other_world)
        self.assertEqual(self.master.epoch_extension, self.other_epoch)
        self.assertEqual(self.master.language, "en")
        self.assertEqual(list(self.master.extensions.all()), [self.other_extension])

    def test_lore_tab_queries_do_not_grow_with_lore_objects(self):
        from apps.curators_desk.lore import lore_count

        self.add_lore_foes(1)
        with CaptureQueriesContext(connection) as one:
            self.get("master_plot_lore")
        self.add_lore_foes(3)

        with CaptureQueriesContext(connection) as four:
            response = self.get("master_plot_lore")

        self.assertContains(response, "data-lore-object", count=4)
        self.assertEqual(len(four), len(one))
        with self.assertNumQueries(1):
            self.assertEqual(lore_count(self.master), 4)

        # Neither do the editor's with its parts and links.
        self.add_parts(1)
        with CaptureQueriesContext(connection) as one:
            self.get()
        self.add_parts(4)
        with CaptureQueriesContext(connection) as five:
            self.get()
        self.assertEqual(len(five), len(one))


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
            headers={"hx-request": "true"},
        )

    def test_staff_open_every_grid_type(self):
        from apps.curators_desk.views import ExtensionGrid

        for grid_type in ExtensionGrid.MODEL_MAP:
            with self.subTest(grid_type=grid_type):
                response = self.client.get(
                    reverse("curators_desk:extension_grid", kwargs={"type": grid_type})
                )

                self.assertEqual(response.status_code, 200)
        # The query count does not grow with the rows.
        from apps.rules.models import Lineage

        with self.assertNumQueries(5) as one_row:
            self.client.get(self.url)
        for name in ("Dwarf", "Orc", "Gnome"):
            Lineage.objects.create(name_de=name, name_en=name).extensions.add(self.core)
        with self.assertNumQueries(len(one_row.captured_queries)):
            self.client.get(self.url)

    def test_toggle_response_matches_the_grid_cell(self):
        self.assertEqual(self.toggle(self.epoch).status_code, 200)
        self.assertIn(self.epoch, self.lineage.extensions.all())
        toggle_response = self.toggle(self.epoch).content.decode().strip()
        self.assertNotIn(self.epoch, self.lineage.extensions.all())

        response = self.client.get(self.url)
        self.assertTrue(toggle_response.startswith("<button"))
        self.assertIn(toggle_response, response.content.decode())
        # The columns are grouped: core, epochs, worlds, extensions.
        groups = response.context["extension_groups"]
        self.assertEqual([g["key"] for g in groups], ["core", "e", "w", "x"])
        self.assertEqual(
            response.context["extensions"],
            [self.core, self.epoch, self.world, self.extension],
        )
        # Spell templates (and spells) toggle the same way.
        from apps.magic.models import SpellTemplate, SpellTemplateCategory

        template = SpellTemplate.objects.create(
            name_de="Kegel",
            category=SpellTemplateCategory.objects.create(name_de="Form"),
        )
        self.client.post(
            reverse("curators_desk:extension_grid", kwargs={"type": "spelltemplate"}),
            {"object": template.id, "extension": self.extension.id},
            headers={"hx-request": "true"},
        )
        self.assertEqual(list(template.extensions.all()), [self.extension])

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

    def test_actions_with_malformed_object_id_are_not_found(self):
        url = reverse("curators_desk:update_homebrew")
        for data in (
            {"object_id": "abc"},
            {"object_id": "1.5"},
            {"object_id": ""},
            {},
        ):
            with self.subTest(form=True, data=data):
                response = self.client.get(url, {"model_name": "Item", **data})

                self.assertEqual(response.status_code, 404)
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
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="new-epoch", type="e"
        )
        cls.other_epoch = Extension.objects.create(
            name_de="Other epoch", identifier="new-other-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="new-world", type="w"
        )
        master_world(cls.world)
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
        master_world(cls.fixed_world)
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
            reverse("curators_desk:master_plots"), headers={"accept-language": "en"}
        )

        self.assertContains(response, f'data-modal-url="{self.url}"')
        self.assertContains(response, "New master plot")
        self.assertContains(response, "Create one with “New master plot”")

    def test_modal_shows_the_form(self):
        response = self.client.get(self.url, headers={"accept-language": "en"})

        self.assertContains(response, f'hx-post="{self.url}"')
        for field in ("name", "world_extension", "epoch_extension", "extensions"):
            self.assertContains(response, f'name="{field}"')

    def test_create_makes_an_empty_private_master_and_opens_its_editor(self):
        response = self.client.post(
            self.url, self.data(), headers={"hx-request": "true"}
        )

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
        master.delete()

        # Without htmx it redirects to the editor.
        response = self.client.post(self.url, self.data())
        master = self.Plot.objects.get()
        self.assertRedirects(
            response,
            reverse("curators_desk:master_plot", kwargs={"pk": master.pk}),
            fetch_redirect_response=False,
        )
        master.delete()

        # A world's fixed epoch and extensions override the choice, and its
        # fixed epoch needs no epoch chosen.
        for epoch in (self.other_epoch.pk, ""):
            with self.subTest(epoch=epoch):
                self.client.post(
                    self.url,
                    self.data(
                        world_extension=self.fixed_world.pk, epoch_extension=epoch
                    ),
                )

                master = self.Plot.objects.get()
                self.assertEqual(master.epoch_extension, self.epoch)
                self.assertQuerySetEqual(
                    master.extensions.all(), [self.fixed_extension]
                )
                master.delete()

    def test_invalid_input_shows_errors_and_creates_nothing(self):
        for field in ("name", "world_extension", "epoch_extension"):
            with self.subTest(field=field):
                response = self.client.post(
                    self.url,
                    self.data(**{field: ""}),
                    headers={"hx-request": "true", "accept-language": "en"},
                )

                self.assertEqual(response.status_code, 200)
                self.assertNotIn("HX-Redirect", response)
                self.assertIn(field, response.context["form"].errors)
                self.assertContains(response, "This field is required.")
        # Without world and epoch, both show one error.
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
            reverse("curators_desk:master_plots"), headers={"accept-language": "en"}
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
        self.assertEqual(tab.context["groups"][0].masters[0].adoption_count, 0)


class MasterPlotLoreTests(TestCase):
    """Staff manage a master's plot lore on its editor: foes, items and more."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.homebrew.models import make_lore

        cls.curator = User.objects.create_user("lore-curator", is_staff=True)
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
            **formset_data("features"),
            **formset_data("protections"),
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
            headers={"accept-language": "en"},
        )
        # The lore tab loads its section when it is opened.
        self.assertContains(editor, "Plot lore")
        self.assertContains(
            editor,
            reverse("curators_desk:master_plot_lore", kwargs={"pk": self.master.pk}),
        )

        response = self.client.get(
            reverse("curators_desk:master_plot_lore", kwargs={"pk": self.master.pk}),
            headers={"accept-language": "en"},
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

    def test_staff_open_every_lore_url(self):
        for url in self.lore_urls():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        # Edit and delete refuse objects that are not this master's lore.
        for foe in (self.foreign_lore_foe, self.canon_foe):
            for name in ("update_master_plot_lore", "delete_master_plot_lore"):
                with self.subTest(foe=foe.name_de, name=name):
                    url = self.url(name, object_type="foe", lore_pk=foe.pk)

                    self.assertEqual(self.client.get(url).status_code, 404)
                    self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(Foe.objects.filter(pk=self.foreign_lore_foe.pk).count(), 1)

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
        # An element of another plot is refused.
        response = self.client.post(
            f"{url}?element={self.campaign_element.pk}", self.foe_data()
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Foe.objects.filter(name_de="Mühlengeist").exists())

        response = self.client.post(f"{url}?element={self.element.pk}", self.foe_data())

        foe = Foe.objects.get(name_de="Mühlengeist")
        self.assertIn(foe, self.element.foes.all())
        self.assertFalse(self.element.plotelementfoe_set.get(foe=foe).is_visible)
        # The new foe is lore of the master, with its actions.
        self.assertEqual(response.status_code, 302)
        self.assertTrue(foe.is_lore)
        self.assertEqual(foe.homebrew_plot, self.master)
        self.assertIsNone(foe.homebrew_campaign)
        self.assertEqual(foe.created_by, self.curator)
        self.assertEqual(foe.name_en, "Mill ghost")
        self.assertEqual(foe.health, 9)
        self.assertCountEqual(foe.extensions.all(), [self.world, self.epoch])
        action = foe.foeaction_set.get()
        self.assertEqual((action.name_en, action.effect_en), ("Cling", "Holds on"))

    def test_lore_foe_keeps_its_encounter_fields_features_and_protection(self):
        normal = ProtectionType.objects.create(name_de="Normaler Schutz")
        fire = ProtectionType.objects.create(name_de="Feuerschutz")
        poison = ProtectionType.objects.create(name_de="Giftschutz")
        encounter = {
            "role": "solo",
            "tier": 4,
            "group_size": "",
            "motives_and_tactics_de": "Schützt die Mühle.",
            "motives_and_tactics_en": "Guards the mill.",
        }
        features = [
            {
                "name_de": "Zerfällt im Licht",
                "name_en": "Crumbles in light",
                "kind": "passive",
                "ordering": 1,
                "description_de": "Bei Tag hat er halbe Gesundheit.",
                "description_en": "By day it has half its health.",
            },
            {
                "name_de": "Ruft Verstärkung",
                "kind": "action",
                "ordering": 2,
                "description_de": "Zwei Irrlichter kommen.",
            },
        ]
        protections = [
            {"protection_type": normal.pk, "value": 3},
            {"protection_type": fire.pk, "value": 1},
        ]
        url = self.url("create_master_plot_lore", object_type="foe")

        response = self.client.post(
            url,
            self.foe_data(
                **encounter,
                **formset_data("features", features),
                **formset_data("protections", protections),
            ),
        )

        self.assertEqual(response.status_code, 302)
        foe = Foe.objects.get(name_de="Mühlengeist")
        self.assertEqual(
            (foe.role, foe.tier, foe.group_size, foe.motives_and_tactics_en),
            ("solo", 4, None, "Guards the mill."),
        )
        self.assertEqual(
            [(f.name_de, f.name_en, f.kind) for f in foe.foefeature_set.all()],
            [
                ("Zerfällt im Licht", "Crumbles in light", "passive"),
                ("Ruft Verstärkung", None, "action"),
            ],
        )
        self.assertEqual(
            [(p.protection_type, p.value) for p in foe.foeprotection_set.all()],
            [(normal, 3), (fire, 1)],
        )

        # Editing removes one feature and one protection and adds poison.
        light, call = foe.foefeature_set.all()
        armour, fire_points = foe.foeprotection_set.all()
        edit = self.url("update_master_plot_lore", object_type="foe", lore_pk=foe.pk)

        def existing(row, obj, **changes):
            return {**row, "id": obj.pk, "foe": foe.pk, **changes}

        response = self.client.post(
            edit,
            self.foe_data(
                **{**encounter, "role": "leader", "group_size": 3},
                **formset_data(
                    "features",
                    [
                        existing(features[0], light, DELETE="on"),
                        existing(features[1], call, name_en="Calls for help"),
                    ],
                    initial=2,
                ),
                **formset_data(
                    "protections",
                    [
                        existing(protections[0], armour, value=5),
                        existing(protections[1], fire_points, DELETE="on"),
                        {"protection_type": poison.pk, "value": 2},
                    ],
                    initial=2,
                ),
            ),
            headers={"hx-request": "true"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("modal-hide", response["HX-Trigger-After-Settle"])
        foe.refresh_from_db()
        # A leader has no group size, whatever was posted.
        self.assertEqual((foe.role, foe.group_size), ("leader", None))
        self.assertEqual(
            [(f.name_en, f.kind) for f in foe.foefeature_set.all()],
            [("Calls for help", "action")],
        )
        self.assertEqual(
            [(p.protection_type, p.value) for p in foe.foeprotection_set.all()],
            [(normal, 5), (poison, 2)],
        )

        # A new row of a kind the foe already has is refused on that row's
        # kind, which the message names; nothing changes.
        armour, poison_points = foe.foeprotection_set.all()
        response = self.client.post(
            edit,
            self.foe_data(
                **{**encounter, "role": "minion"},
                **formset_data(
                    "protections",
                    [
                        existing(protections[0], armour, value=5),
                        existing(
                            {"protection_type": poison.pk, "value": 2}, poison_points
                        ),
                        {"protection_type": normal.pk, "value": 1},
                    ],
                    initial=2,
                ),
            ),
            headers={"hx-request": "true"},
        )

        self.assertEqual(response.status_code, 200)
        clash = response.context["formsets"]["protections"].forms[2]
        self.assertFalse(clash.non_field_errors())
        self.assertEqual(len(clash.errors["protection_type"]), 1)
        self.assertIn("Normaler Schutz", clash.errors["protection_type"][0])
        self.assertContains(response, escape(clash.errors["protection_type"][0]))
        foe.refresh_from_db()
        self.assertEqual(foe.role, "leader")
        self.assertEqual(
            [(p.protection_type, p.value) for p in foe.foeprotection_set.all()],
            [(normal, 5), (poison, 2)],
        )

    def test_a_mistyped_feature_or_protection_blocks_the_lore_form(self):
        normal = ProtectionType.objects.create(name_de="Normaler Schutz")
        url = self.url("create_master_plot_lore", object_type="foe")
        good_feature = {"name_de": "Rudel", "kind": "passive", "description_de": "."}
        cases = {
            "feature without description": (
                "features",
                {**good_feature, "description_de": ""},
            ),
            "feature of no kind": ("features", {**good_feature, "kind": "sometimes"}),
            "protection 0": ("protections", {"protection_type": normal.pk, "value": 0}),
            "protection 21": (
                "protections",
                {"protection_type": normal.pk, "value": 21},
            ),
            "one kind twice": (
                "protections",
                [
                    {"protection_type": normal.pk, "value": 1},
                    {"protection_type": normal.pk, "value": 2},
                ],
            ),
        }
        for case, (prefix, rows) in cases.items():
            with self.subTest(case=case):
                rows = rows if isinstance(rows, list) else [rows]
                response = self.client.post(
                    url, self.foe_data(**formset_data(prefix, rows))
                )

                self.assertEqual(response.status_code, 200)
                formset = response.context["formsets"][prefix]
                self.assertFalse(formset.is_valid())
                self.assertTrue(
                    any(formset.errors) or formset.non_form_errors(), formset.errors
                )
                self.assertFalse(Foe.objects.filter(name_de="Mühlengeist").exists())

    def test_invalid_lore_form_shows_errors_and_creates_nothing(self):
        response = self.client.post(
            self.url("create_master_plot_lore", object_type="foe"),
            self.foe_data(name_de="", type=""),
            headers={"accept-language": "en"},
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

    def test_delete_removes_the_lore_and_its_links(self):
        # Editing changes the lore object and its actions.
        action = FoeAction.objects.create(
            foe=self.lore_foe, name_de="Heulen", skill=4, effect_de="Laut"
        )
        response = self.client.post(
            self.url(
                "update_master_plot_lore", object_type="foe", lore_pk=self.lore_foe.pk
            ),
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
            headers={"hx-request": "true"},
        )
        # Saved: the lore tab comes back out of band and the modal closes.
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Reswap"], "none")
        self.assertIn("modal-hide", response["HX-Trigger-After-Settle"])
        self.assertEqual(response.context["lore_count"], 2)
        self.lore_foe.refresh_from_db()
        self.assertEqual(self.lore_foe.name_en, "Miller's ghost")
        self.assertTrue(self.lore_foe.is_lore)
        self.assertFalse(self.lore_foe.foeaction_set.exists())

        self.element.foes.add(self.lore_foe)
        url = self.url(
            "delete_master_plot_lore", object_type="foe", lore_pk=self.lore_foe.pk
        )

        modal = self.client.get(url, headers={"accept-language": "en"})
        response = self.client.post(url, headers={"hx-request": "true"})

        self.assertContains(modal, "Campaigns that adopted the master keep")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Foe.objects.filter(pk=self.lore_foe.pk).exists())
        self.assertFalse(self.element.foes.exists())
        # The lore tab and its count without it, at once; the plot tab reloads.
        self.assertEqual(response.context["lore_count"], 1)
        self.assertNotIn("with_canon", response.context)
        self.assertIn("refresh-campaign-plot", response["HX-Trigger-After-Settle"])

    def canon_url(self, obj, object_type="foe"):
        return self.url(
            "make_master_plot_lore_canon", object_type=object_type, lore_pk=obj.pk
        )

    def test_make_world_canon_promotes_the_lore_in_place(self):
        self.curator.profile.may_use_ai = True
        self.curator.profile.save()
        FoeAction.objects.create(
            foe=self.lore_foe, name_de="Heulen", skill=4, effect_de="Laut"
        )
        self.lore_foe.extensions.set([self.world, self.epoch])
        self.element.foes.add(self.lore_foe)
        # A campaign that adopted the master keeps its copy.
        Plot.objects.filter(pk=self.campaign_plot.pk).update(cloned_from=self.master)

        with patch(TRANSLATOR, side_effect=echo_english) as translator:
            response = self.client.post(
                self.canon_url(self.lore_foe),
                headers={"accept-language": "en", "hx-request": "true"},
            )

        self.assertEqual(response.status_code, 200)
        translator.assert_called_once()
        self.lore_foe.refresh_from_db()
        self.assertFalse(self.lore_foe.is_homebrew)
        self.assertFalse(self.lore_foe.is_lore)
        self.assertIsNone(self.lore_foe.homebrew_plot)
        # Canon of the master's world alone, not of its epoch.
        self.assertEqual(list(self.lore_foe.extensions.all()), [self.world])
        self.assertEqual(self.lore_foe.name_en, "EN Müllergeist")
        self.assertEqual(self.lore_foe.foeaction_set.get().name_en, "EN Heulen")
        self.assertIn(self.lore_foe, self.element.foes.all())
        self.assertNotIn(self.lore_foe, Foe.objects.lore(self.master))
        # The answer is the lore tab without it, telling what happened.
        lore = [
            obj
            for section in response.context["lore_sections"]
            for obj in section["objects"]
        ]
        self.assertNotIn(self.lore_foe, lore)
        self.assertEqual(response.context["lore_count"], len(lore))
        notes = response.context["lore_notes"]
        self.assertEqual([note.level for note in notes], ["success", "info", "info"])
        self.assertIn("canon content of the world Welt", notes[0].text)
        self.assertEqual(
            notes[1].text,
            "The campaign Campaign, which adopted the master, keeps its own copy.",
        )
        self.assertIn("refresh-campaign-plot", response["HX-Trigger-After-Settle"])

    def test_make_world_canon_without_ai_leaves_english_empty(self):
        with patch(TRANSLATOR) as translator:
            response = self.client.post(
                self.canon_url(self.lore_item, "item"),
                headers={"accept-language": "en", "hx-request": "true"},
            )

        translator.assert_not_called()
        self.lore_item.refresh_from_db()
        self.assertFalse(self.lore_item.is_homebrew)
        self.assertEqual(list(self.lore_item.extensions.all()), [self.world])
        self.assertFalse(self.lore_item.name_en)
        warning = response.context["lore_notes"][-1]
        self.assertEqual(warning.level, "warning")
        self.assertIn("AI translation is not enabled for your account.", warning.text)

    def test_make_world_canon_refuses_what_is_not_this_masters_lore(self):
        from apps.homebrew.models import make_lore

        campaign_foe = Foe.objects.create(
            name_de="Lagergeist",
            type=self.foe_type,
            is_homebrew=True,
            homebrew_campaign=self.campaign,
        )
        # A lore foe whose pk is no lore item's of this master: the pks of
        # different tables may coincide (as with lore_foe and lore_item), and
        # the item would then be found.
        lore_item_pks = set(Item.objects.lore(self.master).values_list("pk", flat=True))
        foe_not_item = self.lore_foe
        while foe_not_item.pk in lore_item_pks:
            foe_not_item = make_lore(
                Foe.objects.create(name_de="Radgeist", type=self.foe_type), self.master
            )
        urls = [
            self.canon_url(self.foreign_lore_foe),
            self.canon_url(self.canon_foe),
            self.canon_url(campaign_foe),
            # The pk of a lore foe, but as an item.
            self.canon_url(foe_not_item, "item"),
            self.canon_url(self.lore_foe, "nonsense"),
            reverse(
                "curators_desk:make_master_plot_lore_canon",
                kwargs={
                    "pk": self.campaign_plot.pk,
                    "object_type": "foe",
                    "lore_pk": self.lore_foe.pk,
                },
            ),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url).status_code, 404)
        for foe in (self.foreign_lore_foe, campaign_foe, self.lore_foe):
            foe.refresh_from_db()
            self.assertTrue(foe.is_homebrew)

    def test_make_world_canon_is_post_only(self):
        response = self.client.get(self.canon_url(self.lore_foe))

        self.assertEqual(response.status_code, 405)
        self.lore_foe.refresh_from_db()
        self.assertTrue(self.lore_foe.is_lore)

    def test_make_world_canon_is_for_staff_only(self):
        player = User.objects.create_user("lore-player")
        self.client.force_login(player)

        response = self.client.post(self.canon_url(self.lore_foe))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response["Location"])
        self.lore_foe.refresh_from_db()
        self.assertTrue(self.lore_foe.is_lore)

    def test_master_element_foe_picker_offers_lore_and_world_foes(self):
        response = self.client.get(
            reverse("plots:select_plot_foe", kwargs={"pk": self.element.pk}),
            headers={"accept-language": "en"},
        )

        picker = response.context["picker"]
        self.assertEqual(list(picker.group("lore").all), [self.lore_foe])
        self.assertIn(self.canon_foe, picker.group("foes").all)
        self.assertNotIn(self.foreign_lore_foe, picker.group("foes").all)
        url = self.url("create_master_plot_lore", object_type="foe")
        self.assertContains(response, f"{url}?element={self.element.pk}")

        # The master links its own lore foe, but not another master's.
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

        # A campaign plot offers no master lore.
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
        from apps.curators_desk.lore import lore_form, lore_formsets

        with translation.override(language):
            form = lore_form(Foe)
            actions = lore_formsets(Foe)["actions"]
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


class LoreFoeProtectionRowsTests(TestCase):
    """A kind of protection twice, among a lore foe's saved and new rows."""

    @classmethod
    def setUpTestData(cls):
        cls.foe = Foe.objects.create(
            name_de="Mühlengeist", type=FoeType.objects.create(name_de="Geist")
        )
        cls.normal = ProtectionType.objects.create(name_de="Normaler Schutz")
        cls.fire = ProtectionType.objects.create(name_de="Feuerschutz")
        cls.armour = cls.foe.foeprotection_set.create(
            protection_type=cls.normal, value=2
        )
        cls.fire_points = cls.foe.foeprotection_set.create(
            protection_type=cls.fire, value=1
        )

    def formset(self, rows, initial=2, valid=False):
        from apps.curators_desk.lore import LoreFoeProtectionFormSet

        saved = [
            {
                "id": row.pk,
                "foe": self.foe.pk,
                "protection_type": row.protection_type_id,
            }
            for row in (self.armour, self.fire_points)
        ][:initial]
        rows = [
            {**saved[i], **row} if i < initial else row for i, row in enumerate(rows)
        ]
        formset = LoreFoeProtectionFormSet(
            formset_data("protections", rows, initial=initial),
            instance=self.foe,
            prefix="protections",
        )
        self.assertEqual(formset.is_valid(), valid, formset.errors)
        return formset

    def row_errors(self, formset):
        return [form.errors.get("protection_type", []) for form in formset.forms]

    def test_a_kind_twice_is_named_on_its_rows_and_above_them(self):
        cases = {
            # A saved row changed to the kind of the other one.
            "edited": [
                {"value": 2},
                {"protection_type": self.normal.pk, "value": 1},
            ],
            # A new row with the kind of a saved one.
            "added": [
                {"value": 2},
                {"value": 1},
                {"protection_type": self.normal.pk, "value": 3},
            ],
        }
        for case, rows in cases.items():
            with self.subTest(case):
                formset = self.formset(rows)
                errors = self.row_errors(formset)
                self.assertEqual(len(errors[0]), 1)
                self.assertIn("Normaler Schutz", errors[0][0])
                self.assertEqual(errors[-1], errors[0])
                self.assertEqual(list(formset.non_form_errors()), errors[0])
                # Django's own messages are gone.
                for form in formset.forms:
                    self.assertFalse(form.non_field_errors())
        self.assertEqual(
            list(self.foe.foeprotection_set.values_list("protection_type", flat=True)),
            [self.normal.pk, self.fire.pk],
        )

    def test_a_kind_deleted_and_added_again_or_swapped_is_saved(self):
        def saved():
            return list(
                self.foe.foeprotection_set.order_by("pk").values_list(
                    "pk", "protection_type", "value"
                )
            )

        # The saved row of a kind goes, a new row of that kind comes.
        self.formset(
            [
                {"value": 2, "DELETE": "on"},
                {"value": 1},
                {"protection_type": self.normal.pk, "value": 4},
            ],
            valid=True,
        ).save()
        added = self.foe.foeprotection_set.get(protection_type=self.normal)
        self.assertEqual(
            saved(),
            [(self.fire_points.pk, self.fire.pk, 1), (added.pk, self.normal.pk, 4)],
        )

        # Two saved rows swap their kinds and keep their ids.
        self.armour = added
        self.formset(
            [
                {"protection_type": self.fire.pk, "value": 4},
                {"protection_type": self.normal.pk, "value": 1},
            ],
            valid=True,
        ).save()
        self.assertEqual(
            saved(),
            [(self.fire_points.pk, self.normal.pk, 1), (added.pk, self.fire.pk, 4)],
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

    def convert_url(self):
        return reverse(
            "curators_desk:master_plot_canon_to_lore", kwargs={"pk": self.master.pk}
        )

    def canon_panel_url(self):
        return reverse("curators_desk:master_plot_canon", kwargs={"pk": self.master.pk})

    def test_the_editor_shows_the_panel_with_the_canon(self):
        editor = self.client.get(
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk}),
            headers={"accept-language": "en"},
        )
        # The tab counts the canon; its cards load when it opens.
        self.assertContains(editor, 'data-hash="canon"')
        self.assertContains(editor, self.canon_panel_url())
        self.assertNotIn("canon_groups", editor.context)

        response = self.client.get(
            self.canon_panel_url(), headers={"accept-language": "en"}
        )

        self.assertContains(response, "data-master-canon-panel")
        groups = response.context["canon_groups"]
        self.assertEqual(
            editor.context["canon_count"],
            sum(len(group["objects"]) for group in groups),
        )
        # A card per object, each turned into lore with one click.
        sections = {section["key"]: section["objects"] for section in groups}
        self.assertIn(self.foe, sections["rules-foe"])
        self.assertIn(self.item, sections["armory-item"])

    def add_canon(self, count):
        """``count`` canon foes and items of the source campaign the master uses."""
        npc = plot_npcs(self.master).first()
        for number in range(count):
            foe = self.brew_foe(f"Canon foe {number}")
            Foe.objects.filter(pk=foe.pk).update(is_homebrew=False)
            self.master.foes.add(foe)
            item = Item.objects.create(
                name_de=f"Canon item {number}",
                type=self.item.type,
                weight=1,
                price=1,
                created_by=self.game_master,
                homebrew_campaign=self.campaign,
            )
            item.extensions.add(self.world)
            npc.characteritem_set.create(item=item)
        return npc

    def test_canon_panel_queries_do_not_grow_with_canon_objects(self):
        npc = self.add_canon(1)
        # A lineage has no object_widget: it gets a plain card.
        lineage = Lineage.objects.create(
            name_de="Moorvolk",
            description_de="Leben im Nebel.",
            homebrew_campaign=self.campaign,
        )
        Character.objects.filter(pk=npc.pk).update(lineage=lineage)
        with CaptureQueriesContext(connection) as one:
            first = self.client.get(
                self.canon_panel_url(), headers={"accept-language": "en"}
            )
        self.add_canon(3)

        with CaptureQueriesContext(connection) as four:
            response = self.client.get(
                self.canon_panel_url(), headers={"accept-language": "en"}
            )

        count = sum(len(group["objects"]) for group in first.context["canon_groups"])
        more = sum(len(group["objects"]) for group in response.context["canon_groups"])
        self.assertEqual(more, count + 6)
        self.assertEqual(len(four), len(one))
        self.assertContains(response, "Leben im Nebel.")

    def test_one_click_turns_the_canon_into_lore_and_answers_both_tabs(self):
        adopter = self.create_campaign("Lanterns in the Fog", self.game_master)
        self.master.clone(campaign=adopter)
        before = sum(
            len(group["objects"]) for group in master_canon_groups(self.master)
        )

        # Only the master's canon counts: the unused foe is ignored.
        response = self.client.post(
            self.convert_url(),
            {"object": [f"rules.foe:{self.foe.pk}", f"rules.foe:{self.unused_foe.pk}"]},
            headers={"accept-language": "en", "hx-request": "true"},
        )

        self.assertEqual(response.status_code, 200)
        lore = self.master.lore()[Foe].get()
        self.assertEqual(lore.copied_from, self.foe)
        self.foe.refresh_from_db()
        self.assertTrue(self.foe.is_homebrew)
        # Both tabs and their counts come back out of band, at once.
        self.assertEqual(response["HX-Reswap"], "none")
        self.assertEqual(response.context["canon_count"], before - 1)
        self.assertEqual(response.context["lore_count"], 1)
        self.assertEqual(
            [(note.level, note.text) for note in response.context["canon_notes"]],
            [
                ("success", "“EN Moorgeist” is plot lore of this master now."),
                (
                    "info",
                    "The campaign Lanterns in the Fog, which adopted the master, "
                    "got its own copy.",
                ),
                (
                    "info",
                    "The original of “EN Moorgeist” is homebrew of Source campaign again.",
                ),
            ],
        )
        # The Plot tab reloads once; it includes the register.
        self.assertEqual(
            json.loads(response["HX-Trigger-After-Settle"]),
            {"refresh-campaign-plot": {}},
        )

    def test_without_htmx_the_editor_loads_again(self):
        response = self.client.post(
            self.convert_url(), {"object": [f"rules.foe:{self.foe.pk}"]}
        )

        self.assertRedirects(
            response,
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk}),
            fetch_redirect_response=False,
        )
        self.assertTrue(self.master.lore()[Foe].exists())

    def test_unknown_objects_change_nothing(self):
        response = self.client.post(
            self.convert_url(), {"object": [f"rules.foe:{self.canon_foe.pk}", "x"]}
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(self.convert_url()).status_code, 405)
        self.assertFalse(self.master.lore()[Foe].exists())
