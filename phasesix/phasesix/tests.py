import contextlib
import io
import tempfile
import tomllib
from pathlib import Path
from unittest import mock

from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib import admin
from django.contrib.admin import SimpleListFilter
from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.cache import caches
from django.core.cache.backends.redis import RedisCache
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import OperationalError, connection
from django.http import HttpResponse, QueryDict
from django.templatetags.static import static
from django.test import (
    AsyncClient,
    Client,
    RequestFactory,
    SimpleTestCase,
    TestCase,
    TransactionTestCase,
    override_settings,
)
from django.urls import path, resolve, reverse
from django.utils import translation
from django.utils.text import capfirst
from PIL import Image
from unfold.admin import InlineModelAdmin, ModelAdmin

from apps.rules.models import Extension
from apps.worlds.models import World
from phasesix import healthcheck, version
from phasesix import urls as project_urls
from phasesix.admin_dashboard import dashboard_callback
from phasesix.transactions import atomic_without_cache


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
            if model._meta.app_label == "table":
                # Taflor ships its own admins.
                continue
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


@override_settings(
    DEBUG=False, ALLOWED_HOSTS=["phasesix.org"], SECURE_SSL_REDIRECT=True
)
class HealthCheckTests(TestCase):
    """``/healthz`` answers before any other middleware and never mails."""

    def get_health(self):
        return self.client.get("/healthz", headers={"host": "localhost:4444"})

    def test_healthy_answers_ok_without_world_lookup_or_redirect(self):
        with self.assertNumQueries(0):
            response = self.get_health()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode(), f"ok\nversion: {version.version()}")
        self.assertEqual(response["Content-Type"], "text/plain")

        with (
            self.subTest("through the proxy"),
            mock.patch.object(connection.Database, "connect") as connect,
        ):
            response = self.client.get(
                "/healthz",
                headers={"host": "phasesix.org", "x-forwarded-for": "203.0.113.7"},
                secure=True,
            )
            self.assertEqual(response.status_code, 404)
            connect.assert_not_called()

    def test_failed_check_answers_503_without_mail_or_request_error(self):
        db_down = mock.patch.object(
            connection.Database,
            "connect",
            side_effect=connection.Database.OperationalError("down"),
        )
        cache_down = mock.patch.object(
            caches["default"], "set", side_effect=ConnectionError("down")
        )
        cases = [
            ("db: fail, cache: ok", [db_down]),
            ("db: ok, cache: fail", [cache_down]),
            ("db: fail, cache: fail", [db_down, cache_down]),
        ]
        for body, patches in cases:
            with self.subTest(body), contextlib.ExitStack() as stack:
                for patch in patches:
                    stack.enter_context(patch)
                with (
                    self.assertNoLogs("django.request"),
                    self.assertLogs("phasesix.healthcheck", "WARNING"),
                ):
                    response = self.get_health()
                self.assertEqual(response.status_code, 503)
                self.assertEqual(
                    response.content.decode(),
                    f"{body}\nversion: {version.version()}",
                )
                self.assertEqual(mail.outbox, [])

    def test_checks_use_their_own_short_timeouts(self):
        with mock.patch.object(connection.Database, "connect") as connect:
            healthcheck.check_db()
        kwargs = connect.call_args.kwargs
        self.assertEqual(kwargs["connect_timeout"], healthcheck.TIMEOUT_SECONDS)
        # pgbouncer refuses untracked startup parameters such as options.
        self.assertNotIn("options", kwargs)
        db = connect.return_value.__enter__.return_value
        db.transaction.assert_called_once_with()
        self.assertEqual(
            db.execute.call_args_list,
            [
                mock.call("SET LOCAL statement_timeout = '3s'"),
                mock.call("SELECT 1"),
            ],
        )

        cache = RedisCache("redis://cache.invalid:6379", {})
        with mock.patch("redis.Redis.from_url") as from_url:
            healthcheck.check_cache(cache)
        from_url.assert_called_once_with(
            "redis://cache.invalid:6379",
            socket_connect_timeout=healthcheck.TIMEOUT_SECONDS,
            socket_timeout=healthcheck.TIMEOUT_SECONDS,
        )
        # A write: a Redis in MISCONF answers PING but refuses writes.
        from_url.return_value.set.assert_called_once_with(
            healthcheck.REDIS_KEY, "ok", ex=10
        )


