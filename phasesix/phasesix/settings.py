import os

from django.templatetags.static import static
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

load_dotenv(os.path.join(BASE_DIR, ".env"))

BASE_URL = os.environ["BASE_URL"]
SECRET_KEY = os.environ["SECRET_KEY"]
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_TRANSLATION_MODEL = os.environ.get("OPENAI_TRANSLATION_MODEL", "gpt-5.4-mini")
OPENAI_PLOT_MODEL = os.environ.get("OPENAI_PLOT_MODEL", OPENAI_TRANSLATION_MODEL)
OPENAI_IMAGE_MODEL = os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-2")

ADMINS = ["sven@broeckling.de"]

DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 365  # 1 year

DEBUG = os.environ["DEBUG"] == "True"
DEBUG_TOOLBAR = os.environ.get("DEBUG_TOOLBAR", "False") == "True"

ALLOWED_HOSTS = os.environ["ALLOWED_HOSTS"].split(",")
CSRF_TRUSTED_ORIGINS = [f"https://{a}" for a in ALLOWED_HOSTS]

USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
RATELIMIT_IP_META_KEY = "HTTP_X_FORWARDED_FOR"

ASGI_APPLICATION = "phasesix.asgi.application"
REDIS_HOST = os.environ["REDIS_HOST"]
REDIS_PORT = int(os.environ["REDIS_PORT"])
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            # Channels uses blocking Redis reads that intentionally outlive
            # redis-py's default socket timeout.
            "hosts": [
                {
                    "host": REDIS_HOST,
                    "port": REDIS_PORT,
                    "socket_timeout": None,
                }
            ],
        },
    },
}

ACCOUNT_ACTIVATION_DAYS = 7
LOGIN_URL = reverse_lazy("login")

INSTALLED_APPS = [
    "unfold",
    "unfold.contrib.filters",
    "unfold.contrib.forms",
    "unfold.contrib.inlines",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.humanize",
    "daphne",
    "channels",
    "django.contrib.staticfiles",
    "django_registration",
    "django_extensions",
    "django_bootstrap5",
    "cachalot",
    "bootyprint",
    "reversion",
    "django_htmx",
    "sorl.thumbnail",
    "compressor",
    "apps.modals_sidebars",
    "apps.characters",
    "apps.essential_characters",  # Migration-only shell for the retired mechanic.
    "apps.rulebook",
    "apps.forum",
    "apps.portal",
    "apps.curators_desk",
    "apps.armory",
    "apps.worlds",
    "apps.homebrew",
    "apps.rules",
    "apps.magic",
    "apps.horror",
    "apps.pantheon",
    "apps.body_modifications",
    "apps.vehicles",
    "apps.campaigns",
    "apps.plots",
    "apps.potions",
    "apps.api",
    "apps.table",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.worlds.middleware.WorldFromDomainNameMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

if DEBUG:
    INTERNAL_IPS = ["127.0.0.1"]
    if DEBUG_TOOLBAR:
        INSTALLED_APPS.append("debug_toolbar")
        MIDDLEWARE.insert(0, "debug_toolbar.middleware.DebugToolbarMiddleware")
        DEBUG_TOOLBAR_PANELS = [
            "debug_toolbar.panels.history.HistoryPanel",
            "debug_toolbar.panels.versions.VersionsPanel",
            "debug_toolbar.panels.timer.TimerPanel",
            "debug_toolbar.panels.settings.SettingsPanel",
            "debug_toolbar.panels.headers.HeadersPanel",
            "debug_toolbar.panels.request.RequestPanel",
            "debug_toolbar.panels.sql.SQLPanel",
            "debug_toolbar.panels.staticfiles.StaticFilesPanel",
            "debug_toolbar.panels.templates.TemplatesPanel",
            "debug_toolbar.panels.cache.CachePanel",
            "debug_toolbar.panels.signals.SignalsPanel",
            "debug_toolbar.panels.redirects.RedirectsPanel",
            "debug_toolbar.panels.profiling.ProfilingPanel",
            "cachalot.panels.CachalotPanel",
        ]

ROOT_URLCONF = "phasesix.urls"


TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            os.path.join(BASE_DIR, "templates"),
        ],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.worlds.context_processors.brand_information",
            ],
        },
    },
]

