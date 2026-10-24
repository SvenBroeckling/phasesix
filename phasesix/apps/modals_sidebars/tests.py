import json
import re

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import translation

from apps.modals_sidebars.templatetags.modals_sidebars import (
    modals_sidebars_javascript,
)


class ModalsSidebarsJavascriptTests(SimpleTestCase):
    def test_loads_inline_edit_with_its_status_texts(self):
        with translation.override("en"):
            html = modals_sidebars_javascript()

        self.assertIn("modals_sidebars/js/inline_edit.js", html)
        labels = re.search(
            r'<script id="inline-edit-labels" type="application/json">(.*?)</script>',
            html,
        )
        self.assertIsNotNone(labels)
        self.assertEqual(
            json.loads(labels.group(1)),
            {
                "dirty": "Unsaved changes…",
                "saving": "Saving…",
                "saved": "Saved",
                "failed": "Not saved",
                "hint": "Saves automatically · Esc restores the previous text",
            },
        )
        # The texts are in place before the module that reads them.
        self.assertLess(html.index("inline-edit-labels"), html.index("inline_edit.js"))


class BaseTemplateTests(TestCase):
    def test_body_names_the_login_url_for_fetch_forms(self):
        # fetch_form.js does not count a redirect to the login page as success.
        response = self.client.get(reverse("login"))

        self.assertContains(response, f'data-login-url="{reverse("login")}"')
