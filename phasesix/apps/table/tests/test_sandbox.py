import io
import math
import posixpath
from collections import Counter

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
from apps.table import importmap, protocol, sandbox
from apps.table.models import DicePreferences, Table, TableObject, TablePreferences
from apps.table.path_styles import PATH_MARKERS, PATH_MOTIONS, PATH_STYLES
from apps.table.preferences import TOKEN_FRAMES
from apps.table.table_settings import PATTERNS
from apps.table.tests.utils import ASSET_KEYS, IMPORT, SERVER_KEYS, walk
from apps.worlds.models import World

HOSTS = ["testserver", "tirakan.test", "nexus.test", "sternlos.test"]


def png():
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), "#3b5a7a").save(buffer, "PNG")
    return ContentFile(buffer.getvalue(), "portrait.png")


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
        cls.sternlos = Extension.objects.create(
            name_en="Sternlos", identifier="sandbox-sternlos", type="w"
        )
        for extension, host, theme in (
            (cls.tirakan, "tirakan.test", "theme/tirakan.scss"),
            (cls.nexus, "nexus.test", "theme/nexus.scss"),
            (cls.sternlos, "sternlos.test", "theme/sternlos.scss"),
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

        self.assertIn("You are a player now", config["objects"][1]["html"])
        # The player's own pieces: the heroes, their companion and a die.
        own = [obj for obj in config["objects"] if obj["controlled_by"]]
        self.assertEqual(
            sorted(obj["kind"] for obj in own),
            ["die"] + ["token"] * (sandbox.HERO_COUNT + 1),
        )
        self.assertTrue(all(obj["controlled_by"] == [sandbox.PLAYER_ID] for obj in own))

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
        lights = [obj for obj in objects if obj["kind"] == "prop"]
        self.assertTrue(any(distance(light) < reach - sample for light in lights))

        # The scene: three areas with every kind of object the client has
        # without a server (no video: there is no clip to bundle).
        config = self.get("tirakan.test").context["config"]
        objects = config["objects"]
        kinds = Counter(obj["kind"] for obj in objects)
        self.assertEqual(
            kinds,
            {
                "map": 1,
                # The travel map; the wanted portrait comes with a foe's image.
                "image": 1,
                # The note to try, the letter, the wanted poster and two text labels:
                # the music's caption and the lake's name on the travel map.
                "note": 5,
                "audio": 1,
                "token": sandbox.HERO_COUNT + sandbox.FOE_COUNT + 1,
                "measure": 4,
                "prop": 3,
                "path": 3,
                "marker": 4,
                "gminfo": 4,
                "die": 2,
            },
        )
        by_id = {obj["id"]: obj for obj in objects}
        self.assertEqual(len(by_id), len(objects))
        battlemap = by_id["sandbox-map"]
        self.assertTrue(battlemap["locked"])
        self.assertTrue(battlemap["data"]["grid"]["enabled"])
        self.assertTrue(battlemap["data"]["fog"]["enabled"])
        for name in ("battlemap.jpg", "region.jpg", "yavonian-folk-music.mp3"):
            with self.subTest(file=name):
                self.assertTrue(finders.find(f"table/sandbox/{name}"))
        props = {prop["identifier"] for prop in config["props"]}
        for obj in objects:
            if obj["kind"] == "prop":
                self.assertIn(obj["data"]["prop"], props)
        # The heroes are the player's, their portraits the characters' own.
        heroes = [obj for obj in objects if obj["character_id"]]
        self.assertTrue(
            all(obj["controlled_by"] == [sandbox.PLAYER_ID] for obj in heroes)
        )
        self.assertTrue(heroes[0]["url"].startswith(settings.MEDIA_URL))
        self.assertEqual(heroes[0]["data"]["health"], {"value": 7, "max": 7})
        # Their companion is a pet of the first hero.
        (pet,) = [obj for obj in objects if obj["character_foe_id"]]
        self.assertEqual(pet["owner_character_id"], heroes[0]["character_id"])
        self.assertIn(
            {"kind": "pet", "id": pet["character_foe_id"]},
            [{"kind": s["kind"], "id": s["id"]} for s in config["sources"]],
        )
        self.assertIn("<strong>Try this</strong>", objects[1]["html"])
        self.assertEqual(config["labels"]["status.offline"], "Sandbox")

        # Everything it uses is something a real table accepts: the same
        # registries the server checks (``protocol``, ``path_styles``, ...).
        measures = [obj for obj in objects if obj["kind"] == "measure"]
        self.assertEqual(
            sorted(obj["data"]["shape"] for obj in measures),
            ["circle", "cone", "line", "rect"],
        )
        for obj in objects:
            data = obj["data"]
            with self.subTest(id=obj["id"]):
                if obj["kind"] == "path":
                    self.assertIn(data["style"], PATH_STYLES)
                    self.assertIn(data.get("motion", "none"), PATH_MOTIONS)
                    for end in ("start", "end"):
                        self.assertIn(data.get(end, "none"), PATH_MARKERS)
                    self.assertGreaterEqual(len(data["nodes"]), 2)
                    for node in data["nodes"]:
                        self.assertTrue(0 <= node["x"] <= obj["width"])
                        self.assertTrue(0 <= node["y"] <= obj["height"])
                elif obj["kind"] == "marker":
                    self.assertIn(data["style"], protocol.MARKER_STYLES[data["group"]])
                    self.assertEqual(obj["created_by_id"], sandbox.GM_ID)
                elif obj["kind"] == "note":
                    self.assertIn(data.get("style", "sticky"), protocol.NOTE_STYLES)
                    self.assertTrue(obj["html"])
                elif obj["kind"] == "gminfo":
                    self.assertIn(data["icon"], protocol.GMINFO_ICONS)
                    self.assertTrue(obj["hidden"])
                elif obj["kind"] == "image":
                    self.assertIn(data["imageFrame"], protocol.IMAGE_FRAMES)
                elif obj["kind"] == "die":
                    self.assertEqual(protocol.die_data(data, {}), data)
                    self.assertEqual(obj["width"], protocol.DIE_SIZE)

        def box(obj):
            return obj["x"], obj["y"], obj["x"] + obj["width"], obj["y"] + obj["height"]

        def overlap(a, b):
            return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]

        # The dice lie apart from everything else on the battlemap: heroes,
        # foes, markers, measures, each other.
        dice = [obj for obj in objects if obj["kind"] == "die"]
        for die in dice:
            for other in objects:
                if other is die or other["layer"] == "map":
                    continue
                with self.subTest(die=die["id"], other=other["id"]):
                    self.assertFalse(overlap(box(die), box(other)))
        self.assertEqual(
            sum(
                1
                for obj in objects
                if obj["kind"] == "gminfo" and obj["data"]["section"]
            ),
            2,
        )
        # The saved views menu lists the scene's two views and its navigation markers.
        self.assertEqual(len(config["saved_views"]), 2)
        navigation = [
            obj["name"]
            for obj in objects
            if obj["kind"] == "marker" and obj["data"].get("navigation")
        ]
        self.assertEqual(navigation, ["The village", "The outpost", "The gate"])
        # The route follows the travel map: every node lies on the picture.
        region = by_id["sandbox-region"]
        route = by_id["sandbox-path-route"]
        self.assertGreaterEqual(route["x"], region["x"])
        self.assertLessEqual(route["x"] + route["width"], region["x"] + region["width"])
        self.assertGreaterEqual(route["y"], region["y"])
        self.assertLessEqual(
            route["y"] + route["height"], region["y"] + region["height"]
        )

        # The music waits for the visitor and names who made it: on its card, in
        # the caption under it and in the settings' Credits tab.
        music = by_id["sandbox-music"]
        self.assertEqual(music["data"]["playback"]["playing"], False)
        self.assertEqual(music["name"], "Yavonian Folk Music (efka)")
        caption = by_id["sandbox-note-music"]
        self.assertFalse(caption["hidden"])
        self.assertEqual(caption["data"]["style"], "label")
        # The lake's name lies on the travel map.
        lake = by_id["sandbox-label-lake"]
        self.assertEqual(lake["data"]["style"], "label")
        self.assertTrue(region["x"] < lake["x"] < region["x"] + region["width"])
        self.assertTrue(region["y"] < lake["y"] < region["y"] + region["height"])
        # Right under the card, as its caption.
        self.assertEqual(caption["x"], music["x"])
        gap = caption["y"] - (music["y"] + music["height"])
        self.assertTrue(0 <= gap <= 12, gap)
        self.assertEqual(
            config["credits"],
            [
                {
                    "name": "Yavonian Folk Music",
                    "credit": {"author": "efka", "source": "Music inspired by Tirakan"},
                }
            ],
        )

        # The first view fits the note and the battlemap. A portrait phone
        # starts on the heroes' corner instead, at about life size, with the
        # note right below the map and its beginning in view.
        views = config["views"]
        self.assertEqual(
            set(views),
            {
                "landscape",
                "portrait",
                "portrait_objects",
                "small_landscape",
                "small_landscape_objects",
                "small_without",
            },
        )
        # A phone held sideways (844 x 390, about 300 px left under the bar)
        # shows the heroes and the top of the note beside them, readable: the
        # view is no wider than 1100 world px and no higher than 400.
        sideways = views["small_landscape"]
        self.assertLess(sideways["width"], 1100)
        self.assertLess(sideways["height"], 400)
        note_at = views["small_landscape_objects"]["sandbox-note-try"]
        s_left = sideways["x"] - sideways["width"] / 2
        s_right = sideways["x"] + sideways["width"] / 2
        s_top = sideways["y"] - sideways["height"] / 2
        s_bottom = sideways["y"] + sideways["height"] / 2
        for hero in heroes:
            self.assertTrue(
                s_left <= hero["x"] and hero["x"] + hero["width"] <= s_right
            )
            self.assertTrue(
                s_top <= hero["y"] and hero["y"] + hero["height"] <= s_bottom
            )
        self.assertTrue(s_left <= note_at["x"] and s_top <= note_at["y"] < s_top + 40)
        # A small screen leaves out what moves all the time beside the heroes.
        self.assertLessEqual(set(views["small_without"]), set(by_id))
        for object_id in views["small_without"]:
            self.assertEqual(by_id[object_id]["kind"], "marker")
        self.assertEqual(set(views["portrait_objects"]), {"sandbox-note-try"})
        moved = views["portrait_objects"]["sandbox-note-try"]
        portrait = views["portrait"]
        self.assertGreaterEqual(moved["y"], battlemap["y"] + battlemap["height"])
        self.assertLess(portrait["width"], 520)
        left = portrait["x"] - portrait["width"] / 2
        right = portrait["x"] + portrait["width"] / 2
        top = portrait["y"] - portrait["height"] / 2
        bottom = portrait["y"] + portrait["height"] / 2
        for hero in heroes:
            self.assertTrue(left <= hero["x"] and hero["x"] + hero["width"] <= right)
            self.assertTrue(top <= hero["y"] and hero["y"] + hero["height"] <= bottom)
        self.assertTrue(
            left <= moved["x"] and moved["x"] + objects[1]["width"] <= right
        )
        self.assertTrue(top < moved["y"] < bottom)

        # The scene keeps few things moving on their own, for phones: the table
        # has no animated effect, and one path has a motion.
        self.assertNotIn("effect", config["table"])
        self.assertEqual(
            [obj["id"] for obj in objects if obj["data"].get("motion")],
            ["sandbox-path-patrol"],
        )
        self.assertEqual(
            [obj["id"] for obj in objects if obj["data"].get("group") == "effect"],
            ["sandbox-marker-fire"],
        )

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

    def test_the_visitors_own_trail_shows_on_their_moves(self):
        # Nobody logged in, or no choice: the default, which the looks leave out.
        config = self.get().context["config"]
        self.assertEqual(config["prefs"]["trail_style"], "steps")
        self.assertEqual(config["looks"]["trails"], {})

        # A user's stored trail goes with the id they play here, as on a table.
        TablePreferences.objects.create(user=self.user, trail_style="sparks")
        self.client.force_login(self.user)
        for params, me_id in (
            ({}, sandbox.GM_ID),
            ({"as": "player"}, sandbox.PLAYER_ID),
        ):
            with self.subTest(params=params):
                config = self.get(**params).context["config"]
                self.assertEqual(config["me"]["user_id"], me_id)
                self.assertEqual(config["prefs"]["trail_style"], "sparks")
                self.assertEqual(config["looks"]["trails"], {str(me_id): "sparks"})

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
            ("sternlos.test", "sternlos"),
            ("testserver", "phasesix"),
        ):
            with self.subTest(host=host):
                response = self.get(host)
                self.assertEqual(response.context["table_brand"], brand)
                # Each brand has its cloth and the heroes' token frames, all of
                # them ones a table can have.
                config = response.context["config"]
                look = sandbox.BRAND_LOOKS[brand]
                self.assertEqual(config["table"]["pattern"]["key"], look["pattern"])
                self.assertIn(look["pattern"], PATTERNS)
                frames = list(config["looks"]["characters"].values())
                self.assertEqual(frames, list(look["frames"]))
                self.assertLessEqual(set(frames), set(TOKEN_FRAMES))
                self.assertIn(look["light"], {p["identifier"] for p in config["props"]})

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


class OfflinePagesImportMapTest(SimpleTestCase):
    """The sandbox and the preview ship to production: everything they import is in the
    import map, so no module comes from the dev harness, which collectstatic leaves out."""

    def setUp(self):
        importmap.MODULES.reset()
        self.addCleanup(importmap.MODULES.reset)

    def test_every_import_of_the_offline_pages_is_in_the_import_map(self):
        versions = importmap.module_versions()
        for entry, expected in (
            (
                "table/js/sandbox/main.js",
                {"table/js/sandbox/SandboxSync.js", "table/js/OfflineSync.js"},
            ),
            ("table/js/preview/main.js", {"table/js/preview/PreviewSync.js"}),
        ):
            with self.subTest(entry=entry):
                seen = set()
                pending = [entry]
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
                self.assertLessEqual(expected, seen)
                self.assertFalse(
                    [module for module in seen if module.startswith("table/js/dev/")]
                )
