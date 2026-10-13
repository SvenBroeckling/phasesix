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
