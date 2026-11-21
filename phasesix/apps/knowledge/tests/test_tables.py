import re
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import resolve

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.knowledge import paths  # noqa: F401 (registers the creators first)
from apps.knowledge.docs import PATHS_URLCONF, read_frontmatter
from apps.knowledge.kinds import table_creators
from apps.knowledge.kinds.table_creators import (
    COMMON_FIELDS,
    CREATORS,
    Creator,
    centred,
    register,
)
from apps.knowledge.kinds.table_placement import (
    AUTO,
    cell_box,
    grid_under,
    map_cell_box,
    parse_position,
    table_box,
)
from apps.knowledge.kinds.tables import FOG_KEYS, object_fields, tables_line
from apps.knowledge.models import AccessToken
from apps.knowledge.prompts import INSTRUCTIONS, PROMPTS, plot_prompt
from apps.knowledge.tests.utils import (
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
)
from apps.plots.models import Handout, Location, Plot, PlotElement
from apps.rules.models import Foe, FoeType
from apps.table import fog, operations
from apps.table.models import Table, TableObject, TableProp
from apps.table.placement import MARGIN
from apps.table.protocol import ProtocolError
from apps.table.tests.utils import IN_MEMORY_LAYERS
from apps.table.uploads import UploadError
from apps.worlds.models import WikiPage, World


def battlemap(table, **fields):
    """A 1000 × 500 px map at 0, 0 with a 100 px grid shifted 20 px right."""
    values = {
        "kind": TableObject.KIND_MAP,
        "layer": TableObject.LAYER_MAP,
        "name": "Crypt",
        "width": 1000,
        "height": 500,
        "data": {"grid": {"enabled": True, "size": 100, "offsetX": 20, "offsetY": 0}},
    }
    return TableObject.objects.create(table=table, **{**values, **fields})


def note(table, **fields):
    values = {"kind": TableObject.KIND_NOTE, "width": 240, "height": 180}
    return TableObject.objects.create(table=table, **{**values, **fields})


