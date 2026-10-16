from django.contrib import admin
from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from unfold.admin import InlineModelAdmin, ModelAdmin


class AdminSmokeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser(
            "admin", "admin@example.com", "admin"
        )
        Group.objects.create(name="Editors")

    def setUp(self):
        self.client.force_login(self.superuser)

    def admin_url(self, model, view, *args):
        opts = model._meta
        return reverse(f"admin:{opts.app_label}_{opts.model_name}_{view}", args=args)

    def test_every_admin_uses_unfold(self):
        for model, model_admin in admin.site._registry.items():
            with self.subTest(model=model._meta.label):
                self.assertIsInstance(model_admin, ModelAdmin)
                for inline in model_admin.inlines:
                    self.assertTrue(issubclass(inline, InlineModelAdmin), inline)

    def test_every_changelist_loads(self):
        for model in admin.site._registry:
            with self.subTest(model=model._meta.label):
                response = self.client.get(self.admin_url(model, "changelist"))

                self.assertEqual(response.status_code, 200)

    def test_every_changelist_search_loads(self):
        for model, model_admin in admin.site._registry.items():
            if not model_admin.search_fields:
                continue
            with self.subTest(model=model._meta.label):
                response = self.client.get(
                    self.admin_url(model, "changelist"), {"q": "test"}
                )

                self.assertEqual(response.status_code, 200)

    def test_every_changelist_filter_choice_loads(self):
        for model in admin.site._registry:
            changelist_url = self.admin_url(model, "changelist")
            changelist = self.client.get(changelist_url).context["cl"]
            for spec in changelist.filter_specs:
                for choice in spec.choices(changelist):
                    with self.subTest(model=model._meta.label, filter=spec.title):
                        response = self.client.get(
                            changelist_url + choice["query_string"]
                        )

                        self.assertEqual(response.status_code, 200)

    def test_every_add_view_loads(self):
        for model in admin.site._registry:
            with self.subTest(model=model._meta.label):
                response = self.client.get(self.admin_url(model, "add"))

                self.assertEqual(response.status_code, 200)

    def test_change_view_of_existing_objects_loads(self):
        for model in admin.site._registry:
            obj = model._default_manager.order_by("pk").first()
            if obj is None:
                continue
            with self.subTest(model=model._meta.label):
                response = self.client.get(self.admin_url(model, "change", obj.pk))

                self.assertEqual(response.status_code, 200)

    def test_user_password_change_view_loads(self):
        response = self.client.get(
            reverse("admin:auth_user_password_change", args=[self.superuser.pk])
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
