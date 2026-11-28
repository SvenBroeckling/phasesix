from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.models import Max
from django.test.utils import CaptureQueriesContext
from PIL import Image

from apps.characters.models import Character, CharacterFoe
from apps.knowledge.tests.test_tables import TableFixture
from apps.knowledge.tests.utils import create_plot, image_bytes
from apps.plots.models import Handout, Location, PlotElement
from apps.rules.models import Extension, Foe
from apps.table.models import TableProp
from apps.table.tests.utils import assert_fog_lock_first
from apps.worlds.models import WikiPage, World


def sent(group_send, group):
    return [call.args[1] for call in group_send.call_args_list if call.args[0] == group]


class SourceCreatorTest(TableFixture):
    """Tokens, props, plot and wiki items written to the object list.

    The fixture's map lies at 0, 0 (1000 × 500 px, a 100 px grid shifted
    20 px right); the table grid is 50 px.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.pc = cls.campaign.character_set.get()
        cls.pet = CharacterFoe.objects.create(
            character=cls.pc, foe=cls.wolf, health=4, max_health=6
        )
        cls.tower = Location.objects.create(
            plot=cls.element.plot,
            name="Tower",
            description="Tall",
            image=SimpleUploadedFile(
                "tower.png", image_bytes(size=(400, 200)), "image/png"
            ),
        )
        cls.element.locations.add(cls.tower)
        cls.portrait = WikiPage.objects.create(
            world=cls.world,
            name_en="Portrait",
            name_de="Bild",
            text_en="See [[harbour|the harbour]].",
            image=SimpleUploadedFile(
                "portrait.png", image_bytes(size=(2048, 1024)), "image/png"
            ),
        )

        # Things of other campaigns and worlds, never reachable from the table.
        other = cls.other_object.table.campaign
        other_plot = create_plot("Far road", cls.outsider, campaign=other)
        cls.other_npc = Character.objects.create(
            name="Stranger",
            created_by=cls.outsider,
            plot=other_plot,
            lineage=cls.pc.lineage,
            pronoun=cls.pc.pronoun,
            currency_map=cls.pc.currency_map,
        )
        cls.other_element = PlotElement.objects.create(
            plot=other_plot, name="Far gate", gm_notes="Far secret"
        )
        cls.other_location = Location.objects.create(
            plot=cls.other_element.plot, name="Far", description="Away"
        )
        cls.other_element.locations.set([cls.other_location])
        far_world = World.objects.create(
            name_en="Farwelt",
            slug="farwelt",
            extension=Extension.objects.create(
                name_de="Far world", identifier="far-world", type="w"
            ),
        )
        cls.other_page = WikiPage.objects.create(
            world=far_world, name_en="Far page", name_de="Fern", text_en="Far text"
        )
        cls.other_foe = Foe.objects.create(
            name_en="Kraken", name_de="Krake", type=cls.wolf.type
        )
        cls.other_prop = TableProp.objects.create(
            identifier="anchor",
            name_en="Anchor",
            name_de="Anker",
            procedural="lamp",
            size=1,
        )

    def setUp(self):
        super().setUp()
        patcher = patch("apps.table.protocol.group_send")
        self.group_send = patcher.start()
        self.addCleanup(patcher.stop)
        self.index_path = f"/tables/{self.table.pk}/objects/index.md"

    def write(self, token=None, expect_error=False, **fields):
        with self.captureOnCommitCallbacks(execute=True):
            return self.call(
                "write",
                path=self.index_path,
                fields=fields,
                token=token,
                expect_error=expect_error,
            )

    def create(self, **fields):
        path = self.write(**fields)
        return self.table.tableobject_set.get(pk=path.rsplit("/", 1)[1][:-3])

    def assertRefused(self, message, **fields):
        count = self.table.tableobject_set.count()
        text = self.write(expect_error=True, **fields)
        self.assertIn(message, text)
        self.assertEqual(self.table.tableobject_set.count(), count)
        self.group_send.assert_not_called()

    def test_a_vehicle_token_is_placed_by_its_character_vehicle(self):
        from apps.characters.models import CharacterVehicle
        from apps.vehicles.models import Vehicle, VehicleType

        truck = CharacterVehicle.objects.create(
            character=self.pc,
            vehicle=Vehicle.objects.create(
                name_de="Laster",
                name_en="Truck",
                type=VehicleType.objects.create(name_de="Autos"),
                size=4,
            ),
        )
        sources_md = self.read(f"/tables/{self.table.pk}/sources.md")
        self.assertIn(f"- vehicle {truck.pk}", sources_md)
        obj = self.create(kind="token", source=f"vehicle {truck.pk}", position="auto")
        self.assertEqual(obj.character_vehicle, truck)
        self.assertEqual(obj.data["shape"], "square")
        self.assertEqual(obj.data["border"], {"color": "#fd7e14", "width": 3})
        # A ground vehicle of size 4: five cells across and three down, 100 px
        # each off the maps ("auto"), as the picker places it.
        self.assertEqual((obj.width, obj.height), (500, 300))
        self.assertEqual(
            list(obj.controlled_by.values_list("pk", flat=True)), [self.player.pk]
        )
        text = self.read(f"/tables/{self.table.pk}/objects/{obj.pk}.md")
        self.assertIn(f'"kind": "vehicle", "id": {truck.pk}', text)

    def test_every_token_source_of_sources_md_makes_a_token(self):
        sources_md = self.read(f"/tables/{self.table.pk}/sources.md")
        for source, link, border in (
            (f"character {self.pc.pk}", ("character", self.pc), "#3d8bfd"),
            (f"npc {self.npc.pk}", ("character", self.npc), "#adb5bd"),
            (f"pet {self.pet.pk}", ("character_foe", self.pet), "#20c997"),
            (f"plot_foe {self.wolf.pk}", ("foe", self.wolf), "#dc3545"),
            (f"world_foe {self.bear.pk}", ("foe", self.bear), "#dc3545"),
        ):
            with self.subTest(source=source):
                self.assertIn(source, sources_md)
                obj = self.create(kind="token", source=source)
                self.assertEqual(getattr(obj, link[0]), link[1])
                self.assertEqual((obj.kind, obj.layer), ("token", "tokens"))
                self.assertEqual(obj.data["border"], {"color": border, "width": 3})
                self.assertEqual(obj.data["shape"], "round")
                # Named as sources.md lists it.
                self.assertIn(f"* {obj.name} - {source}", sources_md)

        # Tokens take the defaults of their source.
        tokens = self.table.tableobject_set
        pc = tokens.get(character=self.pc)
        self.assertEqual(
            list(pc.controlled_by.values_list("pk", flat=True)), [self.player.pk]
        )
        pet = tokens.get(character_foe=self.pet)
        self.assertEqual(pet.data["health"], {"value": 4, "max": 6})
        self.assertEqual(
            list(pet.controlled_by.values_list("pk", flat=True)), [self.player.pk]
        )
        wolf = self.create(
            kind="token", source=f"plot_foe {self.wolf.pk}", name="Alpha"
        )
        self.assertEqual(wolf.name, "Alpha")
        self.assertEqual(
            wolf.data["health"], {"value": self.wolf.health, "max": self.wolf.health}
        )

        # A foe's count places that many tokens, numbered, each on its own
        # spot; the answer is the first.
        before = set(tokens.filter(foe=self.bear).values_list("pk", flat=True))
        first = self.create(
            kind="token", source=f"world_foe {self.bear.pk}", count=3, hidden=True
        )
        pack = list(tokens.filter(foe=self.bear).exclude(pk__in=before))
        self.assertEqual(
            sorted(token.name for token in pack),
            [f"{self.bear.name_en} {number}" for number in (1, 2, 3)],
        )
        self.assertEqual(first.name, f"{self.bear.name_en} 1")
        self.assertTrue(all(token.hidden for token in pack))
        self.assertEqual(len({(token.x, token.y) for token in pack}), 3)
        # Placed "auto" like the first, none of them lands on the map.
        from apps.table import placement

        battlemap = placement.bounds(
            self.map.x, self.map.y, self.map.width, self.map.height
        )
        for token in pack:
            box = (token.x, token.y, token.x + token.width, token.y + token.height)
            self.assertFalse(placement._overlaps(box, battlemap), token.name)
        # On the map, they take its cells side by side.
        on_map = self.create(
            kind="token",
            source=f"world_foe {self.bear.pk}",
            count=2,
            position={"on": str(self.map.pk), "col": 3, "row": 2},
        )
        self.assertEqual((on_map.width, on_map.height), (100, 100))
        for count, message in (
            (0, "count: 1 to 99"),
            (100, "count: 1 to 99"),
            ("2", "count: expected a whole number"),
            (True, "count: expected a whole number"),
        ):
            with self.subTest(count=count):
                self.group_send.reset_mock()
                self.assertRefused(
                    message,
                    kind="token",
                    source=f"plot_foe {self.wolf.pk}",
                    count=count,
                )
        self.group_send.reset_mock()
        self.assertRefused(
            "count: only for a plot_foe",
            kind="token",
            source=f"npc {self.npc.pk}",
            count=2,
        )

        # Tokens come only from the table's sources.
        self.group_send.reset_mock()
        for source, message in (
            (f"npc {self.other_npc.pk}", f"no npc {self.other_npc.pk}"),
            (f"character {self.npc.pk}", f"no character {self.npc.pk}"),
            (f"plot_foe {self.bear.pk}", f"no plot_foe {self.bear.pk}"),
            (f"world_foe {self.other_foe.pk}", f"no world_foe {self.other_foe.pk}"),
            ("dragon 3", "source: expected one of character, npc"),
            ("npc", "source: expected"),
            ("npc 99999999999999999999", "source: expected"),
            ("npc ²", "source: expected"),
            (12, "source: expected"),
        ):
            with self.subTest(source=source):
                self.assertRefused(message, kind="token", source=source)

    def test_tokens_and_props_are_sized_by_the_map_they_land_on(self):
        obj = self.create(
            kind="prop",
            prop="lantern",
            position={"on": str(self.map.pk), "col": 0, "row": 0},
        )
        # A new object is broadcast to everyone, hidden ones to the GM only.
        upserted = {"type": "object.upserted", "object": obj.as_dict()}
        self.assertEqual(sent(self.group_send, self.table.gm_group), [upserted])
        self.assertEqual(sent(self.group_send, self.table.players_group), [upserted])
        # 0.4 m on a grid of 100 px = 1 m.
        self.assertEqual((obj.x, obj.y, obj.width, obj.height), (20, 0, 40, 40))
        self.assertEqual(
            (obj.kind, obj.name, obj.layer), ("prop", "Lantern", "objects")
        )
        self.assertEqual(obj.data, {"prop": "lantern"})
        off_map = self.create(
            kind="prop", prop="lantern", light=False, position={"x": -900, "y": 0}
        )
        self.assertEqual((off_map.x, off_map.width), (-900, 64))
        self.assertEqual(off_map.data, {"prop": "lantern", "light": False})

        on_map = self.create(
            kind="token",
            source=f"npc {self.npc.pk}",
            position={"on": str(self.map.pk), "col": 2, "row": 1},
        )
        self.assertEqual(
            (on_map.x, on_map.y, on_map.width, on_map.height), (220, 100, 100, 100)
        )
        off_map = self.create(
            kind="token", source=f"npc {self.npc.pk}", position={"col": -20, "row": 0}
        )
        self.assertEqual((off_map.x, off_map.y, off_map.width), (-1000, 0, 100))

    def test_props_come_only_from_the_tables_library(self):
        self.assertRefused("no prop 'anchor'", kind="prop", prop="anchor")
        self.assertRefused("no prop 'nothing'", kind="prop", prop="nothing")
        self.assertRefused("light: expected", kind="prop", prop="lantern", light="no")
        text = self.write(
            token=self.player_token, expect_error=True, kind="prop", prop="lantern"
        )
        self.assertNotIn("Saved", text)
        self.assertEqual(self.table.tableobject_set.count(), 3)
        self.group_send.assert_not_called()

    def test_plot_items_come_only_from_the_tables_plot(self):
        # A location id may also be a handout id; take one no handout has.
        missing_handout = (Handout.objects.aggregate(top=Max("pk"))["top"] or 0) + 1
        for fields, message in (
            ({"item": f"location {self.other_location.pk}"}, "no location"),
            (
                {"item": f"element {self.other_element.pk}", "show": "gm_notes"},
                "Unknown plot element",
            ),
            ({"item": f"element {self.element.pk}"}, "show: gm_notes or"),
            ({"item": f"location {self.cellar.pk}", "show": "image"}, "no image"),
            ({"item": f"handout {missing_handout}"}, "no handout"),
            ({"item": "wiki 3"}, "item: expected one of element, location"),
        ):
            with self.subTest(fields=fields):
                self.assertRefused(message, kind="plot_item", **fields)

    def test_plot_and_wiki_items_become_images_or_notes(self):
        with CaptureQueriesContext(connection) as queries:
            obj = self.create(
                kind="plot_item",
                item=f"location {self.tower.pk}",
                position={"x": 0, "y": 900},
            )
        assert_fog_lock_first(self, queries)
        self.assertEqual((obj.kind, obj.name, obj.layer), ("image", "Tower", "objects"))
        self.assertEqual((obj.x, obj.y, obj.width, obj.height), (0, 900, 400, 200))
        self.assertTrue(obj.file.name.startswith(f"table/{self.table.pk}/"))
        with obj.file.open("rb") as stored, Image.open(stored) as image:
            self.assertEqual(image.size, (400, 200))

        tower = self.create(
            kind="plot_item", item=f"location {self.tower.pk}", show="text"
        )
        cellar = self.create(kind="plot_item", item=f"location {self.cellar.pk}")
        letter = self.create(kind="plot_item", item=f"handout {self.letter.pk}")
        summary = self.create(
            kind="plot_item", item=f"element {self.element.pk}", show="player_summary"
        )
        for obj, name, text in (
            (tower, "Tower", "Tall"),
            (cellar, "Cellar", "Dark"),
            (letter, "Letter", "Sealed"),
            (summary, "Gate", "Arrive"),
        ):
            with self.subTest(name=name):
                self.assertEqual((obj.kind, obj.name), ("note", name))
                self.assertEqual(obj.data, {"text": text})
                self.assertEqual(obj.width, 360)
                self.assertFalse(obj.hidden)

        # GM notes become GM info, which players never get.
        self.group_send.reset_mock()
        obj = self.create(
            kind="plot_item",
            item=f"element {self.element.pk}",
            show="gm_notes",
            hidden=False,
        )
        self.assertEqual(
            (obj.kind, obj.name, obj.data["text"]), ("gminfo", "Gate", "Guards")
        )
        self.assertTrue(obj.hidden)
        self.assertEqual(sent(self.group_send, self.table.players_group), [])
        self.assertEqual(len(sent(self.group_send, self.table.gm_group)), 1)

        image = self.create(kind="wiki_item", page=f"wiki {self.portrait.pk}")
        self.assertEqual((image.kind, image.name), ("image", "Portrait"))
        self.assertEqual((image.width, image.height), (1024, 512))
        text = self.create(
            kind="wiki_item", page=f"wiki {self.portrait.pk}", show="text"
        )
        self.assertEqual((text.kind, text.data), ("note", {"text": "See the harbour."}))
        harbour = self.create(
            kind="wiki_item", page=f"wiki {self.page.pk}", hidden=True
        )
        self.assertEqual((harbour.kind, harbour.name), ("note", "Harbour"))
        self.assertTrue(harbour.hidden)

    def test_wiki_items_come_only_from_the_tables_world(self):
        self.assertRefused(
            f"no wiki {self.other_page.pk}",
            kind="wiki_item",
            page=f"wiki {self.other_page.pk}",
        )
        empty = WikiPage.objects.get(world=self.world, name_en="Empty")
        self.assertRefused("no text", kind="wiki_item", page=f"wiki {empty.pk}")
        self.assertRefused("page: expected", kind="wiki_item", page="12")

    def test_auto_and_near_place_objects_where_they_cover_nothing(self):
        first = self.create(kind="plot_item", item=f"location {self.cellar.pk}")
        second = self.create(
            kind="token",
            source=f"npc {self.npc.pk}",
            position={"near": str(first.pk)},
        )
        self.assertGreater(second.x, first.x + first.width)
        third = self.create(kind="plot_item", item=f"handout {self.letter.pk}")
        self.assertTrue(
            third.x >= first.x + first.width
            or third.y >= first.y + first.height
            or third.x + third.width <= first.x
            or third.y + third.height <= first.y
        )

        # Auto and near never put a token on a map: with the start view on
        # the middle of a map with a 70 px grid, the token lands beside the
        # map and keeps the size off the maps.
        self.table.start_view = {"x": 500, "y": 250, "scale": 1}
        self.table.save()
        self.map.data = {"grid": {"enabled": True, "size": 70}}
        self.map.save()
        for position in ("auto", {"near": str(self.npc_token.pk)}):
            with self.subTest(position=position):
                token = self.create(
                    kind="token", source=f"npc {self.npc.pk}", position=position
                )
                self.assertEqual(token.width, 100)
                self.assertTrue(
                    token.x >= 1000
                    or token.y >= 500
                    or token.x + 100 <= 0
                    or token.y + 100 <= 0
                )

    def test_a_master_table_draws_from_its_master_plot(self):
        self.index_path = f"/tables/{self.master_table.pk}/objects/index.md"
        element = PlotElement.objects.create(
            plot=self.master_plot, name="Camp", player_summary="Tents"
        )
        element.foes.set([self.wolf])
        wolf = self.write(
            token=self.staff_token, kind="token", source=f"plot_foe {self.wolf.pk}"
        )
        self.assertIn("Saved", wolf)
        note = self.write(
            token=self.staff_token,
            kind="plot_item",
            item=f"element {element.pk}",
            show="player_summary",
        )
        self.assertIn("Saved", note)
        text = self.write(
            token=self.staff_token,
            expect_error=True,
            kind="plot_item",
            item=f"element {self.element.pk}",
            show="gm_notes",
        )
        self.assertIn("Unknown plot element", text)
        text = self.write(
            token=self.staff_token,
            expect_error=True,
            kind="token",
            source=f"character {self.pc.pk}",
        )
        self.assertIn("no character", text)
