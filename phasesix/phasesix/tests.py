from django.conf import settings
from django.contrib import admin
from django.contrib.admin import SimpleListFilter
from django.contrib.auth.models import Group, User
from django.http import QueryDict
from django.templatetags.static import static
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import resolve, reverse
from django.utils import translation
from django.utils.text import capfirst
from unfold.admin import InlineModelAdmin, ModelAdmin

from phasesix.admin_dashboard import dashboard_callback


class AdminSmokeTestCase(TestCase):
    """A logged-in superuser for the admin smoke tests.

    The parallel test runner keeps each test class on one worker, so the
    admin page loads are split into two classes.
    """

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


class AdminChangelistSmokeTests(AdminSmokeTestCase):
    @staticmethod
    def distinct_filter_choices(spec, changelist):
        """The choices of ``spec`` that take different code paths.

        A field filter applies each of its values through the same lookup, so
        one choice per set of query parameters covers it; a SimpleListFilter's
        ``queryset()`` may branch on every value. "All" drops the parameters
        and is the plain changelist.
        """
        seen = set()
        for choice in spec.choices(changelist):
            parameters = frozenset(QueryDict(choice["query_string"].lstrip("?")))
            if not parameters or parameters in seen:
                continue
            if not isinstance(spec, SimpleListFilter):
                seen.add(parameters)
            yield choice

    def test_every_changelist_filter_choice_loads(self):
        for model, model_admin in admin.site._registry.items():
            changelist_url = self.admin_url(model, "changelist")
            response = self.client.get(changelist_url)
            with self.subTest(model=model._meta.label):
                self.assertEqual(response.status_code, 200)
            if model_admin.search_fields:
                with self.subTest(model=model._meta.label, search="test"):
                    search = self.client.get(changelist_url, {"q": "test"})

                    self.assertEqual(search.status_code, 200)
            changelist = response.context["cl"]
            for spec in changelist.filter_specs:
                for choice in self.distinct_filter_choices(spec, changelist):
                    with self.subTest(model=model._meta.label, filter=spec.title):
                        response = self.client.get(
                            changelist_url + choice["query_string"]
                        )

                        self.assertEqual(response.status_code, 200)


class AdminFormSmokeTests(AdminSmokeTestCase):
    def test_every_admin_uses_unfold(self):
        for model, model_admin in admin.site._registry.items():
            with self.subTest(model=model._meta.label):
                self.assertIsInstance(model_admin, ModelAdmin)
                for inline in model_admin.inlines:
                    self.assertTrue(issubclass(inline, InlineModelAdmin), inline)

    def test_every_add_view_loads(self):
        request = RequestFactory().get("/")
        request.user = self.superuser
        for model, model_admin in admin.site._registry.items():
            if not model_admin.has_add_permission(request):
                continue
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
        response = self.client.get(
            reverse("admin:auth_user_password_change", args=[self.superuser.pk])
        )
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
        self.assertEqual(
            response.context["site_icon"]["light"],
            static("img/phasesix_logo_admin.png"),
        )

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

    def test_sidebar_titles_match_model_names(self):
        for group in settings.UNFOLD["SIDEBAR"]["navigation"]:
            for item in group["items"]:
                model = resolve(str(item["link"])).func.model_admin.model
                with self.subTest(model=model._meta.label), translation.override("en"):
                    self.assertNotEqual(item["icon"], "people")
                    self.assertEqual(
                        str(item["title"]), capfirst(model._meta.verbose_name_plural)
                    )


class MarkupHtmlTests(SimpleTestCase):
    """``markup_html`` caches the HTML of short texts and stays sanitized."""

    def setUp(self):
        from phasesix import utils

        self.utils = utils
        utils._cached_markup_html.cache_clear()

    def test_cached_html_stays_sanitized(self):
        for _ in range(2):
            html = self.utils.markup_html(
                "<script>alert(1)</script> [x](javascript:alert(1)) <img src=x onerror=alert(1)>"
            )
            self.assertNotIn("<script>", html)
            self.assertNotIn("javascript:", html)
            self.assertNotIn("onerror", html)

    def test_only_short_texts_with_the_default_options_are_cached(self):
        utils = self.utils
        text = "<span>bold</span> *em*"

        sanitized = utils.markup_html(text)
        self.assertEqual(utils.markup_html(text), sanitized)
        self.assertEqual(utils._cached_markup_html.cache_info().hits, 1)
        unsanitized = utils.markup_html(text, sanitize=False)
        stripped = utils.markup_html(text, tags={"em"}, attributes={}, strip=True)
        long_text = "b" * (utils.MARKUP_CACHED_CHARACTERS + 1)
        utils.markup_html(long_text)
        long_html = utils.markup_html(long_text)

        self.assertIn("&lt;span&gt;", sanitized)
        self.assertIn("<em>em</em>", sanitized)
        self.assertIn("<span>bold</span>", unsanitized)
        self.assertEqual(stripped, "bold <em>em</em>")
        self.assertEqual(long_html, f"<p>{long_text}</p>")
        # Only the two texts with the default tags were cached, and hit once.
        info = utils._cached_markup_html.cache_info()
        self.assertEqual((info.currsize, info.hits), (2, 1))

        for number in range(utils.MARKUP_CACHED_TEXTS + 10):
            utils.markup_html(f"text {number}")
        info = utils._cached_markup_html.cache_info()
        self.assertEqual(info.maxsize, utils.MARKUP_CACHED_TEXTS)
        self.assertEqual(info.currsize, utils.MARKUP_CACHED_TEXTS)
