# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

The file imported above (`AGENTS.md`) contains the project's commands, coding style, atmospheric UI and brand theme
rules, testing and commit guidelines. Follow it. The notes below add architecture context that `AGENTS.md` does not
cover.

## Repository layout

The git root is the parent directory (`../`). It holds `Dockerfile`, `docker-compose.yml`, `.pre-commit-config.yaml`
(ruff, django-upgrade, shellcheck), `guidelines.md` (general Django conventions) and the Forgejo CI
(`.forgejo/workflows/`). The only workflow is `publish-image.yml`, which builds and pushes the container image on
`main`; tests, ruff and the migration check are run locally before committing. The test runner
(`phasesix/test_runner.py`) sends uploads to a temporary `MEDIA_ROOT`, uses an in-memory cache and the MD5 password hasher and disables
cachalot, so tests never touch the developer's Redis; `override_settings(CACHALOT_ENABLED=...)` has no effect. It also clones
the test databases from a migrated template (`phasesix/test_databases.py`), flushes `TransactionTestCase` databases without
re-running `post_migrate`, and runs one test run at a time in the `performance` power profile (`phasesix/test_host.py`).
The Django project (`manage.py`, `pyproject.toml`, the `phasesix/` settings package and the `apps/` package holding
every domain app) lives in this `phasesix/` subdirectory, so run all `uv run manage.py ...` commands from here.

Domain apps live under `apps/` and are imported as `apps.<app>` (`INSTALLED_APPS` lists `"apps.characters"`, ...).
Django still derives the app *label* from the last path component, so labels stay `characters`, `rules`, ... Keep using
the bare label in model string references (`"characters.Character"`), migration dependencies, `apps.get_model()`,
`{% load %}` tags, template names and `admin:<label>_<model>_changelist` URL names; use the `apps.`-prefixed dotted path
only for Python imports and settings entries.

Run a single test with the standard Django label syntax, for example
`uv run manage.py test apps.campaigns.tests.SomeTestCase.test_something`.

Settings read required environment variables from `.env` (`BASE_URL`, `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`,
`REDIS_*`, `EMAIL_*`, ...) and raise `KeyError` if one is missing. The cache (`django-cachalot` ORM caching included) and
the Channels layer both use Redis, so a local Redis server is expected.

## Cross-cutting architecture

- **Worlds and brands:** `apps.worlds.middleware.WorldFromDomainNameMiddleware` sets `request.world` from the
  `X-Forwarded-Host`/`Host` header. It is `None` for the default PhaseSix brand. `apps.worlds.context_processors.brand_information`
  exposes brand name and logo to templates. Views and querysets often branch on `request.world`.
- **Extensions:** `apps.rules.Extension` (types: extension, epoch, world) is the unit of game content. Most game-content models
  (lineages, templates, foes, weapons, armor, spells, ...) have an `extensions` M2M and a queryset with
  `for_extensions(...)` and `for_world(world)`. Mandatory (`is_mandatory`) core extensions are always included. A world's
  content is its extension, its `fixed_epoch`, its `fixed_extensions` and the core. Use these queryset methods for
  content scoping instead of filtering by hand.
- **Homebrew:** `apps.homebrew.models.HomebrewModel`/`HomebrewQuerySet` add `is_homebrew` plus an owning campaign or character.
  Content querysets combine this with the extension querysets (`.without_homebrew()`, `.homebrew(character=..., campaign=...)`).
- **Model translations:** Content models use `django-transmeta` (a fork from GitHub, see `[tool.uv.sources]`) via
  `metaclass=TransMeta` and `Meta.translate = (...)`. This creates per-language columns (`name_de`, `name_en`, ...), so
  adding a translated field produces a column for each language in migrations. UI strings use gettext, with German as the
  default `LANGUAGE_CODE` and `.po` files in `locale/de/`. `apps/characters/openai.py` handles OpenAI-backed translation and
  image generation.
- **Base models:** `phasesix/models.py` provides the shared abstract bases `PhaseSixModel` (timestamps) and
  `ModelWithImage`/`ImageFocalPointMixin`. Subclasses must set `image_upload_to`.
- **Frontend interaction:** Server-rendered Django + Bootstrap 5 + HTMX (`django-htmx`). Modals, sidebars (offcanvas) and
  `fetch()`-submitted forms are driven by `data-*` attributes documented in `apps/modals_sidebars/modals_sidebars.md`. Read it
  before adding any modal, sidebar or inline form.
- **Package layout:** `apps/characters/models/` and `apps/characters/views/` are packages split by topic (`character`, `traits`,
  `gear`, ... / `sheet`, `counters`, `creation`, `gear`, `magic`); their `__init__` re-exports every name, so keep
  importing from `apps.characters.models`/`apps.characters.views`, but patch names in tests at the submodule that uses them.
  Helpers shared across apps live in `phasesix/utils.py` and `phasesix/admin_filters.py`, not in an app.
- **Character sheet endpoints:** POST views that change a character subclass `CharacterEditView` in
  `apps/characters/views.py`, which loads the character, checks `may_edit` and implements `edit()`. Counter logic
  (health, arcana, dice, stress, ...) lives on the model (`Character.modify_*`). Look up child objects through the
  character (`character.characteritem_set`), never by bare id.
- **OpenAI:** `phasesix/ai.py` holds the client and response parsing; prompts stay in each app's `openai.py`/`ai.py`.
- **Realtime:** The app runs under ASGI/daphne (`phasesix/asgi.py`). Campaign WebSockets are in `apps/campaigns/consumers.py`
  and `apps/campaigns/routing.py`. Campaign and character room names carry an HMAC token (`apps/campaigns/ws_rooms.py`) so
  rooms stay anonymous but unguessable.
- **Background tasks:** Celery (`phasesix/celery.py`, `CELERY_*` settings) with a Redis broker on database 1, apart
  from the cache and the Channels layer (0). Production runs a `celery_worker` service (scalable) and exactly one
  `celery_beat` for `CELERY_BEAT_SCHEDULE` (nightly `delete_anonymous_characters` and `rebuild_search_index`). Tasks
  live in `apps/<app>/tasks.py` and run eagerly in tests and, with `DEBUG=True`, in the dev server. Conventions:
  AGENTS.md, "Background Tasks".
- **Styles:** SCSS is compiled by `django-compressor` + `django-libsass`. Compression is enabled only when
  `DEBUG=False`. The theme entrypoints and partials are in `apps/characters/static/theme/`.
- **Retired app:** `apps.essential_characters` stays in `INSTALLED_APPS` only so its migrations keep working. Do not add
  features to it.

## Releases

Decided by Sven on 2026-12-29: phasesix-orchestrator may tag, push and deploy a release of PhaseSix without asking Sven
again in its own session, once all three of these are true:

- every change in the release has passed its review,
- all tests pass on the state that gets released,
- phasesix-coordinator has reported Sven's OK for this release, with its version number.

The steps are in `../RELEASING.md`. An OK holds only for the version it names. Everything else that needs Sven's word
still does, such as changing live data or uploading rulebooks.
