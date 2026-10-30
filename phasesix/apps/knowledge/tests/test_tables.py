import re
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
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
    get_table_object,
    register,
)
from apps.knowledge.kinds.table_placement import (
    AUTO,
    cell_box,
    grid_under,
    map_cell_box,
    parse_position,
    place,
    table_box,
)
from apps.knowledge.kinds.tables import FOG_KEYS, object_fields
from apps.knowledge.models import AccessToken
from apps.knowledge.prompts import INSTRUCTIONS, PROMPTS, plot_prompt
from apps.knowledge.tests.utils import (
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
)
from apps.plots.models import Handout, Location, PlotElement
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
        cls.cellar = Location.objects.create(name="Cellar", description="Dark")
        cls.element.locations.set([cls.cellar])
        cls.letter = Handout.objects.create(name="Letter", description="Sealed")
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
        cls.world = World.objects.create(
            name_en="Bernwelt", slug="bernwelt", extension=cls.campaign.world_extension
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

    def test_outsiders_of_a_participants_only_campaign_get_404(self):
        Campaign.objects.filter(pk=self.campaign.pk).update(
            visibility=Campaign.Visibility.PARTICIPANTS
        )
        for path in self.paths()[1:]:
            with self.subTest(path=path):
                response = self.mirror(path, token=self.outsider_token)
                self.assertEqual(response.status_code, 404)

    def test_unknown_tables_and_objects_of_other_tables_are_404(self):
        self.assertEqual(self.mirror("/tables/999999.md").status_code, 404)
        path = f"/tables/{self.table.pk}/objects/{self.other_object.pk}.md"
        self.assertEqual(self.mirror(path).status_code, 404)

    def test_the_campaign_links_its_tables_for_the_game_master_only(self):
        path = f"/campaigns/{self.campaign.slug}.md"
        values = read_frontmatter(self.read(path))
        self.assertEqual(
            values["tables"], f"/campaigns/{self.campaign.slug}/tables/index.md"
        )
        self.assertNotIn("tables", read_frontmatter(self.read(path, self.player_token)))

    def test_a_plot_links_the_tables_for_its_game_master(self):
        values = read_frontmatter(self.read(f"/plots/{self.plot.pk}.md"))
        self.assertEqual(
            values["tables"], f"/campaigns/{self.campaign.slug}/tables/index.md"
        )
        player_view = self.read(f"/plots/{self.plot.pk}.md", self.player_token)
        self.assertNotIn("tables", read_frontmatter(player_view))
        master = read_frontmatter(
            self.read(f"/plots/{self.master_plot.pk}.md", self.staff_token)
        )
        self.assertEqual(
            master["tables"], f"/plots/{self.master_plot.pk}/tables/index.md"
        )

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
        path = f"/tables/{self.master_table.pk}.md"
        self.assertEqual(self.mirror(path).status_code, 404)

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
    def test_the_campaign_lists_its_tables(self):
        text = self.read(f"/campaigns/{self.campaign.slug}/tables/index.md")
        self.assertIn(f"* [Ruins](/tables/{self.table.pk}.md) - 3 objects", text)

    def test_the_table_shows_settings_grid_and_objects_by_layer(self):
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
        self.assertIn("* Cloth pattern: off", text)
        self.assertIn("50 px cells", text)
        self.assertIn("50 px = 5 ft", text)

        layers = [text.index(f"### {layer}") for layer in ("Map", "Objects", "Tokens")]
        self.assertEqual(layers, sorted(layers))
        self.assertIn(
            f"[Crypt](/tables/{self.table.pk}/objects/{self.map.pk}.md) - map, "
            "cell 0,0 (x 0, y 0), 1000×500 px, grid 100 px = 1 m",
            text,
        )
        # The token's corner lies 200 px right of the map grid's offset.
        self.assertIn(
            "token, npc Innkeeper, cell 4,2 (x 220, y 100), 100×100 px, "
            "on map Crypt cell 2,1",
            text,
        )
        self.assertIn("[Trap]", text)
        self.assertIn("cell -8,0 (x -400, y 0), 240×180 px, hidden", text)

    def test_the_start_view_reads_as_a_cell_and_zoom(self):
        Table.objects.filter(pk=self.table.pk).update(
            start_view={"x": 120, "y": -10, "scale": 1.5}
        )
        text = self.read(f"/tables/{self.table.pk}.md")
        self.assertIn("* Start view: centre cell 2,-1 (x 120, y -10), zoom 1.5", text)

    def test_the_object_list_groups_by_kind(self):
        text = self.read(f"/tables/{self.table.pk}/objects/index.md")
        self.assertIn(f"/tables/{self.table.pk}/sources.md", text)
        self.assertIn("## Maps\n\n* [Crypt]", text)
        self.assertIn("## Tokens\n\n* [Unnamed token]", text)
        self.assertIn("## Notes\n\n* [Trap]", text)
        self.assertIn("## Paths\n\nNothing here yet.", text)

    def test_an_object_shows_its_box_source_and_map_cell(self):
        text = self.read(f"/tables/{self.table.pk}/objects/{self.npc_token.pk}.md")
        values = read_frontmatter(text)

        self.assertEqual(values["type"], "table object")
        self.assertEqual(values["kind"], "token")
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
        self.assertEqual(values["table"], f"/tables/{self.table.pk}.md")

    def test_a_map_shows_its_grid(self):
        values = read_frontmatter(
            self.read(f"/tables/{self.table.pk}/objects/{self.map.pk}.md")
        )
        self.assertEqual(
            values["grid"],
            {"size": 100, "offset": [20, 0], "unit": "m", "amount": 1, "snap": True},
        )
        self.assertNotIn("map", values)

    def test_a_map_without_snapping_says_so_in_its_summary(self):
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
        self.assertIs(read_frontmatter(self.read(path))["fogged"], False)
        TableObject.objects.filter(pk=self.map.pk).update(
            data={**self.map.data, "fog": {"enabled": True}}
        )
        fog.refresh_fogged(self.table)

        values = read_frontmatter(self.read(path))
        self.assertIs(values["fogged"], True)
        self.assertTrue(values["description"].endswith(", fogged"))

    def test_a_note_has_its_text_as_body(self):
        text = self.read(f"/tables/{self.table.pk}/objects/{self.trap.pk}.md")
        values = read_frontmatter(text)
        self.assertTrue(values["hidden"])
        self.assertEqual(values["data"], {"style": "paper"})
        self.assertTrue(text.endswith("# Trap\n\nPit trap here\n"))

    def test_sources_list_everything_to_add_with_ids(self):
        text = self.read(f"/tables/{self.table.pk}/sources.md")
        values = read_frontmatter(text)
        self.assertEqual(values["type"], "table sources")

        pc = self.campaign.character_set.get()
        self.assertIn(f"* {pc.name} - character {pc.pk}", text)
        self.assertIn(f"* Innkeeper - npc {self.npc.pk}", text)
        self.assertIn(f"* Wolf - plot_foe {self.wolf.pk}", text)
        self.assertIn(f"* Bear - world_foe {self.bear.pk}, Beasts", text)
        self.assertNotIn(f"world_foe {self.wolf.pk}", text)
        self.assertIn("* Lantern - prop `lantern`, 0.4 m, gives light", text)
        self.assertIn(
            f"* element {self.element.pk} Gate: gm_notes, player_summary", text
        )
        self.assertIn(f"  * location {self.cellar.pk} Cellar: text", text)
        self.assertIn(f"  * handout {self.letter.pk} Letter: text", text)
        self.assertIn(
            f"* [Harbour](/worlds/bernwelt/wiki/{self.page.slug}.md) - "
            f"wiki {self.page.pk}: text",
            text,
        )
        self.assertNotIn("Empty", text)

    def test_master_plot_sources_have_no_player_characters(self):
        text = self.read(f"/tables/{self.master_table.pk}/sources.md", self.staff_token)
        pc = self.campaign.character_set.get()
        self.assertNotIn(pc.name, text)
        self.assertIn("### Player characters (`character`)\n\nNone.", text)


class PositionTest(TestCase):
    def test_parse_position_accepts_the_documented_shapes(self):
        self.assertEqual(parse_position(None), AUTO)
        self.assertEqual(parse_position("auto"), AUTO)
        self.assertEqual(parse_position({"x": 1, "y": -2.5}), {"x": 1.0, "y": -2.5})
        self.assertEqual(parse_position({"col": 3, "row": -1}), {"col": 3, "row": -1})
        map_id = "6f1c2c3e-8d6f-4d0b-9a77-3f6c0c4e2b11"
        parsed = parse_position({"on": map_id, "col": 0, "row": 2})
        self.assertEqual(str(parsed["on"]), map_id)
        self.assertEqual(str(parse_position({"near": map_id})["near"]), map_id)

    def test_parse_position_rejects_other_values(self):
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

    def test_a_cell_box_starts_at_the_cell_corner(self):
        self.assertEqual(
            cell_box(50, 2, -1, 100, 40),
            {"x": 100, "y": -50, "width": 100, "height": 40, "rotation": 0},
        )

    def test_a_box_must_stay_in_the_coordinate_range(self):
        with self.assertRaises(ValidationError):
            cell_box(1000, 1000, 0, 100, 100)

    def test_a_map_cell_counts_from_the_grid_offset(self):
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

    def test_a_map_cell_turns_with_the_map(self):
        crypt = TableObject(
            x=0, y=0, width=200, height=100, rotation=90, data={"grid": {"size": 50}}
        )
        # The map turns around its centre (100, 50); local cell 0,0's centre
        # (25, 25) lands at (125, -25).
        self.assertEqual(
            map_cell_box(crypt, 0, 0, 50, 50),
            {"x": 100, "y": -50, "width": 50, "height": 50, "rotation": 90},
        )

    def test_a_map_cell_needs_a_grid_and_must_lie_on_the_map(self):
        plain = TableObject(width=200, height=100, data={})
        with self.assertRaisesMessage(ValidationError, "no grid"):
            map_cell_box(plain, 0, 0, 50, 50)
        gridded = TableObject(width=200, height=100, data={"grid": {"size": 50}})
        for col, row in ((4, 0), (0, 2), (-1, 0)):
            with self.subTest(col=col, row=row):
                with self.assertRaisesMessage(ValidationError, "col 0..3, row 0..1"):
                    map_cell_box(gridded, col, row, 50, 50)

    def test_auto_prefers_the_start_view_then_the_content_then_the_origin(self):
        view = {"x": 500, "y": 300, "scale": 1}
        box, free = table_box(AUTO, 100, 60, grid_size=64, view=view)
        self.assertTrue(free)
        self.assertEqual((box["x"], box["y"]), (450, 270))
        box, _free = table_box(AUTO, 100, 60, grid_size=64, boxes=[(0, 0, 200, 100)])
        self.assertEqual((box["x"], box["y"]), (50, 20))
        box, _free = table_box(AUTO, 100, 60, grid_size=64)
        self.assertEqual((box["x"], box["y"]), (-50, -30))

    def test_near_starts_right_of_the_object(self):
        other = TableObject(x=10, y=20, width=100, height=50)
        box, free = table_box({"near": other.pk}, 40, 40, grid_size=64, near=other)
        self.assertTrue(free)
        self.assertEqual((box["x"], box["y"]), (110 + MARGIN, 20))

    def test_explicit_positions_are_exact(self):
        box, free = table_box({"x": 5, "y": 6}, 40, 40, grid_size=64)
        self.assertFalse(free)
        self.assertEqual((box["x"], box["y"]), (5, 6))
        box, free = table_box({"col": 1, "row": 2}, 40, 40, grid_size=64)
        self.assertFalse(free)
        self.assertEqual((box["x"], box["y"]), (64, 128))


class PlaceTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        gm = create_user("gm")
        campaign = create_campaign("Placing", gm)
        cls.table = Table.objects.create(campaign=campaign, name="Board")
        cls.map = battlemap(cls.table)

    def place(self, position, width=50, height=50):
        with transaction.atomic():
            return place(self.table, parse_position(position), width, height)

    def overlaps(self, box, obj):
        return (
            box["x"] < obj.x + obj.width
            and obj.x < box["x"] + box["width"]
            and box["y"] < obj.y + obj.height
            and obj.y < box["y"] + box["height"]
        )

    def test_auto_finds_a_free_spot(self):
        box = self.place("auto")
        self.assertFalse(self.overlaps(box, self.map))

    def test_near_keeps_clear_of_the_object(self):
        box = self.place({"near": str(self.map.pk)})
        self.assertEqual((box["x"], box["y"]), (1000 + MARGIN, 0))

    def test_on_a_map_takes_its_cell(self):
        box = self.place({"on": str(self.map.pk), "col": 1, "row": 2})
        self.assertEqual((box["x"], box["y"]), (120, 200))

    def test_on_needs_a_map_of_this_table(self):
        token = note(self.table, layer=TableObject.LAYER_TOKENS)
        with self.assertRaisesMessage(ValidationError, "not on the map layer"):
            self.place({"on": str(token.pk), "col": 0, "row": 0})
        other = create_campaign("Other", create_user("other-gm"))
        foreign = battlemap(Table.objects.create(campaign=other, name="Far"))
        for position in (
            {"on": str(foreign.pk), "col": 0, "row": 0},
            {"near": str(foreign.pk)},
        ):
            with self.subTest(position=position):
                with self.assertRaisesMessage(ValidationError, "no object"):
                    self.place(position)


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

    def test_the_object_list_documents_the_creators(self):
        text = self.read(self.index_path)
        self.assertIn("Write to this list to create an object.", text)
        self.assertIn("* `position`: Where the object goes", text)
        self.assertIn("### marker\n\nA test marker.", text)
        self.assertIn("* `color` (required): Its colour.", text)
        self.assertIn("* `side`: Its side in px.", text)

    def test_writing_creates_the_object_at_its_position(self):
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

    def test_writing_places_on_a_map_cell(self):
        self.write(
            kind="marker",
            color="blue",
            layer="tokens",
            position={"on": str(self.map.pk), "col": 0, "row": 0},
        )
        obj = self.table.tableobject_set.get(data__color="blue")
        self.assertEqual((obj.x, obj.y, obj.layer), (20, 0, "tokens"))

    def test_bad_fields_are_refused(self):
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
        self.assertEqual(self.table.tableobject_set.count(), 3)

    def test_players_cannot_create(self):
        response = self.write(
            token=self.player_token, expect_error=True, kind="marker", color="red"
        )
        self.assertNotIn("Saved", response)
        self.assertEqual(self.table.tableobject_set.count(), 3)

    def test_creators_register_by_kind(self):
        self.assertIs(type(table_creators.CREATORS["marker"]), Marker)
        self.assertEqual([c.kind for c in table_creators.creators()], ["marker", "pin"])

    def test_table_errors_of_a_creator_become_validation_errors(self):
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

    def test_grid_under_names_the_grid_of_the_position(self):
        self.assertIsNone(grid_under(self.table, AUTO))
        self.assertIsNone(grid_under(self.table, {"near": self.map.pk}))
        self.assertEqual(
            grid_under(self.table, {"on": self.map.pk, "col": 0, "row": 0}), 100
        )
        self.assertEqual(grid_under(self.table, {"x": 10.0, "y": 10.0}), 100)
        self.assertIsNone(grid_under(self.table, {"x": -10.0, "y": 10.0}))

    def test_get_table_object_is_404_for_unknown_and_foreign_objects(self):
        self.assertEqual(get_table_object(self.table, str(self.trap.pk)), self.trap)
        for object_id in ("nonsense", self.other_object.pk):
            with self.subTest(object_id=object_id), self.assertRaises(Http404):
                get_table_object(self.table, object_id)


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

    def test_every_document_path_resolves(self):
        placeholders = {
            "<id>": "1",
            "<slug>": "x",
            "<uuid>": "6f1c2c3e-8d6f-4d0b-9a77-3f6c0c4e2b11",
            "<relation>": "templates",
        }
        for text in self.texts():
            for found in re.findall(r"/[\w<>/.-]+\.md", text):
                path = found
                for placeholder, value in placeholders.items():
                    path = path.replace(placeholder, value)
                with self.subTest(path=found):
                    resolve(path, urlconf=PATHS_URLCONF)

    def test_every_tool_called_exists(self):
        tools = {tool["name"] for tool in self.rpc("tools/list")["result"]["tools"]}
        for text in self.texts():
            for name in re.findall(r"\b([a-z_]+)\(", text):
                with self.subTest(name=name):
                    self.assertIn(name, tools)

    def test_every_quoted_name_of_the_table_notes_exists(self):
        table = read_frontmatter(self.read(f"/tables/{self.table.pk}.md"))
        names = {*COMMON_FIELDS, *CREATORS, *table_creators.LAYERS}
        names |= {"auto", "near", "on", "col", "row", "x", "y"}
        names |= set(table["fields"])
        for creator in CREATORS.values():
            names |= set(creator.fields)
        # A battlemap's object document and the keys of its data.fog.
        names |= {*object_fields(TableObject.KIND_MAP), *FOG_KEYS}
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

    def test_the_named_fields_belong_to_their_kinds(self):
        self.assertIn("gm_notes", CREATORS["plot_item"].fields["show"])
        self.assertIn("source", CREATORS["token"].fields)
        self.assertIn("columns", CREATORS["map"].fields)
        self.assertIn("grid", CREATORS["map"].fields)
        start_view = read_frontmatter(self.read(f"/tables/{self.table.pk}.md"))
        self.assertIn("start_view", start_view["fields"])