BOOTYPRINT = {
    "DEFAULT_TEMPLATE": "bootyprint/default.html",
    "PDF_OPTIONS": {
        "media_type": "print",
        "pdf_identifier": None,
        "pdf_variant": None,
        "pdf_version": None,
        "pdf_forms": False,
        "uncompressed_pdf": False,
        "custom_metadata": False,
        "srgb": True,
        "optimize_images": True,
        "jpeg_quality": 95,
        "presentational_hints": False,
        "dpi": 96,
        "full_fonts": True,
        "hinting": True,
    },
    "CACHE_ENABLED": False,
    "CACHE_TIMEOUT": 60 * 60 * 24,  # 24 hours
}

WSGI_APPLICATION = "phasesix.wsgi.application"
TEST_RUNNER = "phasesix.test_runner.PhaseSixTestRunner"

# PostgreSQL only: tests and development run on it as production does.
DATABASES = {
    "default": {
        "ENGINE": os.environ.get("DATABASE_ENGINE", "django.db.backends.postgresql"),
        "NAME": os.environ["DATABASE_NAME"],
        "USER": os.environ["DATABASE_USER"],
        "PASSWORD": os.environ["DATABASE_PASSWORD"],
        "HOST": os.environ["DATABASE_HOST"],
        "PORT": int(os.environ["DATABASE_PORT"]),
    }
}

SILENCED_SYSTEM_CHECKS = [
    "cachalot.W001",
    "cachalot.W002",
]  # cachalot complaining about wrong redis cache, but uses it
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": f"redis://{REDIS_HOST}:{REDIS_PORT}",
        "KEY_PREFIX": "phasesix_cache",
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


def gettext(s):
    """Mark strings for makemessages; settings cannot use the real gettext."""
    return s


LANGUAGE_CODE = "de"
LANGUAGES = (
    ("de", gettext("German")),
    ("en", gettext("English")),
)
LOCALE_PATHS = [os.path.join(BASE_DIR, "locale")]

DEFAULT_FROM_EMAIL = os.environ["DEFAULT_FROM_EMAIL"]
SERVER_EMAIL = os.environ["DEFAULT_FROM_EMAIL"]
EMAIL_HOST = os.environ["EMAIL_HOST"]
EMAIL_HOST_PASSWORD = os.environ["EMAIL_PASSWORD"]
EMAIL_HOST_USER = os.environ["EMAIL_USER"]
EMAIL_PORT = int(os.environ["EMAIL_PORT"])
EMAIL_USE_TLS = os.environ["EMAIL_USE_TLS"] == "True"

TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = os.environ.get("STATIC_URL", "static/")
STATIC_ROOT = os.path.join(
    BASE_DIR, os.environ.get("STATIC_ROOT_RELATIVE", "static_files")
)
STATICFILES_FINDERS = [
    "django.contrib.staticfiles.finders.FileSystemFinder",
    "django.contrib.staticfiles.finders.AppDirectoriesFinder",
    "compressor.finders.CompressorFinder",
]

COMPRESS_ENABLED = not DEBUG
COMPRESS_ROOT = STATIC_ROOT
COMPRESS_PRECOMPILERS = (("text/x-scss", "django_libsass.SassCompiler"),)

MEDIA_URL = os.environ.get("MEDIA_URL", "/media/")
MEDIA_ROOT = os.path.join(
    BASE_DIR, os.environ.get("MEDIA_ROOT_RELATIVE", "media_files")
)

# Size limit of files uploaded to a virtual table (apps.table).
TABLE_MAX_UPLOAD_MB = 50
# Uploaded table images are downscaled to this size on their longest side.
TABLE_MAX_IMAGE_PX = 4096
# Larger images are refused before decoding (decompression bombs).
TABLE_MAX_IMAGE_PIXELS = 64_000_000
# Importing 3D props from free sites in the admin (apps.table.prop_import).
# Poly Haven needs no key; without a key the other site is not offered.
POLY_PIZZA_API_KEY = os.environ.get("POLY_PIZZA_API_KEY", "")
SKETCHFAB_API_TOKEN = os.environ.get("SKETCHFAB_API_TOKEN", "")
# Largest .glb (or packed glTF) an import may fetch, in MB.
TABLE_PROP_MAX_MB = 30

RULEBOOK_ROOT = os.path.join(BASE_DIR, "apps", "rulebook", "static", "rulebook")

LOGIN_REDIRECT_URL = "/"

