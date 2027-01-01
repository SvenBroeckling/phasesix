import os

from celery.schedules import crontab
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
# Start page images need transparent backgrounds, which gpt-image-2 refuses.
OPENAI_LEAD_IMAGE_MODEL = os.environ.get(
    "OPENAI_LEAD_IMAGE_MODEL", "gpt-image-2.5-flare"
)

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
    "django.contrib.postgres",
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
    "apps.content_warnings",
    "apps.potions",
    "apps.api",
    # The virtual table is Taflor (label "table"); apps.table_phasesix is PhaseSix's host for it.
    "taflor_server",
    "apps.table_links",
    "apps.table_phasesix",
    "apps.knowledge",
    "apps.search",
]

MIDDLEWARE = [
    # First: /healthz answers before the world lookup and host validation.
    "phasesix.healthcheck.HealthCheckMiddleware",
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
    "apps.worlds.middleware.WorldSlugRedirectMiddleware",
]

# Renamed worlds: old slug -> new slug. URLs with the old slug answer 301 with
# the new one (apps.worlds.middleware), the MCP reads the new documents (SL1).
WORLD_SLUG_REDIRECTS = {"projekt-2070": "sternlos"}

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
                "phasesix.version.version_context",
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
        # A literal: django-cachalot recognises the engine by this exact name
        # (it ignores Django's old alias "postgresql_psycopg2").
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["DATABASE_NAME"],
        "USER": os.environ["DATABASE_USER"],
        "PASSWORD": os.environ["DATABASE_PASSWORD"],
        "HOST": os.environ["DATABASE_HOST"],
        "PORT": int(os.environ["DATABASE_PORT"]),
        # ASGI: no persistent connections (Django docs); pgbouncer pools in
        # production.
        "CONN_MAX_AGE": 0,
        # pgbouncer's transaction pooling needs this (Django docs).
        "DISABLE_SERVER_SIDE_CURSORS": True,
    }
}

# The cache has its own Redis (maxmemory + allkeys-lru in production), so
# evicting cache keys never touches the Channels layer or the Celery broker,
# which stay on REDIS_HOST. Without CACHE_URL it shares that Redis.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": os.environ.get("CACHE_URL", f"redis://{REDIS_HOST}:{REDIS_PORT}"),
        "KEY_PREFIX": "phasesix_cache",
        # cachalot reads the cache on every ORM query: a hanging Redis fails
        # the request quickly instead of blocking it.
        "OPTIONS": {
            "socket_connect_timeout": 2,
            "socket_timeout": 2,
            "health_check_interval": 30,
        },
    }
}

# django-cachalot caches ORM queries in CACHES["default"]. Its keys would
# never expire by default; Redis maxmemory bounds the size, this the age.
CACHALOT_TIMEOUT = 60 * 60 * 24 * 7  # 7 days
# .iterator() is used for whole-table passes (the search rebuild); caching it
# would store the whole result.
CACHALOT_CACHE_ITERATORS = False
# Tables written so often that caching them only churns: sessions on every
# request, sorl's thumbnail store, and what play writes (tokens and fog on
# the virtual table, combat turns, dice rolls).
CACHALOT_UNCACHABLE_TABLES = (
    "django_migrations",
    "django_session",
    "thumbnail_kvstore",
    "table_tableobject",
    "table_combat",
    "table_combatant",
    "campaigns_roll",
)

