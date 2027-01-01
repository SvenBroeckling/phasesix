"""The table plugins PhaseSix ships (``TABLE_HOST_PLUGIN_DIRS``): every folder is a plugin the
server accepts, the ones every table needs are on, and collectstatic serves their files.

Their client code has node tests of its own (``plugins/<id>/tests``, run with
``node --test 'apps/table_phasesix/plugins/*/tests/test_*.mjs'`` from this folder). A code
plugin's ``_bundle/`` is built with Taflor's bundler (RELEASING.md, "The table plugin bundle")."""

from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core import checks
from django.test import SimpleTestCase, override_settings
from taflor_server import bundled, protocol

from apps.table_phasesix import brand

#: The plugins every PhaseSix table needs: its dice, its brand skins, Kanuba's maps, the
#: dystopia pack and the sea pack, whose ids the production tables use (plan-migration.md,
#: D18). Until Taflor's game locks (M2) every bundled and host plugin is on for every table,
#: so being loaded is being on.
REQUIRED = ("phasesix", "skin-phasesix", "dystopia-pack", "kanuba", "sea-pack")


def host_plugin_folders():
    """The plugin folders of ``TABLE_HOST_PLUGIN_DIRS``, as ``bundled.discover`` reads them."""
    return sorted(
        folder
        for directory in settings.TABLE_HOST_PLUGIN_DIRS
        for folder in Path(directory).iterdir()
        if folder.is_dir() and not folder.name.startswith(("_", "."))
    )


class HostPluginTests(SimpleTestCase):
    def test_every_plugin_folder_passes_the_servers_checks(self):
        folders = host_plugin_folders()
        self.assertEqual(
            [folder.name for folder in folders],
            ["dystopia-pack", "kanuba", "phasesix", "skin-phasesix"],
        )
        # The checks the server runs when it starts (manifest schema, files, ids, order),
        # with Taflor's bundled plugins, so a clash of ids shows too.
        found = bundled.discover(bundled.PLUGINS_DIR, *settings.TABLE_HOST_PLUGIN_DIRS)
        ids = [plugin.id for plugin in found.plugins]
        for folder in folders:
            with self.subTest(plugin=folder.name):
                self.assertIn(folder.name, ids)
                self.assertIn(folder.name, bundled.plugin_ids())

    def test_every_table_gets_the_dice_the_brand_skins_and_the_packs(self):
        for plugin in REQUIRED:
            with self.subTest(plugin=plugin):
                self.assertIn(plugin, bundled.plugin_ids())
                self.assertIn(plugin, [entry["id"] for entry in bundled.lock()])
        self.assertIn("phasesix:phasesix", bundled.ids("diceSystems"))
        for name in brand.TABLE_BRANDS.values():
            with self.subTest(skin=name):
                self.assertIn(f"{brand.SKIN_PLUGIN}:{name}", bundled.ids("skins"))
        # The server reads this list for every marker. A bundled style whose group it
        # doesn't know raises here, and then no marker at all can be placed. The first
        # style of a group is its default, which stays Taflor's.
        markers = protocol.marker_styles()
        self.assertIn("dystopia-pack:camera", markers["position"])
        self.assertIn("dystopia-pack:jammer", markers["effect"])
        self.assertEqual(markers["position"][0], "markers:pin")
        self.assertEqual(markers["effect"][0], "markers:fire")

    def test_collectstatic_copies_the_plugins_but_not_their_tests(self):
        listed = {
            path
            for finder in finders.get_finders()
            for path, _storage in finder.list([])
            if path.startswith("table/plugins/phasesix/")
            or path.startswith("table/plugins/skin-phasesix/")
            or path.startswith("table/plugins/kanuba/")
        }
        for path in (
            "table/plugins/phasesix/table-plugin.json",
            "table/plugins/phasesix/main.js",
            "table/plugins/phasesix/dice.js",
            "table/plugins/phasesix/i18n/de.json",
            "table/plugins/skin-phasesix/skins.json",
            "table/plugins/skin-phasesix/sternlos.css",
            "table/plugins/skin-phasesix/fonts/oxanium-v14-latin-500.woff2",
            # What the plugin loads by address while it runs (``assetUrl``, its viewer page).
            "table/plugins/kanuba/kanuba.css",
            "table/plugins/kanuba/viewer/page.txt",
            "table/plugins/kanuba/viewer/leaflet.css",
            "table/plugins/kanuba/viewer/leaflet.js",
            "table/plugins/kanuba/viewer/shapes.js",
            "table/plugins/kanuba/viewer/archive.js",
            "table/plugins/kanuba/viewer/viewer.js",
        ):
            with self.subTest(path=path):
                self.assertIn(path, listed)
                self.assertTrue(finders.find(path))
        self.assertFalse(
            [path for path in listed if "/tests/" in path or "/_testing/" in path]
        )
        self.assertFalse(finders.find("table/plugins/phasesix/tests/test_main.mjs"))

    @override_settings(DEBUG=False, TAFLOR_PLUGIN_BUNDLES="auto")
    def test_the_code_plugins_run_their_bundles(self):
        """A release runs each code plugin's ``_bundle/``. A source changed since the last
        build makes it stale, and the table loads the source modules (``taflor_server.W001``):
        rebuild it as RELEASING.md says."""
        found = checks.run_checks(tags=[checks.Tags.staticfiles])
        self.assertEqual(
            [message.msg for message in found if message.id == "taflor_server.W001"], []
        )