class VersionTests(TestCase):
    """The release from pyproject.toml in the footer and /healthz (RELEASING.md)."""

    def setUp(self):
        version.version.cache_clear()
        version.commit.cache_clear()
        self.addCleanup(version.version.cache_clear)
        self.addCleanup(version.commit.cache_clear)

    def image_dir(self, commit_hash):
        """A BASE_DIR like the image's /app: pyproject.toml and the commit file."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / "pyproject.toml").write_text(
            '[project]\nname = "phasesix"\nversion = "1.2.3"\n'
        )
        (base / "git_commit_hash.txt").write_text(commit_hash + "\n")
        return base

    def test_version_is_semver_and_matches_the_lock_file(self):
        self.assertRegex(version.version(), r"^[0-9]+\.[0-9]+\.[0-9]+$")
        lock = tomllib.loads(
            (Path(settings.BASE_DIR) / "uv.lock").read_text(encoding="utf-8")
        )
        locked = next(p for p in lock["package"] if p["name"] == "phasesix")
        self.assertEqual(locked["version"], version.version())

    def test_image_build_has_version_and_commit(self):
        with override_settings(BASE_DIR=self.image_dir("0123456789abcdef" * 2)):
            self.assertEqual(version.version(), "1.2.3")
            self.assertEqual(version.commit(), "0123456789abcdef" * 2)
            response = self.client.get("/healthz", headers={"host": "localhost:4444"})
            self.assertEqual(response.content.decode(), "ok\nversion: 1.2.3 (01234567)")

    def test_empty_commit_file_counts_as_no_commit(self):
        # The image build without a GIT_COMMIT_HASH argument writes an empty line.
        with override_settings(BASE_DIR=self.image_dir("")):
            self.assertEqual(version.commit(), "")

    def test_unreadable_pyproject_gives_unknown_and_healthz_still_answers(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        broken = Path(tmp.name) / "broken"
        broken.mkdir()
        (broken / "pyproject.toml").write_text("[project\n")
        for base in (Path(tmp.name), broken):  # missing, then not TOML
            version.version.cache_clear()
            with (
                self.subTest(base=base.name),
                override_settings(BASE_DIR=base),
                self.assertLogs("phasesix.version", "WARNING"),
            ):
                self.assertEqual(version.version(), "unknown")
                response = self.client.get(
                    "/healthz", headers={"host": "localhost:4444"}
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content.decode(), "ok\nversion: unknown")

    def test_footer_context_on_every_brand(self):
        World.objects.create(
            name_de="Tirakan",
            brand_name_de="Tirakans Reiche",
            slug="tirakan",
            dns_domain_name="tirakans-reiche.de",
            scss_file="theme/tirakan.scss",
            brand_logo="brand_logos/tirakan.png",
        )
        client = Client(raise_request_exception=False)
        cases = (
            ("fedcba9876543210", "fedcba98"),
            ("", ""),  # a checkout without git_commit_hash.txt contents
        )
        for commit_hash, shown in cases:
            base = self.image_dir(commit_hash)
            for host in ("testserver", "tirakans-reiche.de"):
                version.version.cache_clear()
                version.commit.cache_clear()
                with (
                    self.subTest(host=host, commit=shown),
                    override_settings(BASE_DIR=base, ALLOWED_HOSTS=[host]),
                ):
                    response = client.get("/no-such-page/", headers={"host": host})
                    self.assertEqual(response.status_code, 404)
                    self.assertTemplateUsed(response, "base.html")
                    self.assertEqual(response.context["phasesix_version"], "1.2.3")
                    self.assertEqual(response.context["phasesix_commit"], shown)


class MarkupHtmlTests(SimpleTestCase):
    """``markup_html`` caches the HTML of short texts and stays sanitized."""

    def setUp(self):
        from phasesix import utils

        self.utils = utils
        utils._cached_markup_html.cache_clear()
        utils._cached_short_markup_html.cache_clear()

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
        self.assertEqual(utils._cached_short_markup_html.cache_info().hits, 1)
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
        info = utils._cached_short_markup_html.cache_info()
        self.assertEqual((info.currsize, info.hits), (2, 1))
        self.assertEqual(utils._cached_markup_html.cache_info().currsize, 0)

        for number in range(utils.MARKUP_CACHED_SHORT_TEXTS + 10):
            utils.markup_html(f"text {number}")
        info = utils._cached_short_markup_html.cache_info()
        self.assertEqual(info.maxsize, utils.MARKUP_CACHED_SHORT_TEXTS)
        self.assertEqual(info.currsize, utils.MARKUP_CACHED_SHORT_TEXTS)

    def test_longer_texts_have_a_smaller_cache_of_their_own(self):
        utils = self.utils
        padding = "a" * utils.MARKUP_SHORT_CHARACTERS

        for number in range(utils.MARKUP_CACHED_TEXTS + 10):
            utils.markup_html(f"{padding} {number}")
        utils.markup_html(f"{padding} 0")

        info = utils._cached_markup_html.cache_info()
        self.assertEqual(info.maxsize, utils.MARKUP_CACHED_TEXTS)
        self.assertEqual(info.currsize, utils.MARKUP_CACHED_TEXTS)
        # Pushed out by the newer ones, the first text missed again.
        self.assertEqual(info.hits, 0)
        self.assertEqual(utils._cached_short_markup_html.cache_info().currsize, 0)


def _raise(exception):
    def view(request):
        raise exception

    return view


# The URLconf of ErrorPageTests: views that raise, and the project's error handlers.
urlpatterns = [
    path("bad/", _raise(SuspiciousOperation("bad"))),
    path("denied/", _raise(PermissionDenied())),
    path("broken/", _raise(RuntimeError("broken"))),
    path("unavailable/", lambda request: HttpResponse(status=503)),
    *project_urls.urlpatterns,
]
handler400 = project_urls.handler400
handler403 = project_urls.handler403
handler404 = project_urls.handler404
handler500 = project_urls.handler500


def broken_context_processor(request):
    raise RuntimeError("broken context")


@override_settings(DEBUG=False, ALLOWED_HOSTS=["*"], ROOT_URLCONF="phasesix.tests")
class ErrorPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.world = World.objects.create(
            name_de="Tirakan",
            brand_name_de="Tirakans Reiche",
            brand_name_en="Realms of Tirakan",
            slug="tirakan",
            dns_domain_name="tirakans-reiche.de",
            scss_file="theme/tirakan.scss",
            brand_logo="brand_logos/tirakan.png",
        )

    def setUp(self):
        self.client = Client(raise_request_exception=False)

    def test_client_errors_render_the_site_layout_with_their_status(self):
        for url, status in (("/bad/", 400), ("/denied/", 403), ("/no-such-page/", 404)):
            with self.subTest(status=status):
                response = self.client.get(
                    url, headers={"referer": "http://testserver/rules/"}
                )
                self.assertEqual(response.status_code, status)
                self.assertTemplateUsed(response, "errors/error.html")
                self.assertTemplateUsed(response, "base.html")
                self.assertEqual(response.context["status_code"], status)
                self.assertEqual(
                    response.context["back_url"], "http://testserver/rules/"
                )

        # A foreign referer is no way back; a brand host keeps its brand.
        response = self.client.get(
            "/no-such-page/",
            headers={"referer": "https://evil.example/", "host": "tirakans-reiche.de"},
        )
        self.assertEqual(response.context["back_url"], "")
        self.assertEqual(response.context["brand_name"], "Tirakans Reiche")

        # A host outside ALLOWED_HOSTS gets the 400 page, not a 500 from asking for the host again.
        with override_settings(ALLOWED_HOSTS=["testserver"]):
            response = self.client.get(
                "/", headers={"host": "evil.example", "referer": "http://evil.example/"}
            )
        self.assertEqual(response.status_code, 400)
        self.assertTemplateUsed(response, "errors/error.html")

    def test_fetches_get_a_compact_fragment(self):
        """modals.js and sidebar_right.js put any answer into the page: no second nav and footer there."""
        referer = "http://testserver/campaigns/1/?tab=npcs"
        for headers in (
            {"sec-fetch-dest": "empty"},
            {"hx-request": "true"},
            {"x-requested-with": "XMLHttpRequest"},
        ):
            for url, status in (("/denied/", 403), ("/no-such-page/", 404)):
                with self.subTest(headers=headers, status=status):
                    response = self.client.get(
                        url, headers={**headers, "referer": referer}
                    )
                    self.assertEqual(response.status_code, status)
                    self.assertTemplateUsed(response, "errors/fragment.html")
                    self.assertTemplateNotUsed(response, "base.html")
                    # Logging in from a modal returns to the page that opened it.
                    self.assertEqual(
                        response.context["login_next"], "/campaigns/1/?tab=npcs"
                    )
                    self.assertIn("Sec-Fetch-Dest", response["Vary"])

        # Navigation, also into an iframe modal, keeps the full page.
        for destination in ("document", "iframe"):
            with self.subTest(destination=destination):
                response = self.client.get(
                    "/denied/", headers={"sec-fetch-dest": destination}
                )
                self.assertTemplateUsed(response, "errors/error.html")
                self.assertEqual(response.context["login_next"], "/denied/")

    def test_server_error_renders_standalone_with_the_brand(self):
        cases = (
            # A failing view: the middleware set request.world.
            ("de", {"host": "tirakans-reiche.de"}, "Tirakans Reiche"),
            ("en", {"host": "tirakans-reiche.de"}, "Realms of Tirakan"),
            ("de", {}, "Phase Six"),
        )
        for language, headers, brand in cases:
            with self.subTest(language=language, brand=brand):
                self.client.cookies["django_language"] = language
                response = self.client.get("/broken/", headers=headers)
                self.assertEqual(response.status_code, 500)
                self.assertTemplateUsed(response, "errors/500.html")
                self.assertTemplateNotUsed(response, "base.html")
                self.assertContains(response, f"- {brand}</title>", status_code=500)
                self.assertContains(
                    response, f'<html lang="{language}"', status_code=500
                )

    def test_a_failing_mail_server_leaves_server_errors_their_response(self):
        """The admins get every 5xx by mail; with the mail server down the
        response still goes out (Django's handler raises with MAILERS)."""
        refused = {
            "default": {
                "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                "OPTIONS": {"host": "127.0.0.1", "port": 1},
            }
        }
        with mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            for url, status in (("/broken/", 500), ("/unavailable/", 503)):
                with self.subTest(url=url):
                    with override_settings(MAILERS=refused):
                        response = self.client.get(url)
                    self.assertEqual(response.status_code, status)
            self.assertIn(
                "Could not mail the error to the admins: ConnectionRefusedError",
                stderr.getvalue(),
            )
        self.assertNotIn(settings.ADMINS[0], stderr.getvalue())

        # With a working mailer they get it.
        self.client.get("/unavailable/")
        self.assertEqual(mail.outbox[-1].to, settings.ADMINS)

    def test_server_error_renders_when_the_database_and_context_fail(self):
        """No database for the world middleware: the brand comes from the host, without a query."""
        middleware = "apps.worlds.middleware.WorldFromDomainNameMiddleware._get_world"
        with (
            mock.patch(middleware, side_effect=OperationalError("database down")),
            self.assertNumQueries(0),
        ):
            response = self.client.get("/", headers={"host": "division-v.de"})
        self.assertEqual(response.status_code, 500)
        self.assertContains(response, "- NEXUS Abteilung V</title>", status_code=500)

        # A broken context processor fails the 404 page; the 500 page still renders.
        templates = [
            {
                **settings.TEMPLATES[0],
                "OPTIONS": {
                    **settings.TEMPLATES[0]["OPTIONS"],
                    "context_processors": [
                        *settings.TEMPLATES[0]["OPTIONS"]["context_processors"],
                        "phasesix.tests.broken_context_processor",
                    ],
                },
            }
        ]
        with override_settings(TEMPLATES=templates):
            response = self.client.get("/no-such-page/")
        self.assertEqual(response.status_code, 500)
        self.assertTemplateUsed(response, "errors/500.html")

        # Should even that template fail, a plain page remains.
        with mock.patch(
            "phasesix.error_views.loader.get_template", side_effect=RuntimeError
        ):
            response = self.client.get("/broken/")
        self.assertContains(response, "Server Error (500)", status_code=500)


def _drop_other_database_connections():
    """Cut every other connection to this test database, as an idle timeout of the server or network does."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE datname = current_database() AND pid <> pg_backend_pid()"
        )


@override_settings(DEBUG=False, ALLOWED_HOSTS=["*"], ROOT_URLCONF="phasesix.tests")
class ErrorPageConnectionTests(TransactionTestCase):
    """Under ASGI the 4xx handlers run in a worker thread of their own, with their own database connection.

    A TransactionTestCase, because that connection only sees committed rows. A brand page queries the database
    (the world's extension in the footer), so a stale connection kept in that thread turned every brand 404 and
    403 into a 500.
    """

    def setUp(self):
        extension = Extension.objects.create(
            name_de="Tirakan", identifier="tirakan", type=Extension.TYPE_WORLD
        )
        buffer = io.BytesIO()
        Image.new("RGB", (40, 30), "red").save(buffer, format="PNG")
        self.worlds = [
            World.objects.create(
                name_de="Tirakan",
                brand_name_de="Tirakans Reiche",
                slug="tirakan",
                dns_domain_name="tirakans-reiche.de",
                scss_file="theme/tirakan.scss",
                brand_logo="brand_logos/tirakan.png",
                extension=extension,
                image=SimpleUploadedFile("tirakan.png", buffer.getvalue()),
            ),
            World.objects.create(
                name_de="Nexus",
                brand_name_de="NEXUS Abteilung V",
                slug="nexus",
                dns_domain_name="division-v.de",
                scss_file="theme/nexus.scss",
                brand_logo="brand_logos/nexus.png",
                extension=extension,
            ),
        ]
        self.async_client = AsyncClient(raise_request_exception=False)

    async def test_brand_client_errors_survive_a_dropped_database_connection(self):
        for world in self.worlds:
            for url, status in (("/no-such-page/", 404), ("/denied/", 403)):
                with self.subTest(host=world.dns_domain_name, status=status):
                    for _ in range(2):
                        # As nginx sends it; the AsyncClient joins a "host" header to its own.
                        response = await self.async_client.get(
                            url, headers={"x-forwarded-host": world.dns_domain_name}
                        )
                        self.assertEqual(response.status_code, status)
                        self.assertTemplateUsed(response, "errors/error.html")
                        self.assertEqual(
                            response.context["brand_name"], world.brand_name
                        )
                        await sync_to_async(_drop_other_database_connections)()


class TestRunnerLanguageTests(SimpleTestCase):
    def test_each_test_starts_in_the_default_language(self):
        """A test client request leaves its language active on the thread;
        the runner's results put the default back around every test, in the
        workers as in a run in one process."""
        from phasesix.test_runner import (
            DefaultLanguageRemoteTestResult,
            PhaseSixTestRunner,
        )

        self.addCleanup(translation.deactivate)
        serial = PhaseSixTestRunner(parallel=1).get_resultclass()
        results = {
            "worker": DefaultLanguageRemoteTestResult(),
            "one process": serial(io.StringIO(), descriptions=False, verbosity=0),
        }
        for where, result in results.items():
            with self.subTest(where=where):
                translation.activate("en")
                result.startTest(self)
                self.assertEqual(translation.get_language(), settings.LANGUAGE_CODE)
                translation.activate("en")
                result.stopTest(self)
                self.assertEqual(translation.get_language(), settings.LANGUAGE_CODE)


class CachalotSettingsTests(SimpleTestCase):
    def test_cachalot_caches_the_default_database(self):
        """The runner turns cachalot off, so no other test notices when it
        covers no database (as with the engine alias "postgresql_psycopg2").
        This reads the project settings as they are outside the tests."""
        from cachalot import settings as cachalot
        from django.apps import apps

        from phasesix import settings as project

        self.assertTrue(getattr(project, "CACHALOT_ENABLED", True))
        self.assertIn(
            project.CACHES["default"]["BACKEND"], cachalot.SUPPORTED_CACHE_BACKENDS
        )
        # The converter reads settings.DATABASES, the project's own dict
        # (the test setup only renames the database in it).
        self.assertIs(settings.DATABASES, project.DATABASES)
        databases = cachalot.Settings.converters["CACHALOT_DATABASES"](
            getattr(project, "CACHALOT_DATABASES", cachalot.SUPPORTED_ONLY)
        )
        self.assertIn("default", databases)

        tables = {model._meta.db_table for model in apps.get_models()}
        for table in project.CACHALOT_UNCACHABLE_TABLES:
            with self.subTest(table=table):
                self.assertIn(table, tables | {"django_migrations"})


class AtomicWithoutCacheTests(TestCase):
    def test_the_cache_is_off_inside_and_back_after_an_error(self):
        """What it protects from needs two processes and cachalot, which the
        tests run without."""
        from cachalot.api import LOCAL_STORAGE

        def cached():
            return getattr(LOCAL_STORAGE, "cachalot_enabled", None)

        for name, error in (("kept", None), ("undone", ValueError)):
            with (
                self.subTest(name),
                mock.patch.object(LOCAL_STORAGE, "cachalot_enabled", True, create=True),
            ):
                with contextlib.suppress(ValueError), atomic_without_cache():
                    User.objects.create_user(name)
                    self.assertFalse(cached())
                    if error:
                        raise error
                self.assertTrue(cached())
                self.assertEqual(
                    User.objects.filter(username=name).exists(), error is None
                )
