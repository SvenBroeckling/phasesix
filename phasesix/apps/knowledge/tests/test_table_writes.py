from unittest.mock import patch

from apps.knowledge.docs import read_frontmatter
from apps.knowledge.kinds.tables import DICE_HELP, DICE_RULE, TABLE_HOLDS
from apps.knowledge.tests.test_tables import TableFixture
from apps.table import fog, protocol
from apps.table.models import Table, TableObject


def sent(group_send, group):
    """The messages ``group_send`` sent to ``group``, in order."""
    return [call.args[1] for call in group_send.call_args_list if call.args[0] == group]


class TableWriteCase(TableFixture):
    def write(self, path, fields, token=None, expect_error=False):
        """The written path, or the error text with ``expect_error``."""
        with self.captureOnCommitCallbacks(execute=True):
            text = self.call(
                "write",
                path=path,
                fields=fields,
                token=token,
                expect_error=expect_error,
            )
        return text if expect_error else text.removeprefix("Saved ")

    def object_path(self, obj):
        return f"/tables/{self.table.pk}/objects/{obj.pk}.md"


class TableListWriteTest(TableWriteCase):
    def test_the_game_master_creates_a_campaign_table(self):
        listing = f"/campaigns/{self.campaign.slug}/tables/index.md"
        self.assertIn('Write {"name": ...} here', self.read(listing))

        path = self.write(listing, {"name": " Crypt "})

        table = self.campaign.table_set.get(name="Crypt")
        self.assertEqual(path, f"/tables/{table.pk}.md")
        # Seeded like the table list's form: a token per player character.
        self.assertTrue(table.tableobject_set.filter(kind="token").exists())
        default = self.write(listing, {})
        self.assertTrue(self.campaign.table_set.filter(name="Bernstedt").exists())
        self.assertNotEqual(default, path)

    def test_invalid_tables_are_refused(self):
        listing = f"/campaigns/{self.campaign.slug}/tables/index.md"
        count = Table.objects.count()
        for fields, message in (
            ({"name": ""}, "name: expected a non-empty string"),
            ({"name": "x" * 81}, "name: at most 80 characters"),
            ({"name": "A", "grid": 5}, "unknown field 'grid'; writable: name"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(listing, fields, expect_error=True))
        for token in (self.player_token, self.outsider_token):
            self.write(listing, {"name": "X"}, token=token, expect_error=True)
        self.assertEqual(Table.objects.count(), count)

    def test_staff_create_a_master_plot_table(self):
        listing = f"/plots/{self.master_plot.pk}/tables/index.md"

        path = self.write(listing, {"name": "Second map"}, token=self.staff_token)

        table = self.master_plot.tables.get(name="Second map")
        self.assertEqual(path, f"/tables/{table.pk}.md")
        self.assertTrue(table.is_master)
        self.assertFalse(table.tableobject_set.exists())
        self.write(listing, {"name": "X"}, expect_error=True)
        self.write(
            f"/plots/{self.plot.pk}/tables/index.md", {"name": "X"}, expect_error=True
        )
        self.assertEqual(self.master_plot.tables.count(), 2)


class TableSettingsWriteTest(TableWriteCase):
    def path(self):
        return f"/tables/{self.table.pk}.md"

    def test_the_game_master_changes_the_settings_and_tables_hear_it(self):
        with patch("apps.table.table_settings.group_send") as group_send:
            path = self.write(
                self.path(),
                {
                    "name": "Deep ruins",
                    "background_color": "#AABBCC",
                    "grid_defaults": {"size": 70},
                    "pattern": {"enabled": True, "key": "damask"},
                    "effect": {"kind": "fog", "intensity": 0.4},
                    "start_view": {"col": 2, "row": 1, "scale": 1.5},
                    "cursors": False,
                },
            )

        self.assertEqual(path, self.path())
        self.table.refresh_from_db()
        self.assertEqual(
            (self.table.name, self.table.background_color),
            ("Deep ruins", "#aabbcc"),
        )
        settings = self.table.settings
        self.assertEqual(settings["grid_defaults"]["size"], 70)
        # Changed key by key: the unit stays.
        self.assertEqual(settings["grid_defaults"]["unit"], "ft")
        self.assertEqual(settings["pattern"]["key"], "damask")
        self.assertEqual(settings["effect"]["kind"], "fog")
        self.assertFalse(settings["cursors"])
        # The centre of cell 2, 1 of the table's new 70 px grid.
        self.assertEqual(self.table.start_view, {"x": 175, "y": 105, "scale": 1.5})
        updated = {"type": "table.updated", "table": self.table.as_dict()}
        self.assertEqual(sent(group_send, self.table.gm_group), [updated])
        self.assertEqual(sent(group_send, self.table.players_group), [updated])

        self.write(self.path(), {"start_view": None})
        self.table.refresh_from_db()
        self.assertIsNone(self.table.start_view)

    def test_invalid_settings_are_refused_with_the_field(self):
        for fields, message in (
            ({}, "Nothing to change"),
            ({"colour": "red"}, "unknown field 'colour'"),
            ({"name": "  "}, "name: expected a non-empty string"),
            ({"background_color": "red"}, "background_color: background_color must"),
            ({"pattern": {"key": "plaid"}}, "pattern: unknown pattern"),
            ({"grid_defaults": {"size": 2}}, "grid_defaults: size is out of range"),
            ({"effect": {"kind": "meteors"}}, "effect: unknown effect"),
            ({"start_view": {"col": "a", "row": 0, "scale": 1}}, "start_view.col"),
            ({"start_view": {"x": 0}}, "start_view: start_view must be"),
            ({"cursors": "yes"}, "cursors: cursors must be a boolean"),
        ):
            with self.subTest(fields=fields):
                text = self.write(self.path(), fields, expect_error=True)
                self.assertIn(message, text)
                self.assertNotIn("internal", text.lower())
        self.table.refresh_from_db()
        self.assertEqual(self.table.name, "Ruins")


@patch("apps.table.protocol.group_send")
class ObjectWriteTest(TableWriteCase):
    def test_the_game_master_moves_and_renames_an_object(self, group_send):
        path = self.object_path(self.trap)

        self.assertEqual(
            self.write(path, {"name": "Pit", "position": {"col": 3, "row": -2}}), path
        )

        self.trap.refresh_from_db()
        self.assertEqual((self.trap.name, self.trap.x, self.trap.y), ("Pit", 150, -100))
        self.write(path, {"x": 10.5, "y": 20, "width": 300, "rotation": 45})
        self.trap.refresh_from_db()
        self.assertEqual(
            (self.trap.x, self.trap.y, self.trap.width, self.trap.rotation),
            (10.5, 20, 300, 45),
        )

        # A moved map reports the tokens it carried along.
        answer = self.write(self.object_path(self.map), {"x": 100})
        self.assertEqual(
            answer,
            f"{self.object_path(self.map)}; the map carried 1 token(s) along: "
            f"{self.object_path(self.npc_token)}",
        )
        self.npc_token.refresh_from_db()
        self.assertEqual(self.npc_token.x, 320)

    def test_on_a_map_cell_the_object_turns_with_the_map(self, group_send):
        TableObject.objects.filter(pk=self.map.pk).update(rotation=90)
        path = self.object_path(self.trap)

        self.write(path, {"position": {"on": str(self.map.pk), "col": 0, "row": 0}})

        self.trap.refresh_from_db()
        self.assertEqual(self.trap.rotation, 90)

    def test_data_changes_merge_and_keep_to_the_kind(self, group_send):
        path = self.object_path(self.trap)

        self.write(path, {"data": {"text": "New text", "font": "hand"}})

        self.trap.refresh_from_db()
        self.assertEqual(
            self.trap.data, {"text": "New text", "style": "paper", "font": "hand"}
        )
        self.assertIn("New text", self.read(path))

        # Hiding and revealing never shows players a hidden object.
        group_send.reset_mock()
        self.write(path, {"hidden": False})
        self.trap.refresh_from_db()
        self.assertEqual(
            sent(group_send, self.table.players_group),
            [{"type": "object.upserted", "object": self.trap.as_dict()}],
        )
        group_send.reset_mock()
        self.write(path, {"hidden": True, "data": {"text": "Secret pit"}})
        self.assertEqual(
            sent(group_send, self.table.players_group),
            [{"type": "object.deleted", "id": str(self.trap.pk)}],
        )
        self.assertIn("Secret pit", str(sent(group_send, self.table.gm_group)))

    def test_invalid_object_writes_are_refused(self, group_send):
        path = self.object_path(self.trap)
        for fields, message in (
            ({}, "Nothing to change"),
            ({"kind": "map"}, "unknown field 'kind'"),
            ({"hidden": "no"}, "hidden: expected true or false"),
            ({"layer": "sky"}, "layer: one of map, objects, tokens"),
            ({"x": "left"}, "x: expected a number"),
            ({"x": 1e9}, "x is out of range"),
            ({"x": 1, "position": "auto"}, "give either position or x and y"),
            ({"position": {"col": 1}}, "position:"),
            ({"data": {"grid": {}}}, "data: unknown key 'grid' for a note"),
            ({"data": {"style": "papyrus"}}, "unknown style"),
            ({"data": {"color": "red"}}, "data.color: expected a colour"),
            ({"data": {"text": 5}}, "data.text: expected a string"),
            ({"data": "x"}, "data: expected an object"),
        ):
            with self.subTest(fields=fields):
                text = self.write(path, fields, expect_error=True)
                self.assertIn(message, text)
                self.assertNotIn("internal", text.lower())
        map_path = self.object_path(self.map)
        self.assertIn(
            "data.grid: unknown key 'step'",
            self.write(map_path, {"data": {"grid": {"step": 2}}}, expect_error=True),
        )
        path = self.object_path(self.npc_token)
        for token in (self.player_token, self.outsider_token):
            with self.subTest(token=token):
                self.write(path, {"name": "Mine"}, token=token, expect_error=True)
                self.call("delete", path=path, token=token, expect_error=True)
        foreign = f"/tables/{self.table.pk}/objects/{self.other_object.pk}.md"
        self.assertIn(
            "No such object", self.write(foreign, {"x": 1}, expect_error=True)
        )
        self.trap.refresh_from_db()
        self.assertEqual((self.trap.name, self.trap.x), ("Trap", -400))
        self.npc_token.refresh_from_db()
        self.assertEqual(self.npc_token.name, "")
        group_send.assert_not_called()

    def test_a_grid_change_merges_into_the_map_grid(self, group_send):
        self.write(self.object_path(self.map), {"data": {"grid": {"size": 50}}})

        self.map.refresh_from_db()
        self.assertEqual(
            self.map.data["grid"],
            {"enabled": True, "size": 50, "offsetX": 20, "offsetY": 0},
        )

        map_path = self.object_path(self.map)
        self.write(map_path, {"data": {"grid": {"snap": False}}})
        self.map.refresh_from_db()
        self.assertIs(self.map.data["grid"]["snap"], False)
        self.assertIn(
            "snap must be a boolean",
            self.write(map_path, {"data": {"grid": {"snap": "no"}}}, expect_error=True),
        )
        self.map.refresh_from_db()
        self.assertIs(self.map.data["grid"]["snap"], False)

    def test_the_game_master_deletes_an_object(self, group_send):
        path = self.object_path(self.trap)

        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.call("delete", path=path), f"Deleted {path}")

        self.assertFalse(TableObject.objects.filter(pk=self.trap.pk).exists())
        deleted = {"type": "object.deleted", "id": str(self.trap.pk)}
        self.assertEqual(sent(group_send, self.table.gm_group), [deleted])
        self.assertEqual(sent(group_send, self.table.players_group), [])
        self.call("delete", path=path, expect_error=True)

    def test_invalid_fog_of_war_is_refused(self, group_send):
        path = self.object_path(self.map)
        for value, message in (
            ("on", "data.fog: expected an object"),
            ({"colour": "#000000"}, "data.fog: unknown key 'colour'"),
            ({"style": "smog"}, "unknown fog style"),
            ({"range": 0}, "range is out of range"),
            ({"enabled": "yes"}, "enabled must be a boolean"),
        ):
            with self.subTest(fog=value):
                self.assertIn(
                    message,
                    self.write(path, {"data": {"fog": value}}, expect_error=True),
                )
        self.map.refresh_from_db()
        self.assertNotIn("fog", self.map.data)
        group_send.assert_not_called()

        # Fog of war is written key by key.
        self.write(path, {"data": {"fog": {"enabled": True, "range": 4}}})
        self.write(path, {"data": {"fog": {"style": "frost"}}})
        self.map.refresh_from_db()
        self.assertEqual(
            self.map.data["fog"], {"enabled": True, "range": 4, "style": "frost"}
        )
        # The NPC's token on the map now lies in unexplored fog.
        self.npc_token.refresh_from_db()
        self.assertTrue(self.npc_token.fogged)

    def explored_map(self):
        """The map with fog on (1 m reveal range) and its corner explored, and
        the player's character standing at (600, 250)."""
        TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer=TableObject.LAYER_TOKENS,
            character=self.campaign.character_set.get(),
            x=575,
            y=225,
            width=50,
            height=50,
        )
        battle = TableObject.objects.get(pk=self.map.pk)
        battle.data = {**battle.data, "fog": {"enabled": True, "range": 1}}
        mask = fog.Mask.of(battle)
        mask.reveal(battle, (100, 100), (100, 100), 80)
        battle.fog_explored = mask.encode()
        battle.save()

    def explored_at(self, x, y):
        self.map.refresh_from_db()
        return fog.Mask.of(self.map).explored_at(self.map, x, y)

    def test_the_game_master_resets_a_maps_fog(self, group_send):
        self.explored_map()
        path = self.object_path(self.map)

        answer = self.write(path, {"reset_fog": True, "name": "Cave"})

        self.assertEqual(answer, f"{path}; its fog of war is explored afresh")
        self.assertFalse(self.explored_at(100, 100))
        self.assertTrue(self.explored_at(600, 250))
        self.assertEqual(self.map.name, "Cave")
        upserts = [
            message["object"]
            for message in sent(group_send, self.table.players_group)
            if message["type"] == "object.upserted"
        ]
        self.assertEqual(upserts[-1]["fog"], fog.wire(self.map.fog_explored))

    def test_resetting_fog_is_for_the_game_master_and_battlemaps(self, group_send):
        self.explored_map()
        image = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_IMAGE
        )
        map_path = self.object_path(self.map)
        for path, fields, token, message in (
            (map_path, {"reset_fog": "yes"}, None, "reset_fog: expected true or false"),
            (self.object_path(self.trap), {"reset_fog": True}, None, "unknown field"),
            (self.object_path(image), {"reset_fog": True}, None, "only battlemaps"),
            (map_path, {"reset_fog": True}, self.player_token, ""),
        ):
            with self.subTest(fields=fields, token=token):
                text = self.write(path, fields, token=token, expect_error=True)
                self.assertIn(message, text)
        self.assertTrue(self.explored_at(100, 100))
        group_send.assert_not_called()

    def test_the_game_master_removes_a_battlemap(self, group_send):
        self.explored_map()
        path = self.object_path(self.map)
        token = (self.npc_token.x, self.npc_token.y)
        self.assertIn("remove_battlemap", read_frontmatter(self.read(path))["fields"])

        answer = self.write(path, {"remove_battlemap": True})

        self.assertEqual(answer, f"{path}; it is a plain image now")
        self.map.refresh_from_db()
        self.assertEqual(self.map.layer, TableObject.LAYER_OBJECTS)
        self.assertEqual(self.map.data, {})
        self.assertEqual(bytes(self.map.fog_explored), b"")
        self.npc_token.refresh_from_db()
        self.assertEqual((self.npc_token.x, self.npc_token.y), token)
        upserts = [
            message["object"]
            for message in sent(group_send, self.table.players_group)
            if message["type"] == "object.upserted"
        ]
        self.assertEqual(upserts[-1], self.map.as_dict())

    def test_removing_a_battlemap_is_for_the_game_master_and_battlemaps(
        self, group_send
    ):
        image = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_IMAGE
        )
        map_path = self.object_path(self.map)
        for path, fields, token, message in (
            (
                map_path,
                {"remove_battlemap": 1},
                None,
                "remove_battlemap: expected true or false",
            ),
            (
                self.object_path(self.trap),
                {"remove_battlemap": True},
                None,
                "unknown field",
            ),
            (self.object_path(image), {"remove_battlemap": True}, None, "no battlemap"),
            (map_path, {"remove_battlemap": True}, self.player_token, ""),
        ):
            with self.subTest(fields=fields, token=token):
                text = self.write(path, fields, token=token, expect_error=True)
                self.assertIn(message, text)
        self.map.refresh_from_db()
        self.assertEqual(self.map.layer, TableObject.LAYER_MAP)
        group_send.assert_not_called()


