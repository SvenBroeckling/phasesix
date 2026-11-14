import io
import math
import posixpath
import re

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles import finders
from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.armory.models import CurrencyMap
from apps.characters.models import Character, Pronoun
from apps.plots.models import Plot
from apps.rules.models import Extension, Foe, FoeType, Lineage
from apps.table import importmap, sandbox
from apps.table.models import DicePreferences, Table, TableObject, TablePreferences
from apps.worlds.models import World

HOSTS = ["testserver", "tirakan.test", "nexus.test"]
# Keys that would let the sandbox talk to the server.
SERVER_KEYS = re.compile(r"^(?:ws|csrf)|_url$")
# Static or media files the scene shows: the only URLs it may hold.
ASSET_KEYS = {"url", "image_url", "model_url", "preview_url"}
IMPORT = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(?\s*)["'](?P<path>\.{1,2}/[^"']+)["']"""
)


def png():
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), "#3b5a7a").save(buffer, "PNG")
    return ContentFile(buffer.getvalue(), "portrait.png")


def walk(value, path=""):
    """Every ``(path, key, value)`` of a JSON-like value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield path, key, item
            yield from walk(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from walk(item, f"{path}[{index}]")


@override_settings(ALLOWED_HOSTS=HOSTS)
class TableSandboxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.core = Extension.objects.create(
            name_en="Core", identifier="sandbox-core", type="x", is_mandatory=True
        )
        cls.tirakan = Extension.objects.create(
            name_en="Tirakan", identifier="sandbox-tirakan", type="w"
        )
        cls.nexus = Extension.objects.create(
            name_en="Nexus", identifier="sandbox-nexus", type="w"
        )
        for extension, host, theme in (
            (cls.tirakan, "tirakan.test", "theme/tirakan.scss"),
            (cls.nexus, "nexus.test", "theme/nexus.scss"),
        ):
            World.objects.create(
                name_de=extension.name_en,
                brand_name_de=extension.name_en,
                slug=extension.identifier,
                extension=extension,
                dns_domain_name=host,
                scss_file=theme,
                brand_logo="brand_logos/sandbox.png",
            )
        currency = CurrencyMap.objects.create(name="Coins")
        lineage = Lineage.objects.create(name_en="Human", base_max_health=7)
        pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        owner = User.objects.create_user("sandbox-owner")

        def character(name, extension, on_start_page=True, image=True, **fields):
            character = Character.objects.create(
                name=name,
                created_by=owner,
                lineage=lineage,
                pronoun=pronoun,
                currency_map=currency,
                may_appear_on_start_page=on_start_page,
                **fields,
            )
            character.extensions.set([extension])
            if image:
                character.image.save("portrait.png", png())
            return character

        character("Ysolde of Tirakan", cls.tirakan)
        character("Vex of Nexus", cls.nexus)
        character("Hidden from the start page", cls.tirakan, on_start_page=False)
        character("Without a portrait", cls.tirakan, image=False)
        # A master plot's NPC, on the start page and with a portrait like a showcase hero.
        plot = Plot.objects.create(
            name="Sandbox plot",
            created_by=owner,
            player_abstract="",
            gm_description="",
            world_extension=cls.tirakan,
            epoch_extension=Extension.objects.create(
                name_en="Epoch", identifier="sandbox-epoch", type="e"
            ),
        )
        character("Plot NPC", cls.tirakan, plot=plot)

        foe_type = FoeType.objects.create(name_en="Beasts")

        def foe(name, extension, **fields):
            foe = Foe.objects.create(
                name_en=name, name_de=name, type=foe_type, health=5, **fields
            )
            foe.extensions.set([extension])
            return foe

        foe("Core wolf", cls.core)
        foe("Tirakan wyrm", cls.tirakan)
        foe("Nexus drone", cls.nexus)
        foe("Homebrew horror", cls.tirakan, is_homebrew=True)
        cls.user = User.objects.create_user("sandbox-visitor")

    def get(self, host="testserver", **params):
        # In English: the tests read the page's texts.
        return self.client.get(
            reverse("table:sandbox"),
            params,
            headers={"host": host, "accept-language": "en"},
        )

    def names(self, config, kind):
        return {
            source["name"] for source in config["sources"] if source["kind"] == kind
        }

    def test_nothing_is_written(self):
        # Visitors play the GM and see hidden objects ...
        config = self.get().context["config"]
        objects = config["objects"]
        self.assertEqual(
            config["me"], {"user_id": sandbox.GM_ID, "is_gm": True, "role": "gm"}
        )
        self.assertTrue(any(obj["hidden"] for obj in objects))
        # ... the player view has none.
        config = self.get(**{"as": "player"}).context["config"]
        self.assertEqual(config["me"]["user_id"], sandbox.PLAYER_ID)
        self.assertFalse(config["me"]["is_gm"])
        self.assertFalse(
            any(obj["hidden"] or obj["kind"] == "gminfo" for obj in config["objects"])
        )

        # The heroes explore FOG_RANGE cells around them at the start
        # (OfflineSync): the GM's first view is mostly explored, but a foe waits
        # in the fog. An object is explored when its centre is within the range
        # plus half a hero of a hero's centre (fog.js, ``revealCapsule``); a few
        # px of mask sampling either way.
        battlemap = objects[0]
        reach = (battlemap["data"]["fog"]["range"] + 0.5) * sandbox.CELL
        sample = max(battlemap["width"], battlemap["height"]) / 256

        def centre(obj):
            return obj["x"] + obj["width"] / 2, obj["y"] + obj["height"] / 2

        heroes = [centre(obj) for obj in objects if obj["character_id"]]

        def distance(obj):
            return min(math.dist(centre(obj), hero) for hero in heroes)

        foes = [obj for obj in objects if obj["foe_id"] and not obj["hidden"]]
        self.assertTrue(any(distance(foe) < reach - sample for foe in foes))
        self.assertTrue(any(distance(foe) > reach + sample for foe in foes))
        candles = [obj for obj in objects if obj["kind"] == "prop"]
        self.assertTrue(any(distance(candle) < reach - sample for candle in candles))

        # The scene has a map, heroes, foes, props, a measure, a note and GM info.
        config = self.get("tirakan.test").context["config"]
        kinds = [obj["kind"] for obj in config["objects"]]
        self.assertEqual(kinds.count("map"), 1)
        self.assertEqual(kinds.count("token"), sandbox.HERO_COUNT + sandbox.FOE_COUNT)
        self.assertEqual(kinds.count("measure"), 1)
        self.assertEqual(kinds.count("note"), 1)
        self.assertEqual(kinds.count("gminfo"), 2)
        self.assertIn("prop", kinds)
        battlemap = next(obj for obj in config["objects"] if obj["kind"] == "map")
        self.assertTrue(battlemap["locked"])
        self.assertTrue(battlemap["data"]["grid"]["enabled"])
        self.assertTrue(battlemap["data"]["fog"]["enabled"])
        self.assertTrue(finders.find("table/sandbox/battlemap.jpg"))
        props = {prop["identifier"] for prop in config["props"]}
        for obj in config["objects"]:
            if obj["kind"] == "prop":
                self.assertIn(obj["data"]["prop"], props)
        # The heroes are the player's, their portraits the characters' own.
        heroes = [obj for obj in config["objects"] if obj["character_id"]]
        self.assertTrue(
            all(obj["controlled_by"] == [sandbox.PLAYER_ID] for obj in heroes)
        )
        self.assertTrue(heroes[0]["url"].startswith(settings.MEDIA_URL))
        self.assertEqual(heroes[0]["data"]["health"], {"value": 7, "max": 7})
        self.assertIn("<strong>Try this</strong>", config["objects"][1]["html"])
        self.assertEqual(config["labels"]["status.offline"], "Sandbox")

        # The config has no endpoint, socket or CSRF token.
        self.client.force_login(self.user)
        response = self.get()
        config = response.context["config"]
        asset_prefixes = (settings.STATIC_URL, settings.MEDIA_URL)
        for path, key, value in walk(config):
            with self.subTest(path=path, key=key):
                if key in ASSET_KEYS:
                    self.assertTrue(value is None or value.startswith(asset_prefixes))
                else:
                    self.assertIsNone(SERVER_KEYS.search(key))
        self.assertNotIn("csrftoken", response.cookies)
        self.assertNotContains(response, "csrfmiddlewaretoken")
        self.assertNotContains(response, "/ws/")

        self.get(**{"as": "player"})
        self.assertFalse(Table.objects.exists())
        self.assertFalse(TableObject.objects.exists())
        self.assertFalse(DicePreferences.objects.exists())
        self.assertFalse(TablePreferences.objects.exists())

    def test_a_proxy_names_the_brand_with_x_forwarded_host(self):
        response = self.client.get(
            reverse("table:sandbox"), headers={"x-forwarded-host": "nexus.test"}
        )
        self.assertIn(
            "Vex of Nexus", self.names(response.context["config"], "character")
        )
        self.assertEqual(response.context["brand_name"], "Nexus")
        # The page takes the brand look of its domain (the brand layer, brand.css).
        self.assertEqual(response.context["table_brand"], "nexus")
        for host, brand in (
            ("tirakan.test", "tirakan"),
            ("nexus.test", "nexus"),
            ("testserver", "phasesix"),
        ):
            with self.subTest(host=host):
                self.assertEqual(self.get(host).context["table_brand"], brand)

        # Tokens are scoped to the brand by host.
        config = self.get("tirakan.test").context["config"]
        self.assertEqual(
            self.names(config, "character"),
            {"Ysolde of Tirakan", *sandbox.fallback_heroes()[1:]},
        )
        self.assertEqual(
            self.names(config, "plot_foe"),
            {"Core wolf", "Tirakan wyrm", sandbox.fallback_foes()[2][0]},
        )
        config = self.get("nexus.test").context["config"]
        self.assertIn("Vex of Nexus", self.names(config, "character"))
        self.assertNotIn("Ysolde of Tirakan", self.names(config, "character"))
        self.assertIn("Nexus drone", self.names(config, "plot_foe"))
        self.assertNotIn("Tirakan wyrm", self.names(config, "plot_foe"))
        # PhaseSix shows the start page's characters with a portrait and core foes.
        config = self.get().context["config"]
        heroes = self.names(config, "character")
        self.assertLessEqual({"Ysolde of Tirakan", "Vex of Nexus"}, heroes)
        self.assertNotIn("Hidden from the start page", heroes)
        self.assertNotIn("Without a portrait", heroes)
        self.assertIn("Core wolf", self.names(config, "plot_foe"))
        self.assertNotIn("Tirakan wyrm", self.names(config, "plot_foe"))
        # Plot NPCs never become heroes, homebrew foes are left out.
        for host in HOSTS:
            with self.subTest(host=host):
                config = self.get(host).context["config"]
                self.assertNotIn("Plot NPC", self.names(config, "character"))
                self.assertNotIn("Homebrew horror", self.names(config, "plot_foe"))


class SandboxImportMapTest(SimpleTestCase):
    """The sandbox ships to production: everything it imports is in the import map, so no
    module comes from the dev harness, which collectstatic leaves out."""

    def setUp(self):
        importmap.MODULES.reset()
        self.addCleanup(importmap.MODULES.reset)

    def test_every_import_of_the_sandbox_is_in_the_import_map(self):
        versions = importmap.module_versions()
        seen = set()
        pending = ["table/js/sandbox/main.js"]
        while pending:
            module = pending.pop()
            if module in seen:
                continue
            seen.add(module)
            self.assertIn(module, versions)
            with open(finders.find(module), encoding="utf-8") as file:
                source = file.read()
            for match in IMPORT.finditer(source):
                pending.append(
                    posixpath.normpath(
                        posixpath.join(posixpath.dirname(module), match["path"])
                    )
                )
        self.assertIn("table/js/sandbox/SandboxSync.js", seen)
        self.assertIn("table/js/OfflineSync.js", seen)
        self.assertFalse(
            [module for module in seen if module.startswith("table/js/dev/")]
        )