UNFOLD = {
    "SITE_TITLE": "Phase Six",
    "SITE_HEADER": "Phase Six",
    # Resolved per request so STATIC_URL (and hashed storage names) apply.
    "SITE_ICON": {
        "light": lambda request: static("img/phasesix_logo_admin.png"),
        "dark": lambda request: static("img/phasesix_logo_admin.png"),
    },
    "SITE_FAVICONS": [
        {
            "rel": "icon",
            "sizes": "128x128",
            "type": "image/png",
            "href": lambda request: static("img/phasesix_logo_admin.png"),
        },
    ],
    "DASHBOARD_CALLBACK": "phasesix.admin_dashboard.dashboard_callback",
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": True,
        "navigation": [
            {
                "title": _("Characters and Campaigns"),
                "separator": True,
                "collapsible": False,
                "items": [
                    {
                        "title": _("Users"),
                        "icon": "manage_accounts",
                        "link": reverse_lazy("admin:auth_user_changelist"),
                    },
                    {
                        "title": _("Characters"),
                        "icon": "person",
                        "link": reverse_lazy("admin:characters_character_changelist"),
                    },
                    {
                        "title": _("Campaigns"),
                        "icon": "map",
                        "link": reverse_lazy("admin:campaigns_campaign_changelist"),
                    },
                ],
            },
            {
                "title": _("Armory"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Items"),
                        "icon": "inventory_2",
                        "link": reverse_lazy("admin:armory_item_changelist"),
                    },
                    {
                        "title": _("Riot Gear"),
                        "icon": "shield",
                        "link": reverse_lazy("admin:armory_riotgear_changelist"),
                    },
                    {
                        "title": _("Weapons"),
                        "icon": "swords",
                        "link": reverse_lazy("admin:armory_weapon_changelist"),
                    },
                    {
                        "title": _("Currency Maps"),
                        "icon": "payments",
                        "link": reverse_lazy("admin:armory_currencymap_changelist"),
                    },
                    {
                        "title": _("Protection Types"),
                        "icon": "verified_user",
                        "link": reverse_lazy("admin:armory_protectiontype_changelist"),
                    },
                ],
            },
            {
                "title": _("Extensions"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Body Modifications"),
                        "icon": "precision_manufacturing",
                        "link": reverse_lazy(
                            "admin:body_modifications_bodymodification_changelist"
                        ),
                    },
                    {
                        "title": _("Horror Quirks"),
                        "icon": "psychology_alt",
                        "link": reverse_lazy("admin:horror_quirk_changelist"),
                    },
                    {
                        "title": _("Spells"),
                        "icon": "auto_fix_high",
                        "link": reverse_lazy("admin:magic_basespell_changelist"),
                    },
                    {
                        "title": _("Dieties"),
                        "icon": "account_balance",
                        "link": reverse_lazy("admin:pantheon_entity_changelist"),
                    },
                ],
            },
            {
                "title": _("Rules"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Extensions"),
                        "icon": "extension",
                        "link": reverse_lazy("admin:rules_extension_changelist"),
                    },
                    {
                        "title": _("Lineages"),
                        "icon": "family_history",
                        "link": reverse_lazy("admin:rules_lineage_changelist"),
                    },
                    {
                        "title": _("Character templates"),
                        "icon": "assignment_ind",
                        "link": reverse_lazy("admin:rules_template_changelist"),
                    },
                    {
                        "title": _("Book Chapters"),
                        "icon": "menu_book",
                        "link": reverse_lazy("admin:rulebook_chapter_changelist"),
                    },
                    {
                        "title": _("World Books"),
                        "icon": "auto_stories",
                        "link": reverse_lazy("admin:rulebook_worldbook_changelist"),
                    },
                    {
                        "title": _("Foes"),
                        "icon": "skull",
                        "link": reverse_lazy("admin:rules_foe_changelist"),
                    },
                ],
            },
            {
                "title": _("Worlds"),
                "separator": True,
                "collapsible": True,
                "items": [
                    {
                        "title": _("Languages"),
                        "icon": "translate",
                        "link": reverse_lazy("admin:worlds_language_changelist"),
                    },
                    {
                        "title": _("Worlds"),
                        "icon": "public",
                        "link": reverse_lazy("admin:worlds_world_changelist"),
                    },
                    {
                        "title": _("Wiki Pages"),
                        "icon": "article",
                        "link": reverse_lazy("admin:worlds_wikipage_changelist"),
                    },
                ],
            },
        ],
    },
}
