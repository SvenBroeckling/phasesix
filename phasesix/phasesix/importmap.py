"""Cache-busting URLs and import maps for static ES modules and assets.

Static files are served under unhashed names and without Cache-Control, so a browser may keep a
file it has not seen change for a long time (heuristic freshness) and, after a deploy, combine
cached old modules with new ones: a module importing a name that its cached neighbour does not
export yet fails to load at all. Every module URL therefore gets ``?v=<content hash>``: a page
loads its entry modules with their version, and an import map rewrites the URLs that the
modules' relative imports resolve to (``…/table/js/Camera.js``) to their versioned form. The
keys are ``static()`` URLs, so they match the resolved import URLs for a relative
``STATIC_URL`` as well as for an absolute, cross-origin one.

A page has one import map, rendered before its first module script. The versions come from
the staticfiles finders, i.e. the source files that collectstatic copies, so they are available
in every web process without access to ``STATIC_ROOT``. Other assets (stylesheets, classic
scripts) are versioned the same way with ``asset_url()``.
"""

import hashlib
import json

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.signals import setting_changed
from django.dispatch import receiver
from django.templatetags.static import static
from django.utils.html import format_html
from django.utils.safestring import mark_safe

HASH_LENGTH = 12

_module_sets = []
_asset_versions = {}


class ModuleSet:
    """The ES modules (``*.js``) below the static path ``prefix``, e.g. ``"table/js/"``,
    except those below one of the ``skipped`` prefixes."""

    def __init__(self, prefix, skipped=()):
        self.prefix = prefix
        self.skipped = tuple(skipped)
        self._versions = None
        _module_sets.append(self)

    def _find(self):
        """``{static path: content hash}`` of every module; the first finder wins, as in
        collectstatic."""
        versions = {}
        for finder in finders.get_finders():
            for path, storage in finder.list([]):
                path = path.replace("\\", "/")
                if (
                    not path.startswith(self.prefix)
                    or not path.endswith(".js")
                    or (self.skipped and path.startswith(self.skipped))
                    or path in versions
                ):
                    continue
                with storage.open(path) as file:
                    digest = hashlib.sha256(file.read()).hexdigest()
                versions[path] = digest[:HASH_LENGTH]
        return versions

    def versions(self):
        """Content hashes of the modules, computed once per process (on every call with DEBUG,
        so edited modules get a new version without a restart)."""
        if settings.DEBUG:
            return self._find()
        if self._versions is None:
            self._versions = self._find()
        return self._versions

    def url(self, path, versions=None):
        """The versioned static URL of a module (unversioned if it is unknown).
        ``versions`` reuses one ``versions()`` result for several URLs of a render."""
        url = static(path)
        version = (versions if versions is not None else self.versions()).get(path)
        return f"{url}?v={version}" if version else url

    def imports(self, versions=None):
        """The import map entries: each module's static URL to its versioned URL."""
        versions = versions if versions is not None else self.versions()
        return {
            static(path): f"{static(path)}?v={version}"
            for path, version in sorted(versions.items())
        }

    def reset(self):
        self._versions = None


def _hash_asset(path):
    absolute = finders.find(path)
    if not absolute:
        return None
    with open(absolute, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()[:HASH_LENGTH]


def asset_url(path):
    """The versioned static URL of any static file, e.g. a stylesheet (unversioned if no finder
    knows it). Cached per process like the module versions."""
    if settings.DEBUG:
        version = _hash_asset(path)
    else:
        if path not in _asset_versions:
            _asset_versions[path] = _hash_asset(path)
        version = _asset_versions[path]
    url = static(path)
    return f"{url}?v={version}" if version else url


def reset_asset_versions():
    _asset_versions.clear()


# The same escapes as Django's json_script, so the JSON cannot close the <script> element.
_JSON_SCRIPT_ESCAPES = {ord(">"): "\\u003E", ord("<"): "\\u003C", ord("&"): "\\u0026"}


def import_map_json(import_map):
    return json.dumps(import_map, sort_keys=True).translate(_JSON_SCRIPT_ESCAPES)


def import_map_script(import_map):
    """The ``<script type="importmap">`` element; must come before the page's first module
    script."""
    return format_html(
        '<script type="importmap">{}</script>', mark_safe(import_map_json(import_map))
    )


@receiver(setting_changed)
def _reset_versions(*, setting, **kwargs):
    if setting.startswith("STATIC") or setting in ("INSTALLED_APPS", "DEBUG"):
        for module_set in _module_sets:
            module_set.reset()
        _asset_versions.clear()