class TableFixture(KnowledgeTestCase):
    """A campaign table with a battlemap, an NPC token on it and a hidden note.

    ``self.user`` is the game master; the player and an outsider have tokens.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.player = create_user("player")
        cls.player_token = AccessToken.issue(cls.player)
        cls.outsider = create_user("outsider")
        cls.outsider_token = AccessToken.issue(cls.outsider)
        cls.staff = create_user("curator", is_staff=True)
        cls.staff_token = AccessToken.issue(cls.staff)
        cls.campaign = create_campaign("Bernstedt", cls.user, players=[cls.player])
        cls.plot = create_plot("Amber road", cls.user, campaign=cls.campaign)
        pc = cls.campaign.character_set.get()
        cls.npc = Character.objects.create(
            name="Innkeeper",
            created_by=cls.user,
            plot=cls.plot,
            lineage=pc.lineage,
            pronoun=pc.pronoun,
            currency_map=pc.currency_map,
        )
        foe_type = FoeType.objects.create(name_en="Beasts")
        cls.wolf = Foe.objects.create(name_en="Wolf", name_de="Wolf", type=foe_type)
        cls.bear = Foe.objects.create(name_en="Bear", name_de="Bär", type=foe_type)
        cls.bear.extensions.add(cls.campaign.world_extension)
        cls.element = PlotElement.objects.create(
            plot=cls.plot, name="Gate", gm_notes="Guards", player_summary="Arrive"
        )
        cls.element.foes.set([cls.wolf])
        cls.cellar = Location.objects.create(
            plot=cls.element.plot, name="Cellar", description="Dark"
        )
        cls.element.locations.set([cls.cellar])
        cls.letter = Handout.objects.create(
            plot=cls.element.plot, name="Letter", description="Sealed"
        )
        cls.element.handouts.set([cls.letter])
        cls.lantern = TableProp.objects.create(
            identifier="lantern",
            name_en="Lantern",
            name_de="Laterne",
            procedural="lamp",
            light_color="#ffcc00",
            size=0.4,
        )
        cls.lantern.extensions.add(cls.campaign.world_extension)
        # Public, so the campaign, plot and table link its image prompt.
        cls.world = World.objects.create(
            name_en="Bernwelt",
            slug="bernwelt",
            extension=cls.campaign.world_extension,
            visibility=World.Visibility.PUBLIC,
        )
        cls.page = WikiPage.objects.create(
            world=cls.world, name_en="Harbour", name_de="Hafen", text_en="By the sea."
        )
        WikiPage.objects.create(world=cls.world, name_en="Empty", name_de="Leer")

        cls.table = Table.objects.create(
            campaign=cls.campaign,
            name="Ruins",
            settings={"grid_defaults": {"size": 50, "unit": "ft", "amount": 5}},
        )
        cls.map = battlemap(cls.table)
        cls.npc_token = TableObject.objects.create(
            table=cls.table,
            kind=TableObject.KIND_TOKEN,
            layer=TableObject.LAYER_TOKENS,
            character=cls.npc,
            x=220,
            y=100,
        )
        cls.trap = note(
            cls.table,
            name="Trap",
            hidden=True,
            x=-400,
            data={"text": "Pit trap here", "style": "paper"},
        )
        other = create_campaign("Elsewhere", cls.outsider)
        cls.other_object = note(Table.objects.create(campaign=other, name="Far"))

        cls.master_plot = create_plot(
            "Master road", cls.staff, extensions_from=cls.campaign
        )
        cls.master_table = Table.objects.create(plot=cls.master_plot, name="Prepared")

    def paths(self):
        table = f"/tables/{self.table.pk}"
        return [
            f"/campaigns/{self.campaign.slug}/tables/index.md",
            f"{table}.md",
            f"{table}/objects/index.md",
            f"{table}/objects/{self.trap.pk}.md",
            f"{table}/objects/{self.npc_token.pk}.md",
            f"{table}/sources.md",
        ]

    def read(self, path, token=None):
        return self.call("read", path=path, token=token)


class TablePermissionTest(TableFixture):
    def test_the_game_master_reads_every_table_document(self):
        for path in self.paths():
            with self.subTest(path=path):
                self.assertEqual(self.mirror(path).status_code, 200)

    def test_players_and_viewers_get_403_and_never_a_hidden_object(self):
        for token in (self.player_token, self.outsider_token):
            for path in self.paths():
                with self.subTest(path=path):
                    response = self.mirror(path, token=token)
                    self.assertEqual(response.status_code, 403)
                    self.assertNotIn(b"Pit trap", response.content)
                    text = self.call("read", path=path, token=token, expect_error=True)
                    self.assertNotIn("Trap", text)

        # The campaign and the plot link their tables for the game master only.
        tables = f"/campaigns/{self.campaign.slug}/tables/index.md"
        for path in (
            f"/campaigns/{self.campaign.slug}.md",
            f"/plots/{self.plot.pk}.md",
        ):
            with self.subTest(path=path):
                doc = self.read(path)
                self.assertEqual(read_frontmatter(doc)["tables"], tables)
                # The body says where they are and what they hold, dice too.
                self.assertIn(f"## Virtual tables\n\n{tables_line(tables)}", doc)
                player_doc = self.read(path, self.player_token)
                self.assertNotIn("tables", read_frontmatter(player_doc))
                self.assertNotIn("Virtual tables", player_doc)
        master_doc = self.read(f"/plots/{self.master_plot.pk}.md", self.staff_token)
        master_tables = f"/plots/{self.master_plot.pk}/tables/index.md"
        self.assertEqual(read_frontmatter(master_doc)["tables"], master_tables)
        self.assertIn(tables_line(master_tables), master_doc)
        self.assertIn("and dice (values the group tracks", tables_line(tables))

    def test_unknown_tables_and_objects_of_other_tables_are_404(self):
        self.assertEqual(self.mirror("/tables/999999.md").status_code, 404)
        path = f"/tables/{self.table.pk}/objects/{self.other_object.pk}.md"
        self.assertEqual(self.mirror(path).status_code, 404)
        # So are the tables of a participants-only campaign for outsiders.
        Campaign.objects.filter(pk=self.campaign.pk).update(
            visibility=Campaign.Visibility.PARTICIPANTS
        )
        for path in self.paths()[1:]:
            with self.subTest(path=path):
                response = self.mirror(path, token=self.outsider_token)
                self.assertEqual(response.status_code, 404)

    def test_staff_read_master_plot_tables_and_no_one_else(self):
        listing = f"/plots/{self.master_plot.pk}/tables/index.md"
        text = self.read(listing, self.staff_token)
        self.assertIn(f"[Prepared](/tables/{self.master_table.pk}.md)", text)
        doc = self.read(f"/tables/{self.master_table.pk}.md", self.staff_token)
        values = read_frontmatter(doc)
        self.assertTrue(values["master"])
        self.assertEqual(values["plot"], f"/plots/{self.master_plot.pk}.md")
        self.assertNotIn("player_permissions", values)

        self.assertEqual(self.mirror(listing).status_code, 403)
        # A master plot's table is no one's but staff's (Table.role_for), published
        # or a draft: 404.
        path = f"/tables/{self.master_table.pk}.md"
        for draft in (False, True):
            with self.subTest(draft=draft):
                Plot.objects.filter(pk=self.master_plot.pk).update(is_homebrew=draft)
                response = self.mirror(path)
                self.assertEqual(response.status_code, 404)
                self.assertNotIn("Prepared", response.content.decode())

    def test_a_campaign_plot_has_no_table_list_of_its_own(self):
        response = self.mirror(f"/plots/{self.plot.pk}/tables/index.md")
        self.assertEqual(response.status_code, 404)

    def test_the_object_list_refuses_writes_without_creators(self):
        with patch.dict(CREATORS, clear=True):
            index_path = f"/tables/{self.table.pk}/objects/index.md"
            self.assertIn(
                "No kind of object can be created here yet.", self.read(index_path)
            )
            text = self.call(
                "write", path=index_path, fields={"kind": "note"}, expect_error=True
            )
        self.assertIn("No kind of object can be created here yet.", text)


class TableContentTest(TableFixture):
    def test_the_table_shows_settings_grid_objects_and_start_view(self):
        text = self.read(f"/tables/{self.table.pk}.md")
        values = read_frontmatter(text)

        self.assertEqual(values["type"], "table")
        self.assertEqual(values["campaign"], f"/campaigns/{self.campaign.slug}.md")
        self.assertEqual(values["objects"], f"/tables/{self.table.pk}/objects/index.md")
        self.assertEqual(values["sources"], f"/tables/{self.table.pk}/sources.md")
        self.assertEqual(values["grid_defaults"]["size"], 50)
        self.assertFalse(values["master"])
        self.assertIn("player_permissions", values)
        self.assertIn("* Start view: none", text)
        self.assertIn("50 px = 5 ft", text)

        layers = [text.index(f"### {layer}") for layer in ("Map", "Objects", "Tokens")]
        self.assertEqual(layers, sorted(layers))
        # The token's corner lies 200 px right of the map grid's offset.
        self.assertIn(
            "token, npc Innkeeper, cell 4,2 (x 220, y 100), 100×100 px, "
            "on map Crypt cell 2,1",
            text,
        )
        self.assertIn("cell -8,0 (x -400, y 0), 240×180 px, hidden", text)

        # A note's text is its body, not part of its data.
        note = self.read(f"/tables/{self.table.pk}/objects/{self.trap.pk}.md")
        self.assertEqual(read_frontmatter(note)["data"], {"style": "paper"})
        self.assertTrue(note.endswith("# Trap\n\nPit trap here\n"))

        Table.objects.filter(pk=self.table.pk).update(
            start_view={"x": 120, "y": -10, "scale": 1.5}
        )
        text = self.read(f"/tables/{self.table.pk}.md")
        self.assertIn("* Start view: centre cell 2,-1 (x 120, y -10), zoom 1.5", text)

    def test_a_map_without_snapping_says_so_in_its_summary(self):
        values = read_frontmatter(
            self.read(f"/tables/{self.table.pk}/objects/{self.map.pk}.md")
        )
        self.assertEqual(
            values["grid"],
            {"size": 100, "offset": [20, 0], "unit": "m", "amount": 1, "snap": True},
        )
        self.assertNotIn("map", values)
        line = "map, cell 0,0 (x 0, y 0), 1000×500 px, grid 100 px = 1 m"
        grid = {"enabled": True, "size": 100, "offsetX": 20, "offsetY": 0}
        for snap, description in (
            (None, line),
            (True, line),
            (False, f"{line}, no snap"),
        ):
            with self.subTest(snap=snap):
                data = {"grid": grid if snap is None else {**grid, "snap": snap}}
                TableObject.objects.filter(pk=self.map.pk).update(data=data)
                values = read_frontmatter(
                    self.read(f"/tables/{self.table.pk}/objects/{self.map.pk}.md")
                )
                self.assertEqual(values["description"], description)
                self.assertIs(values["grid"]["snap"], snap is not False)
                self.assertIn(
                    f"[Crypt](/tables/{self.table.pk}/objects/{self.map.pk}.md) - "
                    f"{description}\n",
                    self.read(f"/tables/{self.table.pk}.md"),
                )

    def test_a_map_shows_its_fog_of_war(self):
        path = f"/tables/{self.table.pk}/objects/{self.map.pk}.md"
        line = "map, cell 0,0 (x 0, y 0), 1000×500 px, grid 100 px = 1 m"
        self.assertNotIn("fog", read_frontmatter(self.read(path)))

        battle = TableObject.objects.get(pk=self.map.pk)
        battle.data = {
            **battle.data,
            "fog": {"enabled": True, "style": "clouds", "range": 9},
        }
        mask = fog.Mask.of(battle)
        mask.reveal(battle, (250, 250), (250, 250), 150)
        battle.fog_explored = mask.encode()
        battle.save()
        share = round(mask.bits.bit_count() * 100 / (mask.cols * mask.rows))
        values = read_frontmatter(self.read(path))

        self.assertEqual(
            values["description"],
            f"{line}, fog of war on, clouds, 9 m, {share} % explored",
        )
        self.assertEqual(
            values["fog"],
            {
                "enabled": True,
                "active": True,
                "style": "clouds",
                "range": 9,
                "unit": "m",
                "explored": share,
            },
        )
        self.assertIn(
            f"{line}, fog of war on, clouds", self.read(f"/tables/{self.table.pk}.md")
        )

        battle.data["fog"] = {"enabled": False}
        battle.save()
        self.assertEqual(
            read_frontmatter(self.read(path))["description"], f"{line}, fog of war off"
        )
        battle.data = {"fog": {"enabled": True}}
        battle.fog_explored = b""
        battle.save()
        self.assertEqual(
            read_frontmatter(self.read(path))["description"],
            "map, cell 0,0 (x 0, y 0), 1000×500 px, fog of war on (hiding nothing "
            "without the grid), plain, 6 m, 0 % explored",
        )

    def test_objects_in_unexplored_fog_say_so(self):
        path = f"/tables/{self.table.pk}/objects/{self.npc_token.pk}.md"
        values = read_frontmatter(self.read(path))
        self.assertIs(values["fogged"], False)
        self.assertEqual((values["type"], values["kind"]), ("table object", "token"))
        self.assertEqual(values["cell"], [4, 2])
        self.assertEqual(
            values["map"],
            {
                "object": f"/tables/{self.table.pk}/objects/{self.map.pk}.md",
                "cell": [2, 1],
            },
        )
        self.assertEqual((values["x"], values["y"], values["width"]), (220, 100, 100))
        self.assertEqual(
            values["source"], {"kind": "npc", "id": self.npc.pk, "name": "Innkeeper"}
        )
        self.assertFalse(values["hidden"])
        TableObject.objects.filter(pk=self.map.pk).update(
            data={**self.map.data, "fog": {"enabled": True}}
        )
        fog.refresh_fogged(self.table)

        values = read_frontmatter(self.read(path))
        self.assertIs(values["fogged"], True)
        self.assertTrue(values["description"].endswith(", fogged"))


class PositionTest(TestCase):
    def test_parse_position_accepts_the_documented_shapes_only(self):
        self.assertEqual(parse_position(None), AUTO)
        self.assertEqual(parse_position("auto"), AUTO)
        self.assertEqual(parse_position({"x": 1, "y": -2.5}), {"x": 1.0, "y": -2.5})
        self.assertEqual(parse_position({"col": 3, "row": -1}), {"col": 3, "row": -1})
        map_id = "6f1c2c3e-8d6f-4d0b-9a77-3f6c0c4e2b11"
        parsed = parse_position({"on": map_id, "col": 0, "row": 2})
        self.assertEqual(str(parsed["on"]), map_id)
        self.assertEqual(str(parse_position({"near": map_id})["near"]), map_id)
        for value in (
            "here",
            {"x": 1},
            {"x": 1, "y": 2, "col": 3},
            {"x": True, "y": 2},
            {"x": "1", "y": 2},
            {"x": 2_000_000, "y": 0},
            {"x": float("nan"), "y": 0},
            {"col": 1.5, "row": 0},
            {"near": "not-an-id"},
            {"near": 5},
            [1, 2],
        ):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                parse_position(value)

    def test_boxes_are_placed_and_stay_in_the_coordinate_range(self):
        self.assertEqual(
            cell_box(50, 2, -1, 100, 40),
            {"x": 100, "y": -50, "width": 100, "height": 40, "rotation": 0},
        )
        with self.assertRaises(ValidationError):
            cell_box(1000, 1000, 0, 100, 100)

        # Auto prefers the start view, then the content, then the origin.
        view = {"x": 500, "y": 300, "scale": 1}
        box, free = table_box(AUTO, 100, 60, grid_size=64, view=view)
        self.assertTrue(free)
        self.assertEqual((box["x"], box["y"]), (450, 270))
        box, _free = table_box(AUTO, 100, 60, grid_size=64, boxes=[(0, 0, 200, 100)])
        self.assertEqual((box["x"], box["y"]), (50, 20))
        box, _free = table_box(AUTO, 100, 60, grid_size=64)
        self.assertEqual((box["x"], box["y"]), (-50, -30))

        # Near starts right of the object; explicit positions are exact.
        other = TableObject(x=10, y=20, width=100, height=50)
        box, free = table_box({"near": other.pk}, 40, 40, grid_size=64, near=other)
        self.assertTrue(free)
        self.assertEqual((box["x"], box["y"]), (110 + MARGIN, 20))
        box, free = table_box({"x": 5, "y": 6}, 40, 40, grid_size=64)
        self.assertFalse(free)
        self.assertEqual((box["x"], box["y"]), (5, 6))
        box, free = table_box({"col": 1, "row": 2}, 40, 40, grid_size=64)
        self.assertFalse(free)
        self.assertEqual((box["x"], box["y"]), (64, 128))

    def test_map_cells_count_from_the_grid_offset_turn_and_need_a_grid(self):
        crypt = TableObject(
            x=10,
            y=20,
            width=1000,
            height=500,
            data={"grid": {"size": 100, "offsetX": 20, "offsetY": 130}},
        )
        # Offsets are folded into one cell: 130 counts as 30.
        self.assertEqual(
            map_cell_box(crypt, 2, 1, 100, 100),
            {"x": 230, "y": 150, "width": 100, "height": 100, "rotation": 0},
        )
        turned = TableObject(
            x=0, y=0, width=200, height=100, rotation=90, data={"grid": {"size": 50}}
        )
        # The map turns around its centre (100, 50); local cell 0,0's centre
        # (25, 25) lands at (125, -25).
        self.assertEqual(
            map_cell_box(turned, 0, 0, 50, 50),
            {"x": 100, "y": -50, "width": 50, "height": 50, "rotation": 90},
        )

        plain = TableObject(width=200, height=100, data={})
        with self.assertRaisesMessage(ValidationError, "no grid"):
            map_cell_box(plain, 0, 0, 50, 50)
        gridded = TableObject(width=200, height=100, data={"grid": {"size": 50}})
        for col, row in ((4, 0), (0, 2), (-1, 0)):
            with self.subTest(col=col, row=row):
                with self.assertRaisesMessage(ValidationError, "col 0..3, row 0..1"):
                    map_cell_box(gridded, col, row, 50, 50)


class Marker(Creator):
    kind = "marker"
    description = "A test marker."
    fields = {
        "color": "Its colour.",
        "side": "Its side in px.",
        "fail": "protocol or upload: raise that error.",
    }
    required = ("color",)

    def size(self, table, fields, position):
        side = fields.get("side", 40)
        return side, side

    def create(self, table, user, fields, values):
        if fields.get("fail") == "protocol":
            raise ProtocolError("unknown prop")
        if fields.get("fail") == "upload":
            raise UploadError("The file is too large.")
        return TableObject.objects.create(
            table=table,
            kind=TableObject.KIND_NOTE,
            created_by=user,
            data={"color": fields["color"]},
            **values,
        )


class Pin(Creator):
    """A token that takes the cell size of the map under its position."""

    kind = "pin"
    layer = TableObject.LAYER_TOKENS

    def size(self, table, fields, position):
        side = grid_under(table, position) or 30
        return side, side

    def create(self, table, user, fields, values):
        return operations.create_object(table, user, "token", centred(values))


class CreatorRegistryTest(TableFixture):
    def setUp(self):
        super().setUp()
        patcher = patch.dict(CREATORS, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        register(Marker)
        register(Pin)
        self.index_path = f"/tables/{self.table.pk}/objects/index.md"

    def write(self, token=None, expect_error=False, **fields):
        return self.call(
            "write",
            path=self.index_path,
            fields=fields,
            token=token,
            expect_error=expect_error,
        )

    def test_writing_creates_the_object_and_bad_fields_are_refused(self):
        for fields, message in (
            ({"color": "red"}, "kind: one of marker, pin"),
            ({"kind": "dragon", "color": "red"}, "kind: one of marker, pin"),
            ({"kind": "marker"}, "color: required for a marker"),
            ({"kind": "marker", "color": "red", "size": 3}, "unknown field 'size'"),
            ({"kind": "marker", "color": "red", "hidden": "yes"}, "hidden: expected"),
            ({"kind": "marker", "color": "red", "name": 5}, "name: expected a string"),
            ({"kind": "marker", "color": "red", "name": "x" * 121}, "at most 120"),
            ({"kind": "marker", "color": "red", "layer": "sky"}, "layer: one of"),
            ({"kind": "marker", "color": "red", "position": "left"}, "position:"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(expect_error=True, **fields))
        # Errors of the table code become validation errors, not internal ones.
        for fail, message in (
            ("protocol", "unknown prop"),
            ("upload", "The file is too large."),
        ):
            with self.subTest(fail=fail):
                text = self.write(
                    expect_error=True, kind="marker", color="red", fail=fail
                )
                self.assertIn(message, text)
                self.assertNotIn("internal", text.lower())
        self.assertEqual(self.table.tableobject_set.count(), 3)

        path = self.write(
            kind="marker",
            color="red",
            side=30,
            name=" Exit ",
            hidden=True,
            position={"col": 2, "row": 3},
        )
        obj = self.table.tableobject_set.get(name="Exit")
        self.assertEqual(path, f"Saved /tables/{self.table.pk}/objects/{obj.pk}.md")
        self.assertEqual((obj.x, obj.y, obj.width, obj.height), (100, 150, 30, 30))
        self.assertTrue(obj.hidden)
        self.assertFalse(obj.locked)
        self.assertEqual(obj.layer, TableObject.LAYER_OBJECTS)
        self.assertEqual(obj.data, {"color": "red"})
        self.write(
            kind="marker",
            color="blue",
            layer="tokens",
            position={"on": str(self.map.pk), "col": 0, "row": 0},
        )
        obj = self.table.tableobject_set.get(data__color="blue")
        self.assertEqual((obj.x, obj.y, obj.layer), (20, 0, "tokens"))

    @override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
    def test_a_token_takes_the_grid_under_its_position_and_keeps_its_box(self):
        on_map = {"on": str(self.map.pk), "col": 3, "row": 1}
        over_map = {"x": 500, "y": 300}
        for position, box in (
            (on_map, (320, 100, 100)),
            (over_map, (500, 300, 100)),
            ({"col": -10, "row": 0}, (-500, 0, 30)),
        ):
            with self.subTest(position=position):
                path = self.write(kind="pin", position=position)
                obj = self.table.tableobject_set.get(pk=path.rsplit("/", 1)[1][:-3])
                self.assertEqual((obj.x, obj.y, obj.width), box)
                self.assertEqual((obj.kind, obj.layer), ("token", "tokens"))
        self.assertIsNone(grid_under(self.table, AUTO))
        self.assertIsNone(grid_under(self.table, {"near": self.map.pk}))


class TablePromptNamesTest(TableFixture):
    """Every path, tool, field and kind the table texts name exists."""

    def texts(self):
        prompt = PROMPTS["table"]
        return [
            INSTRUCTIONS,
            prompt.notes,
            prompt.task(scope=f"/campaigns/{self.campaign.slug}", goal=""),
            prompt.task(scope=f"/plots/{self.master_plot.pk}", goal=""),
            plot_prompt(self.plot, self.user),
        ]

    def test_every_path_tool_field_and_kind_named_exists(self):
        tools = {tool["name"] for tool in self.rpc("tools/list")["result"]["tools"]}
        placeholders = {
            "<id>": "1",
            "<slug>": "x",
            "<uuid>": "6f1c2c3e-8d6f-4d0b-9a77-3f6c0c4e2b11",
            "<relation>": "templates",
        }
        for text in self.texts():
            for name in re.findall(r"\b([a-z_]+)\(", text):
                with self.subTest(name=name):
                    self.assertIn(name, tools)
            for found in re.findall(r"/[\w<>/.-]+\.md", text):
                path = found
                for placeholder, value in placeholders.items():
                    path = path.replace(placeholder, value)
                with self.subTest(path=found):
                    resolve(path, urlconf=PATHS_URLCONF)

        table = read_frontmatter(self.read(f"/tables/{self.table.pk}.md"))
        names = {*COMMON_FIELDS, *CREATORS, *table_creators.LAYERS}
        names |= {"auto", "near", "on", "col", "row", "x", "y"}
        names |= set(table["fields"])
        for creator in CREATORS.values():
            names |= set(creator.fields)
        # A battlemap's object document and the keys of its data.fog.
        names |= {*object_fields(TableObject.KIND_MAP), *FOG_KEYS}
        names |= set(object_fields(TableObject.KIND_NOTE))
        names |= set(object_fields(TableObject.KIND_DIE))
        # A value of plot_item's show, checked below.
        names.add("gm_notes")
        for path in (
            f"/campaigns/{self.campaign.slug}.md",
            f"/plots/{self.plot.pk}.md",
        ):
            names |= set(read_frontmatter(self.read(path)))
        prompt = PROMPTS["table"]
        text = prompt.notes + prompt.task(scope="/campaigns/x", goal="")
        quoted = set(re.findall(r'"([a-z_]+)"', text))
        self.assertIn("start_view", quoted)
        for name in quoted:
            with self.subTest(name=name):
                self.assertIn(name, names)
        for kind in re.findall(r'"kind": "([a-z_]+)"', text):
            with self.subTest(kind=kind):
                self.assertIn(kind, CREATORS)
        # The fields the notes name belong to their kinds.
        self.assertIn("gm_notes", CREATORS["plot_item"].fields["show"])
        self.assertIn("source", CREATORS["token"].fields)
        self.assertIn("columns", CREATORS["map"].fields)
        self.assertIn("grid", CREATORS["map"].fields)
        self.assertIn("start_view", table["fields"])