# Django's defaults print request warnings and errors (4xx/5xx, e.g. a
# malformed multipart POST) only with DEBUG; send them to the container log too.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
        "require_debug_true": {"()": "django.utils.log.RequireDebugTrue"},
    },
    # Configuring the "django" logger resets its children, so the
    # "django.server" parts of Django's DEFAULT_LOGGING are repeated here.
    "formatters": {
        "django.server": {
            "()": "django.utils.log.ServerFormatter",
            "format": "[{server_time}] {message}",
            "style": "{",
        }
    },
    "handlers": {
        # As in Django's DEFAULT_LOGGING.
        "console": {
            "level": "INFO",
            "filters": ["require_debug_true"],
            "class": "logging.StreamHandler",
        },
        "django.server": {
            "level": "INFO",
            "class": "logging.StreamHandler",
            "formatter": "django.server",
        },
        # As in DEFAULT_LOGGING, but a failing mail server doesn't break the
        # request or the process that logged the error (phasesix/log.py).
        "mail_admins": {
            "level": "ERROR",
            "filters": ["require_debug_false"],
            "class": "phasesix.log.AdminEmailHandler",
        },
        "request_console": {
            "class": "logging.StreamHandler",
            "filters": ["require_debug_false"],
        },
    },
    "loggers": {
        "django": {"handlers": ["console", "mail_admins"], "level": "INFO"},
        "django.server": {
            "handlers": ["django.server"],
            "level": "INFO",
            "propagate": False,
        },
        "django.request": {"handlers": ["request_console"], "level": "WARNING"},
        # Content Security Policy violations of the table page, in the web log.
        "taflor_server.csp": {"handlers": ["request_console"], "level": "WARNING"},
    },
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
# Django 6.1's mailers (they replace the EMAIL_* settings); the env
# variables are the same as before. The test runner sends to locmem.
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": os.environ["EMAIL_HOST"],
            "port": int(os.environ["EMAIL_PORT"]),
            "username": os.environ["EMAIL_USER"],
            "password": os.environ["EMAIL_PASSWORD"],
            "use_tls": os.environ["EMAIL_USE_TLS"] == "True",
        },
    }
}

TIME_ZONE = "UTC"

# Celery (phasesix/celery.py): background tasks and the beat schedule. A worker
# (`celery -A phasesix worker`) runs the tasks, one beat (`celery -A phasesix beat`)
# enqueues the scheduled ones. Conventions for tasks: AGENTS.md, "Background tasks".
# Broker and results live in their own Redis database (1), apart from the cache and
# the channel layer (0).
CELERY_BROKER_URL = os.environ.get(
    "CELERY_BROKER_URL", f"redis://{REDIS_HOST}:{REDIS_PORT}/1"
)
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", CELERY_BROKER_URL)
# Fire and forget by default; a task that needs its result sets ignore_result=False.
CELERY_TASK_IGNORE_RESULT = True
CELERY_RESULT_EXPIRES = 60 * 60 * 24
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
# A task is acknowledged when it finished, so a crashed worker's task runs again:
# tasks must be idempotent. One task at a time per worker process.
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = 10 * 60
CELERY_TASK_TIME_LIMIT = 15 * 60
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_WORKER_SEND_TASK_EVENTS = True
CELERY_TASK_SEND_SENT_EVENT = True
# Without a worker (the dev server), tasks run inline in the request; DEBUG on means
# eager unless CELERY_TASK_ALWAYS_EAGER=False. The test runner always runs them eagerly.
CELERY_TASK_ALWAYS_EAGER = (
    os.environ.get("CELERY_TASK_ALWAYS_EAGER", str(DEBUG)) == "True"
)
CELERY_TASK_EAGER_PROPAGATES = True
# Beat times are Berlin time, whatever TIME_ZONE says.
CELERY_TIMEZONE = "Europe/Berlin"
CELERY_BEAT_SCHEDULE = {
    "delete-anonymous-characters": {
        "task": "apps.characters.tasks.delete_anonymous_characters",
        "schedule": crontab(hour=4, minute=0),
    },
    "rebuild-search-index": {
        "task": "apps.search.tasks.rebuild_search_index",
        "schedule": crontab(hour=4, minute=15),
    },
    # After the anonymous character cleanup, whose images it then finds unused.
    "clear-unused-images": {
        "task": "apps.portal.tasks.clear_unused_images",
        "schedule": crontab(hour=4, minute=30),
    },
    # Taflor's audit log (management pages) keeps its rows 365 days.
    "prune-table-audit": {
        "task": "apps.table_phasesix.tasks.prune_table_audit",
        "schedule": crontab(hour=4, minute=45),
    },
    # After clear-unused-images, which may free some.
    "check-upload-space": {
        "task": "apps.portal.tasks.check_upload_space",
        "schedule": crontab(hour=5, minute=0),
    },
}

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
    # The table's bundled client plugins (Taflor).
    "taflor_server.bundled.BundledPluginsFinder",
]

COMPRESS_ENABLED = not DEBUG
COMPRESS_ROOT = STATIC_ROOT
COMPRESS_PRECOMPILERS = (("text/x-scss", "django_libsass.SassCompiler"),)

