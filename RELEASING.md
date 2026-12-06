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

## The table plugin bundle

PhaseSix's code plugin for the table (`apps/table_phasesix/plugins/phasesix/`) runs from its
`_bundle/` in production. When its sources change, the bundle is stale, the table loads the
source modules (slower) and `test_the_code_plugins_run_their_bundles` fails. Rebuild it with the
bundler of the Taflor version in `uv.lock`, from a Taflor checkout at that tag, and commit
`_bundle/` with the change:

```sh
cd <taflor checkout at the pinned tag>
npm ci --ignore-scripts --prefix scripts/bundle
node scripts/bundle/bundle-plugins.mjs --plugins <phasesix>/phasesix/apps/table_phasesix/plugins
node scripts/bundle/bundle-plugins.mjs --plugins <phasesix>/phasesix/apps/table_phasesix/plugins --check
```

Skins (`skin-phasesix`) have no code and need no bundle. Rebuild the bundle as well when the
Taflor pin changes, because the bundler belongs to the Taflor version.

## Pinning a release on the server

`deploy.sh` currently pulls and deploys `lorebase.eu/sven/phasesix:latest`, which is the newest
build of `main`, not necessarily a release. To run a specific release, set the image of the stack's
services in the deployment file to `lorebase.eu/sven/phasesix:X.Y.Z` (or make the tag a variable
that `deploy.sh` reads, e.g. `PHASESIX_IMAGE_TAG`, defaulting to `latest`). Rolling back then means
deploying the previous `X.Y.Z`. That only works when no migration since that release has to be
undone.
