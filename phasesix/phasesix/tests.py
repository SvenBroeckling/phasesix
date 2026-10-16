from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import User
from django.templatetags.static import static
from django.test import RequestFactory, TestCase
from django.urls import reverse

from phasesix.admin_dashboard import dashboard_callback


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


class AdminDashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser(
            "dashboard-admin", "dashboard@example.com", "admin"
        )

    def test_index_renders_the_dashboard(self):
        self.client.force_login(self.superuser)

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin/dashboard/recent_card.html")
        self.assertEqual(
            [kpi["link"] for kpi in response.context["dashboard_kpis"]],
            [
                reverse("admin:auth_user_changelist"),
                reverse("admin:characters_character_changelist"),
                reverse("admin:campaigns_campaign_changelist"),
                reverse("admin:worlds_world_changelist"),
            ],
        )
        self.assertEqual(response.context["dashboard_kpis"][0]["total"], 1)
        self.assertContains(response, reverse("admin:rules_lineage_changelist"))

    def test_dashboard_needs_few_queries(self):
        request = RequestFactory().get("/admin/")
        request.user = self.superuser

        # 4 counts, 3 recent lists; permission checks are free for superusers.
        with self.assertNumQueries(7):
            dashboard_callback(request, {})

    def test_staff_without_permissions_sees_no_dashboard_data(self):
        staff = User.objects.create_user("staff", is_staff=True)
        self.client.force_login(staff)

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["dashboard_kpis"], [])
        self.assertEqual(response.context["dashboard_quick_links"], [])
        self.assertIsNone(response.context["dashboard_new_users"])

    def test_sidebar_links_resolve(self):
        self.client.force_login(self.superuser)

        for group in settings.UNFOLD["SIDEBAR"]["navigation"]:
            for item in group["items"]:
                with self.subTest(item=str(item["title"])):
                    self.assertNotEqual(item["icon"], "people")
                    response = self.client.get(str(item["link"]))
                    self.assertEqual(response.status_code, 200)

    def test_site_icon_uses_static_url(self):
        self.client.force_login(self.superuser)

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(
            response.context["site_icon"]["light"],
            static("img/phasesix_logo_admin.png"),
        )