MEDIA_URL = os.environ.get("MEDIA_URL", "/media/")
MEDIA_ROOT = os.path.join(
    BASE_DIR, os.environ.get("MEDIA_ROOT_RELATIVE", "media_files")
)

# The virtual table (Taflor): PhaseSix's host for it.
TABLE_HOST = "apps.table_phasesix.host.PhaseSixHost"
# The host's own table plugins (the phasesix system plugin, its skins, Taflor's dystopia-pack
# and Kanuba's map plugin, both copied from their releases, see RELEASING.md), one folder per
# plugin, bundled and served like Taflor's (Taflor docs/how-to/host-plugins.md).
TABLE_HOST_PLUGIN_DIRS = [os.path.join(BASE_DIR, "apps", "table_phasesix", "plugins")]
# The table migrations of the retired apps.table, up to its pass-1 set (Taflor SPEC §14.3):
# `manage.py taflor_adopt_tables` checks them on the switch and records Taflor's
# 0001_taflor_initial instead.
TABLE_ADOPTED_MIGRATIONS = [
    "0001_initial",
    "0002_scene_kind",
    "0003_dice_preferences",
    "0004_remove_scene_kind",
    "0005_table_settings",
    "0006_measure_kind",
    "0007_combat",
    "0008_pet_tokens",
    "0009_table_props",
    "0010_seed_table_props",
    "0011_prop_credits",
    "0012_tableobject_foe",
    "0013_copy_campaign_foes",
    "0014_remove_tableobject_campaign_foe",
    "0015_table_start_view",
    "0016_tableobject_path_kind",
    "0017_table_plot",
    "0018_cloth_pattern",
    "0019_remove_table_cloth_mode",
    "0020_table_preferences",
    "0021_strip_token_border_style",
    "0022_table_preferences_color_cursor",
    "0023_dice_effect_tint",
    "0024_tableobject_fog_explored",
    "0025_tableobject_fogged",
    "0026_savedview",
    "0027_add_marker_kind",
    "0028_effect_marker_size",
    "0029_gminfo_kind",
    "0030_convert_gm_notes",
    "0031_table_preferences_trail_style",
    "0032_die_kind",
    "0033_plot_item_links",
    "0034_tableobject_character_vehicle",
    "0035_pass1_expand",
    "0036_pass1_backfill",
    "0037_pass1_contract",
    "0038_pass1_userprefs",
]
# The table page's Content Security Policy stays report-only until the reports
# (logger taflor_server.csp) are quiet for a while; then "enforce".
TABLE_CSP = "report-only"
# What the table may install (Taflor's install policy, SPEC §10.10). Bundled plugins only,
# Taflor's and those of TABLE_HOST_PLUGIN_DIRS: nobody installs anything, GMs included, and
# the plugin registry is never read. GMs still switch the bundled plugins on and off per
# game on the management pages (/table/manage/), except those of TABLE_HOST_PLUGIN_DIRS:
# "required" keeps them on in every game (also where a game had switched them off), "locked"
# lets nobody but this setting change them. Written out, although the rest is Taflor's
# default for a host, so a change of that default doesn't change PhaseSix.
TABLE_PLUGINS = {
    "plugins": {
        "sources": ["bundled"],
        "gm_may_install": [],
        "preinstalled": [],
        "required": ["phasesix", "skin-phasesix", "dystopia-pack", "kanuba"],
        "locked": ["phasesix", "skin-phasesix", "dystopia-pack", "kanuba"],
    },
}
# Taflor's data folder: installed plugins (plugins/, which the management pages read even
# while TABLE_PLUGINS allows no installs) and game exports (transfer/, off in PhaseSix).
# Taflor serves installed plugins itself, so this is no folder under MEDIA_ROOT. Give it a
# volume of its own before allowing installs.
TABLE_DATA_DIR = os.path.join(
    BASE_DIR, os.environ.get("TABLE_DATA_DIR_RELATIVE", "taflor_data")
)
# The reverse proxy in front of the app, whose X-Forwarded-For the table trusts
# for client addresses (comma-separated addresses or networks).
TABLE_TRUSTED_PROXIES = [
    proxy.strip()
    for proxy in os.environ.get("TABLE_TRUSTED_PROXIES", "").split(",")
    if proxy.strip()
]
# Size limit of files uploaded to a virtual table: a Kanuba map with its tiles has up to
# about 130 MB. A reverse proxy has to let a little more through (README.md).
TABLE_MAX_UPLOAD_MB = 150
# With less free space (in GB of 10^9 bytes) on the file system of MEDIA_ROOT, the daily
# check_upload_space mails the ADMINS.
UPLOAD_MIN_FREE_GB = float(os.environ.get("UPLOAD_MIN_FREE_GB", "20"))
# Uploaded table images are downscaled to this size on their longest side.
TABLE_MAX_IMAGE_PX = 4096
# Larger images are refused before decoding (decompression bombs).
TABLE_MAX_IMAGE_PIXELS = 64_000_000
# Importing 3D props from free sites in the admin (taflor_server.prop_import).
# Poly Haven needs no key; without a key the other site is not offered.
POLY_PIZZA_API_KEY = os.environ.get("POLY_PIZZA_API_KEY", "")
SKETCHFAB_API_TOKEN = os.environ.get("SKETCHFAB_API_TOKEN", "")
# Largest .glb (or packed glTF) an import may fetch, in MB.
TABLE_PROP_MAX_MB = 30
# Largest image an LLM may upload through the LLM access (apps.knowledge).
KNOWLEDGE_MAX_IMAGE_BYTES = 10 * 1024 * 1024

