# Repository Guidelines

## Project Structure & Module Organization

PhaseSix is a Django 6 project. Project configuration lives in `phasesix/`.
Domain features are Django apps inside the `apps/` package, such as
`apps/characters/`, `apps/campaigns/`, `apps/worlds/`, `apps/plots/`, and
`apps/rules/`. Keep models, views, URLs, migrations, templates, and tests
inside the app that owns the behavior. Import them by their full dotted path
(`from apps.rules.models import Extension`); their Django app labels stay
unprefixed (`rules`, `characters`, ...), so model references, migration
dependencies, `apps.get_model()` calls, template names, `{% load %}` tags and
admin URL names are unaffected by the package nesting.

Shared templates live in `templates/`; app-specific templates belong under
`apps/<app>/templates/<app>/`. Source assets belong in each app's `static/`
directory; collected static files and uploads are stored in `static_files/` and
`media_files/`. German translations live in
`locale/de/LC_MESSAGES/`.

## Build, Test, and Development Commands

- `cp .env.example .env`: create local configuration. A local PostgreSQL server
  is required; set the `DATABASE_*` variables to it.
- `uv sync --dev`: install Python 3.14 dependencies and development tools.
- `uv run manage.py migrate`: apply database migrations.
- `uv run manage.py runserver`: start the local Django server.
- `uv run manage.py test --noinput [apps.<app> ...]`: run the tests (all, or
  the given labels) against the configured `DATABASE_*` PostgreSQL server.
  The project test runner (`phasesix/test_runner.py`) needs no further
  options:
  - Test databases are clones of a migrated template
    (`phasesix_test_template_<hash of the migration files>`), kept between
    runs. A new or changed migration builds a new template once (about a
    minute); otherwise no run migrates, with or without `--keepdb`. The
    template holds no rows from data migrations.
  - It runs 12 processes unless `--parallel` says otherwise, the slowest test
    classes first (`~/.cache/phasesix/test-durations.json`).
  - Only one test run at a time runs on the machine; others wait for it
    ("Waiting for ..."). Running suites side by side made each slower than
    running them one after the other.
  - While it runs, it holds the `performance` power profile (in
    `power-saver` the suite takes 3.5 times as long) and restores the previous
    profile afterwards; `PHASESIX_TEST_POWER_PROFILE=off` leaves it alone.
  Parallel agents or worktrees set their own `DATABASE_NAME` (e.g.
  `DATABASE_NAME=phasesix_<agent>`), so a worktree with other migrations does
  not re-clone another's databases. The full suite takes about a minute.
- `uv run manage.py makemigrations --check --dry-run`: verify model changes have
  matching migrations.
- `uv run ruff check --fix . && uv run ruff format .`: lint and format Python
  files. The configuration lives in `pyproject.toml`; migrations are excluded.
- `uv run ty check`: type check. Advisory only; it reports many false positives
  on Django model attributes.
- `uv run pre-commit run --all-files`: run every commit hook (ruff,
  django-upgrade, shellcheck, YAML and whitespace checks).

## Coding Style & Naming Conventions

Use four spaces for Python and Ruff's (Black-compatible) formatting. Use two spaces in
Django templates, matching the `djLint` configuration in `pyproject.toml`.
Follow Django conventions: `snake_case` for functions and fields, `PascalCase`
for classes, and descriptive URL names. Avoid coupling unrelated apps.

For UI work, prefer existing Bootstrap classes over custom CSS. Build modals
and sidebars through the `modals_sidebars` app. Put JavaScript in app static
files rather than templates, and favor `data-*` driven behavior.

## Atmospheric UI Style

Public-facing world, rules, and material pages use a dark-fantasy atmospheric
style. The same visual language also applies to character sheets, campaigns,
profiles, the rulebook downloads, the index page, fragments, modal content, and
sidebars. Reuse the shared components instead of creating unrelated Bootstrap
card or navigation variants.

- Use the `catalog-card` classes from
  `apps/characters/static/theme/_catalog_cards.scss` for reusable content cards such
  as weapons, armor, spells, and character templates. Cards should have a
  framed visual header, an overlaid type and title, a readable body, and a
  compact metadata band.
- Use app-specific variants only when their content needs distinct behavior:
  `item-card` styles live in `_armory.scss`, `foe-card` styles in `_rules.scss`,
  and wiki article indexes in `_worlds.scss`.
