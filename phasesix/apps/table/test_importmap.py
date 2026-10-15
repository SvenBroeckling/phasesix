import hashlib
import json
import re
import tempfile
from pathlib import Path
from unittest import mock
from urllib.parse import urljoin

from django.template import Context, Template
from django.test import SimpleTestCase, override_settings

from apps.table import importmap

VERSIONED = re.compile(r"^(?P<url>.+\.js)\?v=[0-9a-f]{12}$")


class ImportMapTest(SimpleTestCase):
    def setUp(self):
        importmap._versions = None
        importmap._asset_versions.clear()
        self.addCleanup(setattr, importmap, "_versions", None)
        self.addCleanup(importmap._asset_versions.clear)

    def imports(self):
        return importmap.import_map()["imports"]

    @override_settings(STATIC_URL="/static/")
    def test_every_module_maps_to_its_versioned_url(self):
        imports = self.imports()
        self.assertIn("/static/table/js/main.js", imports)
        self.assertIn("/static/table/js/objects/grid.js", imports)
        for key, value in imports.items():
            with self.subTest(key=key):
                self.assertEqual(VERSIONED.match(value)["url"], key)

    @override_settings(STATIC_URL="/static/")
    def test_dev_harness_modules_are_left_out(self):
        self.assertFalse([key for key in self.imports() if "/table/js/dev/" in key])

    @override_settings(STATIC_URL="https://public.example.org/static/")
    def test_absolute_static_url_matches_resolved_relative_imports(self):
        imports = self.imports()
        main = importmap.module_url("table/js/main.js")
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

    def test_version_follows_the_module_content(self):
        with tempfile.TemporaryDirectory() as directory:
            module = Path(directory, "table", "js", "probe.js")
            module.parent.mkdir(parents=True)
            module.write_text("export const a = 1;\n")
            with override_settings(STATICFILES_DIRS=[directory], DEBUG=False):
                first = importmap.module_url("table/js/probe.js")
                module.write_text("export const a = 2;\n")
                # Cached per process without DEBUG.
                self.assertEqual(importmap.module_url("table/js/probe.js"), first)
                importmap._versions = None
                second = importmap.module_url("table/js/probe.js")
                with override_settings(DEBUG=True):
                    module.write_text("export const a = 3;\n")
                    third = importmap.module_url("table/js/probe.js")
        self.assertRegex(first, VERSIONED)
        self.assertEqual(len({first, second, third}), 3)

    def test_unknown_module_is_not_versioned(self):
        self.assertNotIn("?v=", importmap.module_url("table/js/missing.js"))

    def test_json_cannot_close_the_script_element(self):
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

    @override_settings(STATIC_URL="https://public.example.org/static/")
    def test_tags_render_the_map_before_the_versioned_entry_module(self):
        html = Template(
            "{% load table_assets %}{% table_import_map %}"
            '<script type="module" src="{% table_module_url \'table/js/main.js\' %}"></script>'
        ).render(Context())
        payload = re.search(r'<script type="importmap">(.*?)</script>', html).group(1)
        main = importmap.module_url("table/js/main.js")
        self.assertEqual(json.loads(payload), importmap.import_map())
        self.assertLess(html.index("importmap"), html.index(f'src="{main}"'))


class AssetUrlTest(SimpleTestCase):
    """Non-module assets (the stylesheet) get the same content version as the modules."""

    def setUp(self):
        importmap._asset_versions.clear()
        self.addCleanup(importmap._asset_versions.clear)

    @override_settings(STATIC_URL="https://public.example.org/static/")
    def test_stylesheet_url_carries_its_content_hash(self):
        from django.contrib.staticfiles import finders

        with open(finders.find("table/css/table.css"), "rb") as file:
            digest = hashlib.sha256(file.read()).hexdigest()[:12]
        self.assertEqual(
            importmap.asset_url("table/css/table.css"),
            f"https://public.example.org/static/table/css/table.css?v={digest}",
        )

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
                importmap._asset_versions.clear()
                second = importmap.asset_url("table/css/probe.css")
                with override_settings(DEBUG=True):
                    asset.write_text("a { color: green; }\n")
                    third = importmap.asset_url("table/css/probe.css")
        self.assertRegex(first, r"/table/css/probe\.css\?v=[0-9a-f]{12}$")
        self.assertEqual(len({first, second, third}), 3)

    def test_unknown_asset_is_not_versioned(self):
        self.assertNotIn("?v=", importmap.asset_url("table/css/missing.css"))

    @override_settings(STATIC_URL="/static/")
    def test_tag_renders_the_versioned_url(self):
        html = Template(
            "{% load table_assets %}{% table_asset_url 'table/css/table.css' %}"
        ).render(Context())
        self.assertEqual(html, importmap.asset_url("table/css/table.css"))
        self.assertRegex(html, r"^/static/table/css/table\.css\?v=[0-9a-f]{12}$")
