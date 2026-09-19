# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

The file imported above (`AGENTS.md`) contains the project's commands, coding style, atmospheric UI and brand theme
rules, testing and commit guidelines. Follow it. The notes below add architecture context that `AGENTS.md` does not
cover.

## Repository layout

The git root is the parent directory (`../`). It holds `Dockerfile`, `docker-compose.yml`, `.pre-commit-config.yaml`
(ruff, django-upgrade, shellcheck), `guidelines.md` (general Django conventions) and the Forgejo CI
(`.forgejo/workflows/`). `tests.yml` runs ruff, an advisory ty check, the migration check and the test suite on pull
requests and `main`; `publish-image.yml` builds and pushes the container image on `main`. The test runner
(`phasesix/test_runner.py`) sends uploads to a temporary `MEDIA_ROOT`, uses an in-memory cache and disables
cachalot, so tests never touch the developer's Redis; `override_settings(CACHALOT_ENABLED=...)` has no effect.
The Django project (`manage.py`, `pyproject.toml`, every app) lives in this `phasesix/` subdirectory, so run all
`uv run manage.py ...` commands from here.

Run a single test with the standard Django label syntax, for example
`uv run manage.py test campaigns.tests.SomeTestCase.test_something`.

Settings read required environment variables from `.env` (`BASE_URL`, `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`,
`REDIS_*`, `EMAIL_*`, ...) and raise `KeyError` if one is missing. The cache (`django-cachalot` ORM caching included) and
the Channels layer both use Redis, so a local Redis server is expected.

## Cross-cutting architecture

- **Worlds and brands:** `worlds.middleware.WorldFromDomainNameMiddleware` sets `request.world` from the
  `X-Forwarded-Host`/`Host` header. It is `None` for the default PhaseSix brand. `worlds.context_processors.brand_information`
  exposes brand name and logo to templates. Views and querysets often branch on `request.world`.
- **Extensions:** `rules.Extension` (types: extension, epoch, world) is the unit of game content. Most game-content models
  (lineages, templates, foes, weapons, armor, spells, ...) have an `extensions` M2M and a queryset with
  `for_extensions(...)` and `for_world(world)`. Mandatory (`is_mandatory`) core extensions are always included. A world's
  content is its extension, its `fixed_epoch`, its `fixed_extensions` and the core. Use these queryset methods for
  content scoping instead of filtering by hand.
- **Homebrew:** `homebrew.models.HomebrewModel`/`HomebrewQuerySet` add `is_homebrew` plus an owning campaign or character.
  Content querysets combine this with the extension querysets (`.without_homebrew()`, `.homebrew(character=..., campaign=...)`).
- **Model translations:** Content models use `django-transmeta` (a fork from GitHub, see `[tool.uv.sources]`) via
  `metaclass=TransMeta` and `Meta.translate = (...)`. This creates per-language columns (`name_de`, `name_en`, ...), so
  adding a translated field produces a column for each language in migrations. UI strings use gettext, with German as the
  default `LANGUAGE_CODE` and `.po` files in `locale/de/`. `characters/openai.py` handles OpenAI-backed translation and
  image generation.
- **Base models:** `phasesix/models.py` provides the shared abstract bases `PhaseSixModel` (timestamps) and
  `ModelWithImage`/`ImageFocalPointMixin`. Subclasses must set `image_upload_to`.
- **Frontend interaction:** Server-rendered Django + Bootstrap 5 + HTMX (`django-htmx`). Modals, sidebars (offcanvas) and
  `fetch()`-submitted forms are driven by `data-*` attributes documented in `modals_sidebars/modals_sidebars.md`. Read it
  before adding any modal, sidebar or inline form.
- **Package layout:** `characters/models/` and `characters/views/` are packages split by topic (`character`, `traits`,
  `gear`, ... / `sheet`, `counters`, `creation`, `gear`, `magic`); their `__init__` re-exports every name, so keep
  importing from `characters.models`/`characters.views`, but patch names in tests at the submodule that uses them.
  Helpers shared across apps live in `phasesix/utils.py` and `phasesix/admin_filters.py`, not in an app.
- **Character sheet endpoints:** POST views that change a character subclass `CharacterEditView` in
  `characters/views.py`, which loads the character, checks `may_edit` and implements `edit()`. Counter logic
  (health, arcana, dice, stress, ...) lives on the model (`Character.modify_*`). Look up child objects through the
  character (`character.characteritem_set`), never by bare id.
- **OpenAI:** `phasesix/ai.py` holds the client and response parsing; prompts stay in each app's `openai.py`/`ai.py`.
- **Realtime:** The app runs under ASGI/daphne (`phasesix/asgi.py`). Campaign WebSockets are in `campaigns/consumers.py`
  and `campaigns/routing.py`. Campaign and character room names carry an HMAC token (`campaigns/ws_rooms.py`) so
  rooms stay anonymous but unguessable; party pad rooms use the pad UUID.
- **Styles:** SCSS is compiled by `django-compressor` + `django-libsass`. Compression is enabled only when
  `DEBUG=False`. The theme entrypoints and partials are in `characters/static/theme/`.
- **Retired app:** `essential_characters` stays in `INSTALLED_APPS` only so its migrations keep working. Do not add
  features to it.