RULEBOOK_ROOT = os.path.join(BASE_DIR, "apps", "rulebook", "static", "rulebook")

LOGIN_REDIRECT_URL = "/"


def _admin_nav(title, icon, changelist):
    """One Unfold sidebar item linking to ``admin:<changelist>_changelist``."""
    return {
        "title": title,
        "icon": icon,
        "link": reverse_lazy(f"admin:{changelist}_changelist"),
    }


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
                "title": _("Players and campaigns"),
                "separator": True,
                "collapsible": False,
                "items": [
                    _admin_nav(_("Users"), "manage_accounts", "auth_user"),
                    _admin_nav(_("Profiles"), "badge", "portal_profile"),
                    _admin_nav(_("Characters"), "person", "characters_character"),
                    _admin_nav(_("Campaigns"), "map", "campaigns_campaign"),
                    _admin_nav(_("Plots"), "history_edu", "plots_plot"),
                ],
            },
            {
                "title": _("Worlds and wiki"),
                "separator": True,
                "collapsible": False,
                "items": [
                    _admin_nav(_("Worlds"), "public", "worlds_world"),
                    _admin_nav(_("Wiki pages"), "article", "worlds_wikipage"),
                    _admin_nav(_("Languages"), "translate", "worlds_language"),
                ],
            },
            {
                "title": _("Rules"),
                "separator": True,
                "collapsible": True,
                "items": [
                    _admin_nav(_("Extensions"), "extension", "rules_extension"),
                    _admin_nav(_("Lineages"), "family_history", "rules_lineage"),
                    _admin_nav(
                        _("Character templates"), "assignment_ind", "rules_template"
                    ),
                    _admin_nav(_("Skills"), "psychology", "rules_skill"),
                    _admin_nav(_("Knowledge"), "school", "rules_knowledge"),
                    _admin_nav(_("Status effects"), "sick", "rules_statuseffect"),
                    _admin_nav(_("Foes"), "skull", "rules_foe"),
                ],
            },
            {
                "title": _("Armory and gear"),
                "separator": True,
                "collapsible": True,
                "items": [
                    _admin_nav(_("Items"), "inventory_2", "armory_item"),
                    _admin_nav(_("Weapons"), "swords", "armory_weapon"),
                    _admin_nav(
                        _("Weapon modifications"), "build", "armory_weaponmodification"
                    ),
                    _admin_nav(_("Riot gear"), "shield", "armory_riotgear"),
                    _admin_nav(
                        _("Body modifications"),
                        "precision_manufacturing",
                        "body_modifications_bodymodification",
                    ),
                    _admin_nav(_("Vehicles"), "directions_car", "vehicles_vehicle"),
                    _admin_nav(_("Recipes"), "science", "potions_recipe"),
                ],
            },
            {
                "title": _("Magic and powers"),
                "separator": True,
                "collapsible": True,
                "items": [
                    _admin_nav(_("Base spells"), "auto_fix_high", "magic_basespell"),
                    _admin_nav(
                        _("Spell templates"), "auto_awesome", "magic_spelltemplate"
                    ),
                    _admin_nav(_("Entities"), "account_balance", "pantheon_entity"),
                    _admin_nav(
                        _("Priest actions"), "self_improvement", "pantheon_priestaction"
                    ),
                    _admin_nav(_("Quirks"), "psychology_alt", "horror_quirk"),
                ],
            },
            {
                "title": _("Rulebook"),
                "separator": True,
                "collapsible": True,
                "items": [
                    _admin_nav(_("Books"), "library_books", "rulebook_book"),
                    _admin_nav(_("World books"), "auto_stories", "rulebook_worldbook"),
                ],
            },
            {
                "title": _("Virtual table"),
                "separator": True,
                "collapsible": True,
                "items": [
                    _admin_nav(_("Tables"), "table_restaurant", "table_table"),
                    _admin_nav(_("Table props"), "view_in_ar", "table_tableprop"),
                ],
            },
            {
                "title": _("Community and access"),
                "separator": True,
                "collapsible": True,
                "items": [
                    _admin_nav(_("Boards"), "forum", "forum_board"),
                    _admin_nav(_("Threads"), "chat", "forum_thread"),
                    _admin_nav(_("Groups"), "admin_panel_settings", "auth_group"),
                ],
            },
        ],
    },
}

