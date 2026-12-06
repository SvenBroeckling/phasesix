from types import SimpleNamespace

from django.apps import apps
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import IntegrityError, connection, transaction
from django.db.migrations.operations import RunPython
from django.test import TestCase

from apps.table_links import rehearsal
from apps.table_links.models import GameLink, ObjectLink, source_ref

Game = apps.get_model("table", "Game")
Table = apps.get_model("table", "Table")
TableObject = apps.get_model("table", "TableObject")


def build_world(test):
    """A campaign with a GM, a PC, a plot with an NPC, and a foe."""
    from apps.armory.models import CurrencyMap
    from apps.campaigns.models import Campaign
    from apps.characters.models import Character, Pronoun
    from apps.rules.models import Extension, Foe, FoeType, Lineage

    test.gm = User.objects.create_user("links-gm")
    currency = CurrencyMap.objects.create(name="Coins")
    test.campaign = Campaign.objects.create(
        name="Links campaign",
        created_by=test.gm,
        world_extension=Extension.objects.create(
            name_de="World", identifier="world", type="w"
        ),
        epoch_extension=Extension.objects.create(
            name_de="Epoch", identifier="epoch", type="e"
        ),
        currency_map=currency,
    )
    test.plot = test.campaign.get_or_create_plot()
    character = {
        "created_by": test.gm,
        "lineage": Lineage.objects.create(name_de="Human"),
        "pronoun": Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        ),
        "currency_map": currency,
    }
    test.character = Character.objects.create(
        name="PC", campaign=test.campaign, **character
    )
    test.npc = Character.objects.create(name="NPC", plot=test.plot, **character)
    test.foe = Foe.objects.create(
        name_en="Wolf", name_de="Wolf", type=FoeType.objects.create(name_en="Beasts")
    )


def make_game(test, scope, key):
    game = Game.objects.create(key=key, name=key)
    GameLink.objects.create(game=game, **scope)
    return game


class LinkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_world(cls)
        cls.game = make_game(cls, {"campaign": cls.campaign}, "campaign")
        cls.table = Table.objects.create(game=cls.game, name="Ruins")
        cls.token = TableObject.objects.create(table=cls.table, kind="token")
        cls.link = ObjectLink.objects.create(table_object=cls.token, character=cls.npc)

    def test_a_link_needs_exactly_one_scope_or_target(self):
        cases = {
            "game, no scope": lambda: GameLink.objects.create(
                game=Game.objects.create(key="none", name="none")
            ),
            "game, two scopes": lambda: GameLink.objects.create(
                game=Game.objects.create(key="two", name="two"),
                campaign=self.campaign,
                plot=self.plot,
            ),
            "object, no target": lambda: ObjectLink.objects.create(
                table_object=TableObject.objects.create(table=self.table, kind="note")
            ),
            "object, two targets": lambda: ObjectLink.objects.create(
                table_object=TableObject.objects.create(table=self.table, kind="token"),
                character=self.character,
                foe=self.foe,
            ),
        }
        for case, create in cases.items():
            with self.subTest(case), self.assertRaises(IntegrityError):
                with transaction.atomic():
                    create()

    def test_source_names_the_token_sources_kind(self):
        for field, kind in {
            "character": "character",
            "foe": "foe",
            "character_foe": "pet",
            "character_vehicle": "vehicle",
            "handout": None,
            "location": None,
        }.items():
            with self.subTest(field):
                link = ObjectLink(**{f"{field}_id": 7})
                self.assertEqual(link.target_field, field)
                self.assertEqual(
                    link.source(),
                    kind and {"provider": "phasesix", "kind": kind, "id": "7"},
                )

    def test_the_source_ref_passes_the_tables_check(self):
        self.token.source = self.link.source()
        self.token.save()
        self.token.source = {"provider": "phasesix", "kind": "character"}
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.token.save()

    def test_deleting_the_target_keeps_the_token(self):
        self.npc.delete()
        self.assertFalse(ObjectLink.objects.filter(pk=self.link.pk).exists())
        self.assertTrue(TableObject.objects.filter(pk=self.token.pk).exists())

    def test_deleting_the_campaign_deletes_its_game_and_tables(self):
        self.campaign.delete()
        self.assertFalse(Game.objects.filter(pk=self.game.pk).exists())
        self.assertFalse(Table.objects.filter(pk=self.table.pk).exists())


