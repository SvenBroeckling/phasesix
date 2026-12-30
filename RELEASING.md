# Releasing PhaseSix

PhaseSix uses [Semantic Versioning](https://semver.org/) `MAJOR.MINOR.PATCH`. Git tags carry the
bare number, without a `v` (`0.5.0`), as annotated tags.

The only place the version is written is `version` in `phasesix/pyproject.toml`.
`phasesix/phasesix/version.py` reads it at runtime. The site footer shows it, and the
container-internal `/healthz` shows it with the commit (`version: 0.5.0 (1a2b3c4d)`).

## Choosing the number

PhaseSix is a website, not a library, so the numbers describe what changes for users and data:

- **patch** (`0.5.1`): fixes only; no new features, no schema migrations.
- **minor** (`0.6.0`): new features, or migrations that keep existing data and links working.
  The switch of the virtual table to Taflor was 0.6.0: tables, tokens and links came over, and
  only the sandbox table went.
- **major** (`1.0.0`): breaking changes for users or data, such as removing a feature people rely
  on, or converting data with downtime that a rollback can't undo.

## Steps

1. Pick the number as described above.
2. Set `version` in `phasesix/pyproject.toml` and run `uv lock` in `phasesix/`. It updates the
   project's own entry in `uv.lock`, and a test checks that the two match.
3. In `CHANGELOG.md`, move the `Unreleased` items under a new `## [X.Y.Z] - YYYY-MM-DD` heading:
   short, user-facing, grouped. Update the compare links at the bottom.
4. Commit both: `git commit -m "Release X.Y.Z"`.
5. Tag the commit: `git tag -a X.Y.Z -m "PhaseSix X.Y.Z"`.
6. Push the branch and the tag: `git push origin main X.Y.Z`.
7. Wait for the images. The push to `main` builds `:latest` and `:<full sha>`, and the tag builds
   `:X.Y.Z` (`.forgejo/workflows/publish-image.yml`). The tag job fails if the tag isn't `X.Y.Z` or
   differs from the version in `pyproject.toml`. In that case, delete the tag, fix the cause and
   tag again. Check on the server that the image is there:
   `docker manifest inspect lorebase.eu/sven/phasesix:X.Y.Z`.
8. Deploy on the production host with `deploy.sh` and check the footer or `/healthz` for the new
   version.
9. Report the release (number, date and 2-3 lines) to the coordinator.

## Across the release with the rulebook sections

The release that brings the migration `rulebook.0028_world_book_sections` (the first one after
0.29.1) changes what the search index holds for the rulebooks: each hit belongs to the book of a
world instead of a chapter, and its address is completed only when it is shown. The code before and
after cannot use each other's entries. Run this in the web container right after the deploy, and
right after a rollback to 0.29.1 or older:

```sh
/app/.venv/bin/python manage.py rebuild_search_index --kind rulebook
```

It takes a few seconds. Without it rules are missing from the search or open the PDF at the start,
and after a rollback their links lead nowhere until the nightly rebuild.

An upload through the older code replaces a rulebook PDF but not its sections. If somebody uploads
rulebooks after a rollback, upload them again with their sections once the newer code is back.

## Rolling back across the release without the rule chapters

The migration `rulebook.0029_remove_chapters` drops the old rule chapters and the chapters each book
disabled. 0.30.0 and older need these tables, for the search and the admin. Before you deploy such a
version, undo the migration in the web container that still runs the newer code:

```sh
/app/.venv/bin/python manage.py migrate rulebook 0028
```

The books keep their sections, so the search still finds the rules. The tables are empty then. Load the
rows of the chapters from the backup made before the release
(`backup-rule-chapters-20261229/chapters.sql`) right after the migration, and in any case before 4:30.
At that time the older code deletes the files in `rulebook/` and `chapter_images/` that no row names.
Use `psql`, without the `CREATE TABLE` statements of the backup:

```sh
grep -E '^(INSERT INTO|SELECT pg_catalog.setval)' chapters.sql | psql -1 -v ON_ERROR_STOP=1 <database>
```

If a user who created a chapter no longer exists, `psql` stops and changes nothing. Then set
`created_by_id` of that chapter to `NULL` in the file.

The release itself leaves the texts and images in the media folder. If some are missing, unpack
`files.tar` of the backup there.

## Removing the old game values of wiki pages (two releases)

The old game values of wiki pages (`worlds_wikipagegamevalues`, its two link tables, the foe types and
the resistances or weaknesses) and `worlds_wikipageembedding.character_id` go in two releases, because
`deploy.sh` doesn't wait until the old containers are gone:

1. The release with the migration `worlds.0055_retire_wiki_page_game_values`: the code no longer uses
   them, tables and rows stay. If a wiki page or a character is deleted, the database clears their old
   rows, no longer Django. The older code works with that as well. So run this migration from the new image
   before `deploy.sh`. Between a new container and the migration, a wiki page with old values can't be
   deleted (an error, nothing is lost).

   The migration locks `worlds_wikipage` and `characters_character` for a moment. Behind a long transaction
   such as a running `pg_dump` it would wait, and every page that reads these tables would wait behind it. So
   run it after the backup and with a lock limit: `-e PGOPTIONS="-c lock_timeout=2s" -e DATABASE_HOST=db` in
   the one-off service. pgbouncer refuses the option, that's why it connects to the database directly. If the
   limit is reached, nothing has changed, and the migration can simply be run again.
2. A later release drops the tables and the column. Before you deploy it, check that no container older
   than the first release is running, web and Celery. Code from before the first release fails without the
   tables, for example on every wiki page. Save the tables and the column with `pg_dump` first.

The way back:

- From the first release to an older one: deploy the older version, the migration can stay.
- From the second release to the first: deploy the first, it works without the tables.
- From the second release to one before the first: undo the migration of the second release in a container
  that runs its code (`manage.py migrate worlds 0055`), load the rows from the dump, then deploy the
  older version.

## The table plugin bundle

The code plugins for the table (`phasesix` and `dystopia-pack` in `apps/table_phasesix/plugins/`)
run from their `_bundle/` in production. When a plugin's sources change, its bundle is stale, the
table loads the source modules (slower) and `test_the_code_plugins_run_their_bundles` fails.
Rebuild the bundles with the bundler of the Taflor version in `uv.lock`, from a Taflor checkout at
that tag, and commit `_bundle/` with the change:

```sh
cd <taflor checkout at the pinned tag>
npm ci --ignore-scripts --prefix scripts/bundle
node scripts/bundle/bundle-plugins.mjs --plugins <phasesix>/phasesix/apps/table_phasesix/plugins
node scripts/bundle/bundle-plugins.mjs --plugins <phasesix>/phasesix/apps/table_phasesix/plugins --check
```

Skins (`skin-phasesix`) have no code and need no bundle. Rebuild the bundles as well when the
Taflor pin changes, because the bundler belongs to the Taflor version.

## Updating dystopia-pack

`apps/table_phasesix/plugins/dystopia-pack/` is an unchanged copy of the pack's release plus the
`_bundle/` built here. The server installs nothing from Taflor's plugin registry, so a new version
of the pack reaches the tables with a PhaseSix release:

1. Download the zip of the new version into an empty folder outside the repository and compare its
   sha256 with the one the registry names. List its contents before you unpack it.
2. Read what changed in its JavaScript, since it runs on PhaseSix's own origin. Check that its
   `table-plugin.json` fits the Taflor version in `uv.lock` (`api`).
3. Replace the whole folder with the content of the zip's top folder. The folder keeps the name
   `dystopia-pack`, because it has to match the plugin's id. Don't edit the files. pre-commit
   leaves them alone.
4. Build the bundles as described above.
5. Run `manage.py test apps.table_phasesix` and commit the folder with an entry in
   `CHANGELOG.md`. Name the version and the sha256 in the commit message.

Tables store the ids of the looks they use (a frame or a paper, for example). Check the new version
for removed ones before you update.

## Pinning a release on the server

`deploy.sh` currently pulls and deploys `lorebase.eu/sven/phasesix:latest`, which is the newest
build of `main`, not necessarily a release. To run a specific release, set the image of the stack's
services in the deployment file to `lorebase.eu/sven/phasesix:X.Y.Z` (or make the tag a variable
that `deploy.sh` reads, e.g. `PHASESIX_IMAGE_TAG`, defaulting to `latest`). Rolling back then means
deploying the previous `X.Y.Z`. That only works when no migration since that release has to be
undone.