# "Log in with PhaseSix" (Taflor SPEC §12.4): an OpenID Connect issuer for every brand. Users
# register their own public clients (apps.oidc); every client must use PKCE with S256.
# OIDC_RSA_PRIVATE_KEY holds the PEM signing key (literal "\n" allowed for one-line env files).
INSTALLED_APPS += ["apps.oidc", "oauth2_provider"]
OAUTH2_PROVIDER = {
    "OIDC_ENABLED": True,
    "OIDC_ISS_ENDPOINT": os.environ.get("OIDC_ISSUER", "https://phasesix.org"),
    "OIDC_RSA_PRIVATE_KEY": os.environ.get("OIDC_RSA_PRIVATE_KEY", "").replace(
        "\\n", "\n"
    ),
    "OIDC_SERVER_CLASS": "apps.oidc.server.PhaseSixServer",
    "OAUTH2_VALIDATOR_CLASS": "apps.oidc.validators.PhaseSixOAuth2Validator",
    "SCOPES_BACKEND_CLASS": "apps.oidc.scopes.PhaseSixScopes",
    "OIDC_RESPONSE_TYPES_SUPPORTED": ["code"],
    "OIDC_TOKEN_ENDPOINT_AUTH_METHODS_SUPPORTED": ["none"],
    "PKCE_REQUIRED": True,
    "COMPLIANT_BCP_RFC9700_PKCE_METHOD": True,
    "COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT": True,
    "COMPLIANT_BCP_RFC9700_PASSWORD_GRANT": True,
    "COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS": True,
    "COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT": True,
    "COMPLIANT_BCP_RFC9700_TOKEN_STORAGE": True,
    "REFRESH_TOKEN_REUSE_PROTECTION": True,
    "REQUEST_APPROVAL_PROMPT": "auto",
    # DOT's admins in unfold's look, see apps.oidc.admin.
    "APPLICATION_ADMIN_CLASS": "apps.oidc.admin.ApplicationAdmin",
    "ACCESS_TOKEN_ADMIN_CLASS": "apps.oidc.admin.AccessTokenAdmin",
    "GRANT_ADMIN_CLASS": "apps.oidc.admin.GrantAdmin",
    "ID_TOKEN_ADMIN_CLASS": "apps.oidc.admin.IDTokenAdmin",
    "REFRESH_TOKEN_ADMIN_CLASS": "apps.oidc.admin.RefreshTokenAdmin",
}
# W008 warns that DOT allows http redirect URIs. http has to stay allowed for loopback test
# instances (RFC 8252); apps.oidc.redirects refuses http on any other host, admin clients included.
SILENCED_SYSTEM_CHECKS = ["oauth2_provider.W008"]