def rename_dice(apps, schema_editor):
    """A data migration like Taflor's 0003: ``die`` becomes ``dice:die``."""
    for row in apps.get_model("table", "TableObject").objects.all().iterator():
        if row.kind == "die":
            row.kind = "dice:die"
            row.data["skin"] = "dice:" + row.data["skin"]


class RehearsalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_world(cls)
        cls.plot.campaign = None
        cls.plot.save()
        game = make_game(cls, {"plot": cls.plot}, "plot")
        cls.master = Table.objects.create(game=game, name="Master")
        cls.die = TableObject.objects.create(
            table=cls.master, kind="die", data={"skin": "bone", "salzSource": 3}
        )
        cls.token = TableObject.objects.create(
            table=cls.master,
            kind="token",
            source=source_ref("foe", cls.foe.pk),
            file=ContentFile(b"wolf", name="wolf.png"),
        )
        # No ObjectLink: since table_links 0003 the source is the token's link.

    def test_snapshot_holds_the_master_tables_objects_and_every_tables_counts(self):
        snapshot = rehearsal.snapshot(connection, tables=())
        self.assertEqual(snapshot["schema"], "new")
        self.assertEqual(list(snapshot["protected"]), [str(self.master.pk)])
        master = snapshot["protected"][str(self.master.pk)]
        self.assertEqual(master["scope"], ["plot", self.plot.pk])
        token, die = (
            master["objects"][str(self.token.pk)],
            master["objects"][str(self.die.pk)],
        )
        self.assertEqual(token["link"], ["foe", self.foe.pk])
        self.assertEqual(token["source"], source_ref("foe", self.foe.pk))
        self.assertTrue(token["file"]["exists"])
        self.assertEqual(die["data"], {"skin": "bone"})
        self.assertEqual(
            snapshot["counts"][str(self.master.pk)],
            {"objects": 2, "linked": 1, "sourced": 1},
        )

    def test_compare_replays_the_renames_and_names_what_else_changed(self):
        self.map = TableObject.objects.create(
            table=self.master,
            kind="image",
            file=ContentFile(b"map", name="map.png"),
        )
        before = rehearsal.snapshot(connection, tables=())
        migration = SimpleNamespace(operations=[RunPython(rename_dice)])
        TableObject.objects.filter(pk=self.die.pk).update(
            kind="dice:die", data={"skin": "dice:bone"}
        )
        self.assertEqual(
            rehearsal.compare(
                before, rehearsal.snapshot(connection, tables=()), [migration]
            ),
            [],
        )

        TableObject.objects.filter(pk=self.die.pk).update(x=5)
        default_storage.delete(self.map.file.name)
        lines = rehearsal.compare(
            before, rehearsal.snapshot(connection, tables=()), [migration]
        )
        label = f"table {self.master.pk} object"
        self.assertCountEqual(
            lines,
            [
                f"{label} {self.die.pk} x: 5.0, before 0.0",
                f"{label} {self.map.pk} file: file {self.map.file.name} gone",
            ],
        )

    def test_schema_leaves_out_ours_and_the_diff_names_each_difference(self):
        schema = rehearsal.schema(connection)
        self.assertIn(
            "table_userprefs_one_per_scope", schema["table_userprefs"]["constraints"]
        )
        self.assertFalse(
            [
                t
                for t in schema
                if t.startswith("table_links_") or t in rehearsal.OWN_TABLES
            ]
        )
        self.assertEqual(rehearsal.schema_differences(schema, schema), [])
        changed = {**schema, "table_game": {**schema["table_game"], "indexes": {}}}
        del changed["table_combat"]
        self.assertEqual(
            rehearsal.schema_differences(schema, changed),
            ["table_combat: missing"]
            + [
                f"table_game index {name}: missing"
                for name in sorted(schema["table_game"]["indexes"])
            ],
        )
