"""Cache-busting import map for the table client's ES modules (see ``phasesix.importmap``).

The table pages load ``main.js`` (or the sandbox's) with its version and render this import
map, which versions every module under ``table/js/``. Other assets of the page (the
stylesheets, the admin scripts) are versioned with ``asset_url()``.
"""

from phasesix import importmap as shared
from phasesix.importmap import asset_url  # noqa: F401 (the table's asset URLs)

# The dev harness modules are not collected in production (see entrypoints/migrate.sh).
MODULES = shared.ModuleSet("table/js/", skipped=("table/js/dev/",))

module_versions = MODULES.versions
module_url = MODULES.url


def import_map():
    return {"imports": MODULES.imports()}


def import_map_json():
    return shared.import_map_json(import_map())