@patch("apps.table.protocol.group_send")
class NoteAndPathCreatorTest(TableWriteCase):
    def create(self, expect_error=False, **fields):
        return self.write(
            f"/tables/{self.table.pk}/objects/index.md",
            fields,
            expect_error=expect_error,
        )

    def test_a_note_is_sized_to_its_text_and_broadcast(self, group_send):
        path = self.create(
            kind="note",
            name="Rumour",
            text="The bridge is out.",
            style="parchment",
            font="serif",
            size="l",
            position={"col": 1, "row": 1},
            hidden=True,
        )

        obj = self.table.tableobject_set.get(name="Rumour")
        self.assertEqual(path, self.object_path(obj))
        self.assertEqual((obj.x, obj.y, obj.width, obj.height), (50, 50, 360, 200))
        self.assertEqual(
            obj.data,
            {
                "text": "The bridge is out.",
                "style": "parchment",
                "font": "serif",
                "size": "l",
            },
        )
        self.assertTrue(obj.hidden)
        self.assertEqual(len(sent(group_send, self.table.gm_group)), 1)
        self.assertEqual(sent(group_send, self.table.players_group), [])

        # A note without text keeps the smallest height.
        self.create(kind="note", name="N")
        obj = self.table.tableobject_set.get(name="N")
        self.assertEqual((obj.width, obj.height), (360, 200))
        self.assertEqual(obj.data, {"text": ""})

        # A text label gets a box around its text, in its size.
        self.create(
            kind="note", name="Mill", text="The Old Mill", style="label", size="2xl"
        )
        obj = self.table.tableobject_set.get(name="Mill")
        self.assertEqual((obj.width, obj.height), (394, 60))
        self.create(kind="note", name="Ink", text="x", style="label", ink="black")
        obj = self.table.tableobject_set.get(name="Ink")
        self.assertEqual(obj.data["ink"], "black")
        # Without a size, the label's own (xl, 32 px): four letters' room, one line.
        self.assertEqual((obj.width, obj.height), (109, 40))

    def test_gm_info_is_a_hidden_pin_whose_text_is_its_body(self, group_send):
        path = self.create(
            kind="gminfo",
            name="Chapter 1: The gate",
            text="  **Guards** change at dusk. ",
            icon="clue",
            section=True,
            hidden=False,
            position={"col": 2, "row": 1},
        )

        obj = self.table.tableobject_set.get(name="Chapter 1: The gate")
        self.assertEqual(path, self.object_path(obj))
        self.assertEqual((obj.kind, obj.x, obj.y, obj.width), ("gminfo", 100, 50, 32))
        self.assertEqual((obj.hidden, obj.layer), (True, TableObject.LAYER_OBJECTS))
        self.assertEqual(
            obj.data,
            {"text": "**Guards** change at dusk.", "icon": "clue", "section": True},
        )
        self.assertEqual(len(sent(group_send, self.table.gm_group)), 1)
        self.assertEqual(sent(group_send, self.table.players_group), [])
        self.create(kind="gminfo", name="Reminder", position={"col": 0, "row": -3})
        reminder = self.table.tableobject_set.get(name="Reminder")
        self.assertEqual(reminder.data, protocol.GMINFO_DEFAULTS)

        doc = self.read(path)
        values = read_frontmatter(doc)
        self.assertTrue(
            doc.endswith("# Chapter 1: The gate\n\n**Guards** change at dusk.\n")
        )
        self.assertEqual(values["data"], {"icon": "clue", "section": True})
        self.assertTrue(
            values["description"].startswith("gminfo, section, icon clue, cell 2,1")
        )
        self.assertNotIn("hidden", values["fields"])
        # The table lists GM info apart from the layers, top to bottom.
        table = self.read(f"/tables/{self.table.pk}.md")
        layers = table[: table.index("### GM info (2)")]
        self.assertNotIn("Chapter 1", layers)
        gm_info = table[table.index("### GM info (2)") :]
        self.assertLess(gm_info.index("[Reminder]"), gm_info.index("[Chapter 1"))
        self.assertIn(
            "## GM info\n\n* [Chapter 1",
            self.read(f"/tables/{self.table.pk}/objects/index.md"),
        )

        group_send.reset_mock()
        self.write(
            path,
            {
                "data": {"text": "Moved", "icon": "danger"},
                "position": {"col": 0, "row": 0},
            },
        )
        obj.refresh_from_db()
        self.assertEqual((obj.x, obj.y, obj.width, obj.hidden), (0, 0, 32, True))
        self.assertEqual(obj.data, {"text": "Moved", "icon": "danger", "section": True})
        self.assertEqual(sent(group_send, self.table.players_group), [])
        for fields, message in (
            ({"hidden": False}, "unknown field 'hidden'"),
            ({"width": 300}, "unknown field 'width'"),
            ({"data": {"icon": "skull"}}, "data.icon: one of info"),
            ({"data": {"section": "yes"}}, "section must be a boolean"),
            ({"data": {"style": "paper"}}, "unknown key 'style' for a gminfo"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(path, fields, expect_error=True))

        # convert_to turns it into a hidden note and the note back.
        self.assertEqual(
            self.write(path, {"convert_to": "note"}), f"{path}; it is a hidden note now"
        )
        obj.refresh_from_db()
        self.assertEqual(
            (obj.kind, obj.x, obj.width, obj.hidden), ("note", -8, 360, True)
        )
        self.assertIn("convert_to", read_frontmatter(self.read(path))["fields"])
        for fields, message in (
            ({"convert_to": "note"}, 'convert_to: "gminfo" for a note'),
            ({"convert_to": "gminfo", "name": "X"}, "convert_to: write it alone"),
            (
                {"convert_to": "gminfo", "position": "auto"},
                "convert_to: write it alone",
            ),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(path, fields, expect_error=True))
        self.write(path, {"convert_to": "gminfo"})
        obj.refresh_from_db()
        self.assertEqual((obj.kind, obj.x, obj.width), ("gminfo", 0, 32))
        self.assertIn(
            "unknown field 'convert_to'",
            self.write(
                self.object_path(self.map), {"convert_to": "note"}, expect_error=True
            ),
        )
        self.assertEqual(sent(group_send, self.table.players_group), [])

    def test_a_path_takes_its_shape_from_cells_and_its_place_from_position(
        self, group_send
    ):
        path = self.create(
            kind="path",
            name="Road",
            nodes=[{"col": 1, "row": 1}, {"col": 5, "row": 1}, {"col": 5, "row": 3}],
            style="footprints",
            end="arrow",
            label="To the inn",
            position={"x": 1000, "y": 2000},
        )

        obj = self.table.tableobject_set.get(name="Road")
        self.assertEqual(path, self.object_path(obj))
        self.assertEqual((obj.x, obj.y, obj.width, obj.height), (1000, 2000, 200, 100))
        self.assertEqual(
            [(node["x"], node["y"], node["type"]) for node in obj.data["nodes"]],
            [(0, 0, "corner"), (200, 0, "corner"), (200, 100, "corner")],
        )
        self.assertEqual(
            (obj.data["style"], obj.data["end"], obj.data["label"]),
            ("footprints", "arrow", "To the inn"),
        )
        self.assertEqual(obj.layer, TableObject.LAYER_OBJECTS)
        self.assertEqual(len(sent(group_send, self.table.players_group)), 1)

    def test_a_smooth_path_gets_the_pen_tools_handles(self, group_send):
        self.create(
            kind="path",
            name="River",
            nodes=[{"x": 0, "y": 0}, {"x": 300, "y": 0}, {"x": 300, "y": 300}],
            smooth=True,
            position={"x": 0, "y": 0},
        )

        obj = self.table.tableobject_set.get(name="River")
        middle = obj.data["nodes"][1]
        self.assertEqual(middle["type"], "smooth")
        # The tangent runs from the first node to the last, 100 px each way.
        self.assertEqual(middle["in"], [-70.71, -70.71])
        self.assertEqual(middle["out"], [70.71, 70.71])
        self.assertIsNone(obj.data["nodes"][0]["in"])
        # The box holds the handles, which reach past the corner node.
        self.assertGreater(obj.width, 300)

    def test_a_die_is_placed_read_set_and_rolled(self, group_send):
        path = self.create(kind="die", sides=20, value=4, position={"col": 2, "row": 1})

        obj = self.table.tableobject_set.get(kind="die")
        self.assertEqual(path, self.object_path(obj))
        self.assertEqual((obj.x, obj.y, obj.width, obj.height), (100, 50, 64, 64))
        self.assertEqual(obj.data, {"sides": 20, "value": 4, "skin": "light"})
        values = read_frontmatter(self.read(path))
        self.assertEqual(values["title"], "d20 die")
        self.assertEqual(values["data"], obj.data)
        self.assertTrue(
            values["description"].startswith("die, d20 showing 4, skin light, cell 2,1")
        )
        self.assertIn("roll", values["fields"])
        self.assertIn("1 to its sides", values["fields"]["data"])
        # The table and the object list say what a die is and how to use it,
        # on a campaign table and on a master plot's table alike.
        for table, token in ((self.table, None), (self.master_table, self.staff_token)):
            with self.subTest(table=table.name):
                doc = self.read(f"/tables/{table.pk}.md", token)
                self.assertIn(DICE_HELP, doc)
                listing = self.read(f"/tables/{table.pk}/objects/index.md", token)
                self.assertIn("### die", listing)
                self.assertIn("counters, countdowns", listing)
                # Who sets and rolls, as the server decides, in both texts.
                self.assertIn(DICE_RULE, DICE_HELP)
                self.assertIn(DICE_RULE, listing)
                for words in (
                    "unlocked dice they see",
                    '"die": {"value": true}',
                    '"edit_all" is true',
                ):
                    self.assertIn(words, DICE_RULE)
                self.assertIn("4, 6, 8, 10, 12, 20 (default 6)", listing)
        self.assertIn(
            ".md) - die, d20 showing 4, skin light, cell 2,1 (x 100, y 50)",
            self.read(f"/tables/{self.table.pk}.md"),
        )
        for listing, token in (
            (f"/campaigns/{self.campaign.slug}/tables/index.md", None),
            (f"/plots/{self.master_plot.pk}/tables/index.md", self.staff_token),
        ):
            with self.subTest(listing=listing):
                self.assertIn(f"A table holds {TABLE_HOLDS}", self.read(listing, token))

        self.write(path, {"data": {"value": 17, "skin": "bronze"}})
        with patch("apps.table.dice.random.randint", return_value=11):
            answer = self.write(path, {"roll": True})

        obj.refresh_from_db()
        self.assertEqual(answer, f"{path}; it rolled a 11")
        self.assertEqual(obj.data, {"sides": 20, "value": 11, "skin": "bronze"})
        rolled = sent(group_send, self.table.players_group)[-1]
        self.assertEqual(rolled["die"], {"action": "roll", "value": 11})
        self.assertEqual(rolled["by"], self.user.pk)

        # On a master plot's table too, for staff; a d6 without anything else.
        master_path = self.write(
            f"/tables/{self.master_table.pk}/objects/index.md",
            {"kind": "die"},
            token=self.staff_token,
        )
        self.assertIn(
            "; it rolled a ",
            self.write(master_path, {"roll": True}, token=self.staff_token),
        )
        master_die = self.master_table.tableobject_set.get()
        self.assertEqual(master_die.data["sides"], 6)

        for fields, message in (
            ({"kind": "die", "sides": 7}, "sides: a whole number, one of 4, 6, 8"),
            ({"kind": "die", "sides": 6.0}, "sides: a whole number, one of 4, 6"),
            ({"kind": "die", "sides": True}, "sides: a whole number"),
            ({"kind": "die", "value": 9}, "value: a whole number from 1 to 6 for a d6"),
            (
                {"kind": "die", "sides": 4, "value": 5},
                "value: a whole number from 1 to 4 for a d4",
            ),
            ({"kind": "die", "skin": "plush"}, "skin: one of light"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.create(expect_error=True, **fields))
        for fields, message in (
            (
                {"data": {"sides": 3}},
                "data.sides: a whole number, one of 4, 6, 8, 10, 12, 20",
            ),
            ({"data": {"sides": 6.0}}, "data.sides: a whole number"),
            ({"data": {"value": 21}}, "data.value: a whole number from 1 to 20"),
            (
                {"data": {"sides": 6, "value": 8}},
                "data.value: a whole number from 1 to 6 for a d6",
            ),
            ({"data": {"skin": "plush"}}, "data.skin: one of light"),
            ({"data": {"color": "#ffffff"}}, "data: unknown key 'color' for a die"),
            ({"roll": "yes"}, "roll: expected true or false"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(path, fields, expect_error=True))
        self.assertIn(
            "unknown field 'roll'",
            self.write(self.object_path(self.trap), {"roll": True}, expect_error=True),
        )
        self.assertEqual(self.table.tableobject_set.filter(kind="die").count(), 1)

    def test_invalid_notes_and_paths_are_refused(self, group_send):
        for fields, message in (
            ({"kind": "note", "style": "papyrus"}, "style: one of sticky"),
            ({"kind": "note", "text": 5}, "text: expected a string"),
            ({"kind": "note", "color": "blue"}, "color: expected a colour"),
            ({"kind": "note", "ink": "gold"}, "ink: one of light, parchment"),
            (
                {"kind": "note", "style": "label", "size": ["xl"]},
                "size: one of s, m, l",
            ),
            ({"kind": "gminfo", "icon": "skull"}, "icon: one of info"),
            ({"kind": "gminfo", "section": "yes"}, "section: expected true or false"),
            ({"kind": "gminfo", "layer": "tokens"}, "GM info lies on the objects"),
            ({"kind": "path"}, "nodes: required for a path"),
            ({"kind": "path", "nodes": [{"x": 0, "y": 0}]}, "nodes: a list of 2"),
            (
                {"kind": "path", "nodes": [{"x": 0, "y": 0}, {"col": 1}]},
                "nodes[1]: expected",
            ),
            (
                {"kind": "path", "nodes": [{"x": 0, "y": 0}, {"x": "a", "y": 0}]},
                "nodes[1].x: expected a number",
            ),
            (
                {"kind": "path", "nodes": [{"x": 0, "y": 0}] * 2, "style": "glitter"},
                "style: one of solid",
            ),
            (
                {"kind": "path", "nodes": [{"x": 0, "y": 0}] * 2, "width": 500},
                "width is out of range",
            ),
            (
                {"kind": "path", "nodes": [{"x": 0, "y": 0}] * 2, "smooth": "yes"},
                "smooth: expected true or false",
            ),
        ):
            with self.subTest(fields=fields):
                text = self.create(expect_error=True, **fields)
                self.assertIn(message, text)
                self.assertNotIn("internal", text.lower())
        self.write(
            f"/tables/{self.table.pk}/objects/index.md",
            {"kind": "note", "text": "Mine"},
            token=self.player_token,
            expect_error=True,
        )
        self.assertEqual(self.table.tableobject_set.count(), 3)
        group_send.assert_not_called()
