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
9. If the release changes the table (a new Taflor version, or JavaScript in `apps/table_phasesix`), let
   the open tables reload, see [Reloading open tables](#reloading-open-tables).
10. Report the release (number, date and 2-3 lines) to the coordinator.

## Reloading open tables

A table that was open during the deploy keeps its old JavaScript, because Taflor reloads open pages only
when its protocol version changes. `reload_open_tables` makes them all reload once. Run it in a web
container as soon as all web and websocket containers run the new version and the old ones are gone. Wait
half a minute after that, because an open page can take up to 20 seconds to connect again:

```sh
web=$(docker ps -q -f name=phasesix_web | head -1)
docker exec "$web" /app/.venv/bin/python manage.py reload_open_tables
```

It prints the number of all tables, whether somebody has them open or not. With `--dry-run` it only
counts them. A page waits up to five seconds if somebody is typing or dragging, and then reloads. Text
that isn't saved by then is lost.

A browser without a connection at that moment, such as a laptop that is asleep, doesn't get the message
and keeps the old JavaScript until somebody reloads the page. Running the command again reaches it once it
is connected, but all other open tables reload again too.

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
2. The release with the migration `worlds.0056_drop_wiki_page_game_values` drops the tables and the column.

Code from before the first release (0.34.0) fails without the tables, for example on every wiki page. The
first release works with and without them, so the migration of the second may run before or after
`deploy.sh`. Run it before, from the new image: then you see at once if it stops. `migrate.sh` goes on after
a failed migration.

1. Check on the server that no container older than 0.34.0 is running. Every line of the web and Celery
   containers has to show 0.34.0 or newer, the others show an error:

   ```sh
   for c in $(docker ps --filter name=phasesix --format '{{.Names}}'); do
     echo "$c: $(docker exec "$c" grep -m1 '^version' /app/pyproject.toml 2>&1)"
   done
   ```

2. Save the rows:

   ```sh
   db=$(docker ps -q -f name=phasesix_db | head -1)
   docker exec "$db" sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --data-only --no-owner \
     -t worlds_wikipagefoetype -t worlds_wikipagefoeresistanceorweakness -t worlds_wikipagegamevalues \
     -t worlds_wikipagegamevalues_resistances -t worlds_wikipagegamevalues_weaknesses' \
     > wiki-game-values.sql
   ```

   The column `character_id` needs no dump: the migration stops if a row still has a value there.
3. When the dump is done, run the migration in a one-off service, in the folder with `deploy.sh` and `.env`:

   ```sh
   docker service create --detach=true --name phasesix_premigrate --restart-condition none \
     --with-registry-auth --network phasesix_private_network --env-file .env \
     -e DATABASE_HOST=db -e DATABASE_PORT=5432 lorebase.eu/sven/phasesix:X.Y.Z \
     sh -c '/app/.venv/bin/python manage.py migrate worlds 0056'
   docker service logs phasesix_premigrate
   ```

   Remove the service once the log ends with "OK" or an error:

   ```sh
   docker service rm phasesix_premigrate
   ```

   The migration takes all its locks in one
   statement and waits at most two seconds for them together, so pages that read characters or wiki pages
   wait no longer than that. It sets this limit itself, `PGOPTIONS` isn't needed. After "canceling statement
   due to statement timeout" or "deadlock detected" nothing has changed, run it again. It also stops if a wiki page still embeds a
   character or if anything else in the database refers to the tables.
4. Run `deploy.sh`.

The way back:

- From the first release to an older one: deploy the older version, the migration can stay.
- From the second release to the first: deploy the first, it works without the tables.
- From the second release to one before the first: undo the migration with the one-off service of step 3, with
  the image of the second release and `migrate worlds 0055`. It has the same time limit. Then load the rows
  and deploy the older version:

  ```sh
  db=$(docker ps -q -f name=phasesix_db | head -1)
  docker exec -i "$db" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -1 -v ON_ERROR_STOP=1' \
    < wiki-game-values.sql
  ```

  If a wiki page with old values has been deleted since the dump, `psql` stops and loads nothing. Then remove
  its line from the file, and the lines of the two link tables that name its values.

## Random names for the existing plot images

Since the release with the migration `plots.0043_random_image_names`, new images of plots, handouts and
locations get a random file name. Existing files keep their old, guessable address until this command
has run. Run it once in the web container, after the deploy and at a time when nobody edits plots. A plot,
handout or location saved during the run can get its old file name back:

1. Check that no container with the older version is running any more. It would still store uploads
   under their own name.
2. Back up the database and the folders `plot_images`, `plot_backdrop_images`, `plot_location_images`,
   `plot_handout_images`, `campaign_images` and `campaign_backdrop_images` of the media folder. The command
   deletes the old files.
3. Do a dry run and keep its output:

   ```sh
   /app/.venv/bin/python manage.py randomize_plot_image_names
   ```

   Read the lines "Would delete, nothing uses it" before you go on. The real run deletes these files without
   a copy, and it has no limit for their number as `clear_unused_images` has.
4. Rename. The copies need as much free space as the old files until the end of the run:

   ```sh
   /app/.venv/bin/python manage.py randomize_plot_image_names --rename
   ```

5. Read the lines "Old file stays". A text or another object still names these files, so their old address keeps
   working. To close it, change the text and run the command again. If a plot, handout or location itself is
   named there, it was saved during the run, and running the command again is enough.
6. Do a dry run again. If it shows a line "File missing" that the first one didn't have, copy that file from the
   backup to the same place in the media folder. Then run the command with `--rename` again.

After an abort, run it again. Pages that are open during the run show the images again after a reload. Links
from outside, for example in a chat, stop working.

A rollback to an older version needs no extra step, it finds the renamed files. A backup of the database from
before the run only fits the files from before the run, so restore both together.

## The table plugin bundle

The code plugins for the table (`phasesix`, `dystopia-pack` and `kanuba` in
`apps/table_phasesix/plugins/`) run from their `_bundle/` in production. When a plugin's sources
change, its bundle is stale, the table loads the source modules (slower) and
`test_the_code_plugins_run_their_bundles` fails. Rebuild the bundles with the bundler of the Taflor
version in `uv.lock`, from a Taflor checkout at that tag, and commit `_bundle/` with the change:

```sh
cd <taflor checkout at the pinned tag>
npm ci --ignore-scripts --prefix scripts/bundle
node scripts/bundle/bundle-plugins.mjs --plugins <phasesix>/phasesix/apps/table_phasesix/plugins
node scripts/bundle/bundle-plugins.mjs --plugins <phasesix>/phasesix/apps/table_phasesix/plugins --check
```

Skins (`skin-phasesix`) have no code and need no bundle. Rebuild the bundles as well when the
Taflor pin changes, because the bundler belongs to the Taflor version.

## Updating dystopia-pack and kanuba

`dystopia-pack` and `kanuba` in `apps/table_phasesix/plugins/` are unchanged copies of their
releases plus the `_bundle/` built here. The server installs no plugins itself, so a new version
reaches the tables with a PhaseSix release:

1. Get the zip of the new version and compare its sha256 with the published one. The pack's is in
   Taflor's plugin registry. `kanuba-taflor-<version>.zip` is on the
   [releases page of Kanuba](https://lorebase.eu/sven/kanuba/releases). Put the zip into an empty
   folder outside the repository and list its contents before you unpack it.
2. Read what changed in its JavaScript, since it runs on PhaseSix's own origin. Compare
   `viewer/leaflet.js` in `kanuba` with the official release of the same version. Check that
   `table-plugin.json` fits the Taflor version in `uv.lock` (`api`).
3. Replace the whole folder with the content of the zip's top folder. The folder keeps its name,
   because it has to match the plugin's id. Don't edit the files. pre-commit leaves them alone.
4. Build the bundles as described above.
5. Run `manage.py test apps.table_phasesix` and commit the folder with an entry in
   `CHANGELOG.md`. Name the version and the sha256 in the commit message.

Tables store the ids of the looks they use from `dystopia-pack` (a frame or a paper, for example).
Check its new version for removed ones before you update.

## Pinning a release on the server

`deploy.sh` currently pulls and deploys `lorebase.eu/sven/phasesix:latest`, which is the newest
build of `main`, not necessarily a release. To run a specific release, set the image of the stack's
services in the deployment file to `lorebase.eu/sven/phasesix:X.Y.Z` (or make the tag a variable
that `deploy.sh` reads, e.g. `PHASESIX_IMAGE_TAG`, defaulting to `latest`). Rolling back then means
deploying the previous `X.Y.Z`. That only works when no migration since that release has to be
undone.