- Use `atmospheric-navigation` on list-group navigation containers and
  `atmospheric-tabs` on tab or pill navigation. Modal and offcanvas shells are
  styled through `atmospheric-modal`. Preserve Bootstrap's `active`,
  `data-bs-toggle`, collapse, modal, sidebar, and HTMX/data-driven behavior.
- Apply atmospheric navigation styling consistently to `_navigation.html`
  fragments and navigation rendered inside modals. Keep the main site
  navigation comparatively restrained: do not add decorative `::before` or
  `::after` ornaments to its items.
- Prefer model artwork for visual headers. When no image exists, show a
  meaningful bundled Game Icon inside a `*-sigil` fallback instead of a generic
  placeholder image.
- Use Bootstrap theme variables so the style works for Tirakan and other
  worlds. Decorative borders, glows, sigils, active navigation, and metadata
  accents use `--bs-primary` and `--bs-primary-rgb`. Backgrounds and text use
  variables such as `--bs-tertiary-bg`, `--bs-body-bg`, and
  `--bs-secondary-color`; shadows and overlays use `--bs-black-rgb` and
  `--bs-white-rgb`.
- Reserve semantic colors for their meaning: use danger for destructive or
  harmful states, warning for cautions or magical/special states, success for
  positive states, and other Bootstrap semantic colors where appropriate. Do
  not use danger as the default decorative accent or hard-code a world-specific
  palette.
- Keep descriptions readable below imagery; do not place substantial text or
  interactive controls over images. Maintain responsive one-column behavior on
  small screens.
- Use bundled Font Awesome 5 names (`fas`, `far`) and verify new Game Icon
  classes exist locally. Preserve accessible labels and mark decorative icons
  with `aria-hidden="true"` where appropriate.
- Font Awesome loads as a webfont (`vendor/fontawesome/css/all.min.css`), not
  its SVG/JS build: an icon stays the `<i class="fas fa-…">` in the template.
  Style icons with `i` or `.fas`/`.far` selectors (no `svg` or
  `.svg-inline--fa`), and swap an icon in JavaScript by changing its classes.
  A rule on `i` reaches Font Awesome and Game Icons alike. The webfont gives
  icons no accessible name: mark a decorative icon `aria-hidden="true"`, give
  an icon that carries meaning `role="img"` and an `aria-label` (next to its
  `title` tooltip), and put the name of an icon-only button on the button.
- No warning icons (`exclamation-triangle`, `exclamation-circle` and the like)
  for ordinary information or soft limits, such as a cost over a budget, a
  missing value or a hint; the user finds them alarming and asked to avoid
  them. Say it in quiet text, a caption or a muted colour instead (the content
  notes and the spell modification modal do). Keep such an icon, if at all,
  for real dangers such as a destructive action that cannot be undone.
- Put shared SCSS partials under `apps/characters/static/theme/` and import them from
  `generic.scss`. Do not add template-local `<style>` blocks.

### Brand Themes

The default PhaseSix brand is served when no world matches the request domain.
`apps/worlds/middleware.py` selects configured world brands, including Tirakan,
Nexus and Sternlos, from their database-backed domain names. Shared atmospheric
components must work for all four brands, while each theme entrypoint may add
restrained brand-specific overrides.

- Treat `apps/characters/static/theme/phasesix.scss`,
  `apps/characters/static/theme/nexus.scss`,
  `apps/characters/static/theme/tirakan.scss`, and
  `apps/characters/static/theme/sternlos.scss` (palettes in
  `_palette_<brand>.scss`) as the source of truth for each brand's Bootstrap
  palette and brand-specific presentation. Use Bootstrap CSS
  variables in shared partials so changing a theme palette updates all
  atmospheric elements.
- Keep PhaseSix clean, polished, and system-neutral. It is the common toolkit
  for every RPG setting, using clear blue accents, cool navy-gray surfaces,
  ordinary sans-serif typography, softer corners, and subtle layered panels.
  Avoid setting-specific fantasy or science-fiction decoration.
- Keep Nexus futuristic and alien. Use its Oxanium headings, cyan/teal base,
  purple accents, sharp geometry, and atmospheric glow to distinguish it from
  the neutral PhaseSix toolkit.
- Keep Tirakan warm but subdued: use a near-black neutral background,
  charcoal foreground panels, muted ember-gold primary accents, and restrained
  secondary colors. Avoid saturated orange embers and broadly brown-tinted
  panels.
