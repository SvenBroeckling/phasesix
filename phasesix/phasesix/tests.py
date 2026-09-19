from django.contrib import admin
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse


class AdminSmokeTests(TestCase):
    def setUp(self):
        self.client.force_login(
            User.objects.create_superuser("admin", "admin@example.com", "admin")
        )

    def test_every_changelist_loads(self):
        for model in admin.site._registry:
            opts = model._meta
            with self.subTest(model=opts.label):
                response = self.client.get(
                    reverse(f"admin:{opts.app_label}_{opts.model_name}_changelist")
                )

                self.assertEqual(response.status_code, 200)

    def test_short_value_filters_apply(self):
        for url_name, parameter in (
            ("admin:armory_item_changelist", "short_description"),
            ("admin:magic_basespell_changelist", "short_rules"),
        ):
            for value in ("yes", "no"):
                with self.subTest(url_name=url_name, value=value):
                    response = self.client.get(reverse(url_name), {parameter: value})

                    self.assertEqual(response.status_code, 200)
