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
        for model in admin.site._registry:
            changelist_url = self.admin_url(model, "changelist")
            changelist = self.client.get(changelist_url).context["cl"]
            for spec in changelist.filter_specs:
                for choice in self.distinct_filter_choices(spec, changelist):
                    with self.subTest(model=model._meta.label, filter=spec.title):
                        response = self.client.get(
                            changelist_url + choice["query_string"]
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

    def test_user_password_change_view_loads(self):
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

    def test_sidebar_titles_match_model_names(self):
        for group in settings.UNFOLD["SIDEBAR"]["navigation"]:
            for item in group["items"]:
                model = resolve(str(item["link"])).func.model_admin.model
                with self.subTest(model=model._meta.label), translation.override("en"):
                    self.assertEqual(
                        str(item["title"]), capfirst(model._meta.verbose_name_plural)
                    )

    def test_site_icon_uses_static_url(self):
        self.client.force_login(self.superuser)

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(
            response.context["site_icon"]["light"],
            static("img/phasesix_logo_admin.png"),
        )


class MarkupHtmlTests(SimpleTestCase):
    """``markup_html`` caches the HTML of short texts and stays sanitized."""

    def setUp(self):
        from phasesix import utils

        self.utils = utils
        utils._cached_markup_html.cache_clear()

    def test_cached_html_is_the_same_and_rendered_once(self):
        text = "Hello **world**\n\n> quote\nafter"

        first = self.utils.markup_html(text)
        second = self.utils.markup_html(text)

        self.assertEqual(first, second)
        self.assertIn("<strong>world</strong>", first)
        self.assertEqual(self.utils._cached_markup_html.cache_info().hits, 1)

    def test_cached_html_stays_sanitized(self):
        for _ in range(2):
            html = self.utils.markup_html(
                "<script>alert(1)</script> [x](javascript:alert(1)) <img src=x onerror=alert(1)>"
            )
            self.assertNotIn("<script>", html)
            self.assertNotIn("javascript:", html)
            self.assertNotIn("onerror", html)

    def test_texts_over_the_limit_are_not_cached(self):
        limit = self.utils.MARKUP_CACHED_CHARACTERS

        self.utils.markup_html("a" * limit)
        self.utils.markup_html("b" * (limit + 1))
        html = self.utils.markup_html("b" * (limit + 1))

        info = self.utils._cached_markup_html.cache_info()
        self.assertEqual(info.currsize, 1)
        self.assertEqual(info.hits, 0)
        self.assertEqual(html, f"<p>{'b' * (limit + 1)}</p>")

    def test_the_cache_keeps_at_most_its_entry_limit(self):
        for number in range(self.utils.MARKUP_CACHED_TEXTS + 10):
            self.utils.markup_html(f"text {number}")

        info = self.utils._cached_markup_html.cache_info()
        self.assertEqual(info.maxsize, self.utils.MARKUP_CACHED_TEXTS)
        self.assertEqual(info.currsize, self.utils.MARKUP_CACHED_TEXTS)

    def test_other_tags_long_texts_and_unsanitized_html_are_kept_apart(self):
        text = "<span>bold</span> *em*"

        sanitized = self.utils.markup_html(text)
        unsanitized = self.utils.markup_html(text, sanitize=False)
        stripped = self.utils.markup_html(text, tags={"em"}, attributes={}, strip=True)
        self.utils.markup_html("x" * (self.utils.MARKUP_CACHED_CHARACTERS + 1))

        self.assertIn("&lt;span&gt;", sanitized)
        self.assertIn("<span>bold</span>", unsanitized)
        self.assertEqual(stripped, "bold <em>em</em>")
        # Only the two texts with the default tags were cached.
        self.assertEqual(self.utils._cached_markup_html.cache_info().currsize, 2)