- Make Sternlos its own world, the advert city of 2070, but keep it calm:
  a dusty magenta as primary and a muted teal as its partner neon, neon-tube
  titles (Tilt Neon) with only a faint glow, slanted condensed upper-case
  headings (Barlow Condensed italic), a "five empty stars, 0,0" rating chip on
  every page header, teal HUD corner brackets on cards and tiles, no
  scanlines (they showed through inputs and text), and the world image with still rain streaks behind the
  start page. The user found the brighter version sensory overloading: no
  striped caution bands, no glowing buttons, cards or tabs, thin lines as
  separators. Nothing moves or flickers: the user found an animated rain
  annoying and slow. Its table chrome lives in its table skin,
  `apps/table_phasesix/plugins/skin-phasesix/sternlos.css`. It is dark only, like every brand.
- A new brand also needs: its choice in `World.SCSS_FILE_CHOICES`, its heading
  font in `base.html`, a table skin in the host plugin
  `apps/table_phasesix/plugins/skin-phasesix/` (`skins.json`, `<brand>.css`
  scoped to `.table-root[data-skin="skin-phasesix--<brand>"]`, its fonts, the
  labels) plus `apps/table_phasesix/brand.py`'s `TABLE_BRANDS` (the table, its
  preview and the sandbox take their skin from it), `OG_STYLES`
  (`apps/portal/wrapup/og_image.py`) and `EMAIL_THEMES` (`apps/portal/email.py`,
  keyed by the world's extension identifier). The character sheet PDF's look
  comes from the rulebook's sheet build (`WorldBook.character_sheet_pdf_*`);
  nothing reads `World.pdf_background`. The start page passes the world's
  picture as `--brand-backdrop` (`portal/index/_brand_backdrop.html`, only for
  the Sternlos theme there, so other brands make no thumbnail) behind its
  welcome strip and hero.
- Put Tirakan-only presentation overrides in
  `apps/characters/static/theme/_tirakan_brand.scss`. Do not hard-code Tirakan
  colors into shared component partials.
- Tirakan ornaments should be slim, lightly curved linework derived from the
  primary color. Keep them subtle and sparse; avoid thick corner blocks,
  oversized glyphs, or playful flourishes that compete with content.
- Tirakan offcanvas sidebars must prioritize readability over translucency.
  Use a mostly opaque `--bs-body-bg-rgb` surface, a small amount of restrained
  primary tint, and a light backdrop blur. Keep this treatment Tirakan-only
  unless the other brand explicitly needs it.
- Each theme entrypoint contains a `Theme build marker` comment. For every SCSS
  change, including imported partials, update that comment in
  `phasesix.scss`, `nexus.scss`, `tirakan.scss`, and `sternlos.scss`. This
  changes their source timestamps/content so `collectstatic` recompiles every
  theme instead of serving stale generated CSS.

After UI style changes, compile all four active themes:

- `uv run python -c "import sass; sass.compile(filename='apps/characters/static/theme/tirakan.scss', include_paths=['apps/characters/static/theme'])"`
- `uv run python -c "import sass; sass.compile(filename='apps/characters/static/theme/phasesix.scss', include_paths=['apps/characters/static/theme'])"`
- `uv run python -c "import sass; sass.compile(filename='apps/characters/static/theme/nexus.scss', include_paths=['apps/characters/static/theme'])"`
- `uv run python -c "import sass; sass.compile(filename='apps/characters/static/theme/sternlos.scss', include_paths=['apps/characters/static/theme'])"`

## Background Tasks (Celery)

Work that is slow, scheduled or may fail and retry runs as a Celery task, not in the request
(`phasesix/celery.py`, settings `CELERY_*` in `phasesix/settings.py`).

- Put tasks in `apps/<app>/tasks.py` as `@shared_task` functions; `autodiscover_tasks()` finds
  them. Keep them thin: call a model method, service function or management command that is
  also usable and testable without Celery.
- Enqueue after the transaction commits, so the worker sees the data:
  `transaction.on_commit(lambda: my_task.delay(obj.pk))`.
- Pass ids and plain JSON values, never model instances (the serializer is JSON), and load
  the object in the task; it may be gone by then.
- Make tasks idempotent: with `acks_late` a task whose worker died runs again. Results are
  ignored by default; set `ignore_result=False` only on a task whose result is read.
- Long jobs stay below the time limits (soft 10, hard 15 minutes) or set their own.
- Scheduled jobs are entries in `CELERY_BEAT_SCHEDULE` (Berlin time) pointing to a task.
- Tests need no broker: the test runner runs tasks eagerly, so `my_task.delay(...)` runs
  inline. Test the task's command or function directly, and that the schedule names the task.
  With `DEBUG=True` the dev server runs tasks inline too; see the README for a real worker.

## Testing Guidelines

Tests use Django's test runner. An app with one test module keeps it in
`apps/<app>/tests.py`. Once an app needs more, they go into an
`apps/<app>/tests/` package (`__init__.py`, `test_<topic>.py` modules, shared
helpers in `tests/utils.py`, as in `apps/table/tests/`) instead of `test_*.py`
files next to the app code.
Name test methods `test_<expected_behavior>` and use Django `TestCase` or the
closest existing local pattern.

Keep the suite small. Every task touches tests, so it grows with each feature
unless tests are extended and removed as often as they are added:

- Before writing a test, find the closest existing one. Extend it, or add the
  new variant to it with `subTest`, instead of adding a test per variant.
- Add a new test only for behaviour no existing test covers: a permission, a
  campaign/world scoping rule, model or queryset logic, a consumer message, or
  the bug a fix addresses. Test permissions and scoping where they are
  implemented (querysets, `may_edit`, model methods), not again through every
  view that uses them.
- Do not write tests that render a view and only check that a word or a markup
  snippet appears in the response. One render test per page is enough (one per
  brand where the page differs); assert on `response.context`, the database or
  the JSON payload instead of HTML fragments.
- Delete or rewrite the tests your change makes obsolete in the same change.
- Do not write tests for migrations: no `MigrationExecutor`, no importing
  migration modules, no schema round trips. Validate a new or changed
  migration on the local development database instead: run
  `uv run manage.py migrate`, check the data it changed (`uv run manage.py
  shell` or the running app), and for a reversible data migration migrate back
  to the previous migration and forward again. An agent with its own
  `DATABASE_NAME` works on a copy of the development database
  (`createdb -T phasesix phasesix_<agent>`, which needs no open connections
  to `phasesix`) instead of migrating the shared one.

During a task, run the tests of the apps you touched. Workers and reviewers do
not run the full suite; it runs once per session, at the end (by the
orchestrator, or by you before committing when working alone).

Tests run only against PostgreSQL (the configured `DATABASE_*`), with all
migrations applied, and the test runner swaps in the MD5 password hasher.
The test databases hold no rows from data migrations (only content types and
permissions): create what a test needs in `setUpTestData`.

Prefer `TestCase` over `TransactionTestCase`: a `TransactionTestCase` empties
every table after each test and cannot share `setUpTestData`. Table socket
tests use the synchronous harness in `apps/table/tests/sockets.py`
(`TableSocketTestMixin` on a `TestCase`), which runs `TableConsumer` in the
test's thread and transaction. Only tests that need real concurrency (row or
advisory locks between connections, threads), the websocket routing and origin
check, or real commits use `TransactionTestCase` with Channels'
`WebsocketCommunicator`.

