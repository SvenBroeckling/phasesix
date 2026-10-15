"""Cache-busting import map for the table client's ES modules.

Static files are served under unhashed names and without Cache-Control, so after a deploy a
browser could combine cached old modules with new ones. Every module URL therefore gets
``?v=<content hash>``: the page loads ``main.js`` with its version, and an import map rewrites
the URLs that the modules' relative imports resolve to (``…/table/js/Camera.js``) to their
versioned form. The keys are ``static()`` URLs, so they match the resolved import URLs for a
relative ``STATIC_URL`` as well as for an absolute, cross-origin one.

The versions come from the staticfiles finders, i.e. the source files that collectstatic copies,
so they are available in every web process without access to ``STATIC_ROOT``. Other assets of
the page (the stylesheet) are versioned the same way with ``asset_url()``.
"""

import hashlib
import json

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.signals import setting_changed
from django.dispatch import receiver
from django.templatetags.static import static

MODULE_PREFIX = "table/js/"
# Not collected in production (see entrypoints/migrate.sh).
SKIPPED_PREFIXES = ("table/js/dev/",)
HASH_LENGTH = 12

_versions = None
_asset_versions = {}


def _find_modules():
    """``{static path: content hash}`` of every table module; the first finder wins, as in
    collectstatic."""
    versions = {}
    for finder in finders.get_finders():
        for path, storage in finder.list([]):
            path = path.replace("\\", "/")
            if (
                not path.startswith(MODULE_PREFIX)
                or not path.endswith(".js")
                or path.startswith(SKIPPED_PREFIXES)
                or path in versions
            ):
                continue
            with storage.open(path) as file:
                digest = hashlib.sha256(file.read()).hexdigest()
            versions[path] = digest[:HASH_LENGTH]
    return versions


def module_versions():
    """Content hashes of the table modules, computed once per process (on every call with
    DEBUG, so edited modules get a new version without a restart)."""
    global _versions
    if settings.DEBUG:
        return _find_modules()
    if _versions is None:
        _versions = _find_modules()
    return _versions


def module_url(path):
    """The versioned static URL of a table module (unversioned if it is unknown)."""
    url = static(path)
    version = module_versions().get(path)
    return f"{url}?v={version}" if version else url


def _hash_asset(path):
    absolute = finders.find(path)
    if not absolute:
        return None
    with open(absolute, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()[:HASH_LENGTH]


def asset_url(path):
    """The versioned static URL of any static file, e.g. the table's stylesheet (unversioned if
    no finder knows it). Cached per process like the module versions."""
    if settings.DEBUG:
        version = _hash_asset(path)
    else:
        if path not in _asset_versions:
            _asset_versions[path] = _hash_asset(path)
        version = _asset_versions[path]
    url = static(path)
    return f"{url}?v={version}" if version else url


def import_map():
    return {
        "imports": {
            static(path): f"{static(path)}?v={version}"
            for path, version in sorted(module_versions().items())
        }
    }


# The same escapes as Django's json_script, so the JSON cannot close the <script> element.
_JSON_SCRIPT_ESCAPES = {ord(">"): "\\u003E", ord("<"): "\\u003C", ord("&"): "\\u0026"}


def import_map_json():
    return json.dumps(import_map(), sort_keys=True).translate(_JSON_SCRIPT_ESCAPES)


@receiver(setting_changed)
def _reset_versions(*, setting, **kwargs):
    global _versions
    if setting.startswith("STATIC") or setting in ("INSTALLED_APPS", "DEBUG"):
        _versions = None
        _asset_versions.clear()
