import hashlib
import json
import re
import tempfile
from pathlib import Path
from unittest import mock
from urllib.parse import urljoin

from django.contrib.staticfiles import finders
from django.template import Context, Template
from django.test import SimpleTestCase, override_settings

from apps.modals_sidebars.templatetags.modals_sidebars import (
    modals_sidebars_javascript,
)
from apps.table import importmap
from phasesix import importmap as shared

VERSIONED = re.compile(r"^(?P<url>.+\.js)\?v=[0-9a-f]{12}$")


class ImportMapTest(SimpleTestCase):
    def setUp(self):
        importmap.MODULES.reset()
        shared.reset_asset_versions()
        self.addCleanup(importmap.MODULES.reset)
        self.addCleanup(shared.reset_asset_versions)

    def imports(self):
        return importmap.import_map()["imports"]

    def test_modules_map_to_their_content_versioned_urls(self):
        with tempfile.TemporaryDirectory() as directory:
            module = Path(directory, "table", "js", "probe.js")
            module.parent.mkdir(parents=True)
            module.write_text("export const a = 1;\n")
            with override_settings(STATICFILES_DIRS=[directory], DEBUG=False):
                first = importmap.module_url("table/js/probe.js")
                module.write_text("export const a = 2;\n")
                # Cached per process without DEBUG.
                self.assertEqual(importmap.module_url("table/js/probe.js"), first)
                importmap.MODULES.reset()
                second = importmap.module_url("table/js/probe.js")
                with override_settings(DEBUG=True):
                    module.write_text("export const a = 3;\n")
                    third = importmap.module_url("table/js/probe.js")
        self.assertRegex(first, VERSIONED)
        self.assertEqual(len({first, second, third}), 3)
        importmap.MODULES.reset()
        self.assertNotIn("?v=", importmap.module_url("table/js/missing.js"))

        # Every module maps to its versioned url.
        with override_settings(STATIC_URL="/static/"):
            imports = self.imports()
        self.assertIn("/static/table/js/main.js", imports)
        self.assertIn("/static/table/js/objects/grid.js", imports)
        for key, value in imports.items():
            with self.subTest(key=key):
                self.assertEqual(VERSIONED.match(value)["url"], key)
        # Dev harness modules are left out.
        self.assertFalse([key for key in imports if "/table/js/dev/" in key])

        with override_settings(STATIC_URL="https://public.example.org/static/"):
            imports = self.imports()
            main = importmap.module_url("table/js/main.js")
            html = Template(
                "{% load table_assets %}{% table_import_map %}"
                '<script type="module" src="{% table_module_url \'table/js/main.js\' %}">'
                "</script>"
            ).render(Context())
            import_map = importmap.import_map()
        # An absolute static URL matches the resolved relative imports.
        self.assertEqual(
            main, imports["https://public.example.org/static/table/js/main.js"]
        )
        # The browser resolves `import "./objects/grid.js"` in main.js against main.js's URL
        # (query dropped) and only then applies the import map.
        for specifier in ("./Table.js", "./objects/grid.js"):
            with self.subTest(specifier=specifier):
                self.assertIn(urljoin(main, specifier), imports)
        grid = imports["https://public.example.org/static/table/js/objects/grid.js"]
        self.assertIn(urljoin(grid, "../i18n.js"), imports)
        # The tags render the map before the versioned entry module.
        payload = re.search(r'<script type="importmap">(.*?)</script>', html).group(1)
        self.assertEqual(json.loads(payload), import_map)
        self.assertLess(html.index("importmap"), html.index(f'src="{main}"'))

        # The site's modals and sidebars (base.html) are versioned the same way: a cached old
        # common.js can no longer break sidebar_right.js, which imports a newer export from it.
        with override_settings(STATIC_URL="https://public.example.org/static/"):
            html = modals_sidebars_javascript()
        payload = re.search(r'<script type="importmap">(.*?)</script>', html).group(1)
        site_imports = json.loads(payload)["imports"]
        entry = re.search(
            r'<script type="module" src="([^"]+sidebar_right\.js[^"]*)"', html
        )
        self.assertRegex(entry.group(1), VERSIONED)
        # `import "./common.js"` resolves against the entry's URL to a key of the map, whose
        # value carries common.js's content hash.
        common = urljoin(entry.group(1), "./common.js")
        with open(finders.find("modals_sidebars/js/common.js"), "rb") as file:
            digest = hashlib.sha256(file.read()).hexdigest()[:12]
        self.assertEqual(site_imports[common], f"{common}?v={digest}")
        self.assertLess(html.index("importmap"), html.index('type="module"'))

        # The JSON cannot close the script element.
        evil = {"imports": {"/x/</script><b>.js": "/x/&.js"}}
        with mock.patch.object(importmap, "import_map", return_value=evil):
            html = Template("{% load table_assets %}{% table_import_map %}").render(
                Context()
            )
        self.assertEqual(html.count("</script>"), 1)
        self.assertNotIn("<b>", html)
        payload = html.removeprefix('<script type="importmap">').removesuffix(
            "</script>"
        )
        self.assertEqual(json.loads(payload), evil)


class AssetUrlTest(SimpleTestCase):
    """Non-module assets (the stylesheet) get the same content version as the modules."""

    def setUp(self):
        shared.reset_asset_versions()
        self.addCleanup(shared.reset_asset_versions)

    def test_version_follows_the_asset_content(self):
        with tempfile.TemporaryDirectory() as directory:
            asset = Path(directory, "table", "css", "probe.css")
            asset.parent.mkdir(parents=True)
            asset.write_text("a { color: red; }\n")
            with override_settings(STATICFILES_DIRS=[directory], DEBUG=False):
                first = importmap.asset_url("table/css/probe.css")
                asset.write_text("a { color: blue; }\n")
                # Cached per process without DEBUG.
                self.assertEqual(importmap.asset_url("table/css/probe.css"), first)
                shared.reset_asset_versions()
                second = importmap.asset_url("table/css/probe.css")
                with override_settings(DEBUG=True):
                    asset.write_text("a { color: green; }\n")
                    third = importmap.asset_url("table/css/probe.css")
        self.assertRegex(first, r"/table/css/probe\.css\?v=[0-9a-f]{12}$")
        self.assertEqual(len({first, second, third}), 3)

    def test_unknown_asset_is_not_versioned(self):
        self.assertNotIn("?v=", importmap.asset_url("table/css/missing.css"))

        # The stylesheet's URL carries its content hash, also in the tag.
        with open(finders.find("table/css/table.css"), "rb") as file:
            digest = hashlib.sha256(file.read()).hexdigest()[:12]
        with override_settings(STATIC_URL="https://public.example.org/static/"):
            self.assertEqual(
                importmap.asset_url("table/css/table.css"),
                f"https://public.example.org/static/table/css/table.css?v={digest}",
            )
        with override_settings(STATIC_URL="/static/"):
            html = Template(
                "{% load table_assets %}{% table_asset_url 'table/css/table.css' %}"
            ).render(Context())
        self.assertEqual(html, f"/static/table/css/table.css?v={digest}")