CI does not run tests, ruff or the migration check: run the full suite,
`ruff check`/`ruff format` and `makemigrations --check --dry-run` locally
before committing.

## Commit & Pull Request Guidelines

Recent commits use short, imperative summaries such as `Added all npc sidebar
to campaign page`. Keep each commit focused and explain the user-visible intent.

Pull requests should include a concise description, testing performed, linked
issues when applicable, and screenshots for template or UI changes. Include
generated migrations with model changes. Never commit secrets from `.env`,
local uploads in `media_files/`, caches, or database dumps.

## Agent-Specific Instructions

Automation agents may edit and test the working tree, but must not create
commits or pull requests unless explicitly requested.

### Translations: once per session, not per task

When several agents work in parallel (orchestrator + workers), translations are
done once at the end of a session, not in every task:

- Workers write user-facing strings in English and mark them for translation
  (`gettext`/`pgettext`, `{% translate %}`), and keep `apps/table/labels.py`
  and the `ENGLISH` object in `apps/table/static/table/js/i18n.js` in sync.
  They do **not** edit `locale/de/LC_MESSAGES/django.po` or rebuild the `.mo`.
- Until that pass, German-coverage checks such as
  `apps.table.tests.test_labels.TableLabelsTest.test_every_label_has_a_german_translation`
  may fail. That is expected and does not block a review.
- At the end of the session (the stack is restarted anyway), the orchestrator,
  or an agent it asks, runs `uv run manage.py makemessages -l de`, translates
  the new and fuzzy entries, runs `uv run manage.py compilemessages`, updates
  the "same in German" sets in the label tests, and runs the full test suite.
