"""Civic stars over Sternlos tokens: a character with the world extension
project2070 carries its civic score in ``data.civic`` (``sources.character_civic``),
the server alone writes it, and it follows the character's changes."""

from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.db import transaction
from django.test import TestCase

from apps.characters.models import Character
from apps.rules.models import (
    Extension,
    Foe,
    FoeType,
    Template,
    TemplateCategory,
    TemplateModifier,
)
from apps.table import operations
from apps.table.models import Table, TableObject
from apps.table.sources import KIND_CHARACTER, KIND_NPC, token_defaults
from apps.table.tests.utils import create_table_world


def sternlos_extension():
    extension, _created = Extension.objects.get_or_create(
        identifier="project2070", defaults={"name_de": "Sternlos", "type": "w"}
    )
    return extension


def make_sternlos(character, civic_modifier=40):
    """Give ``character`` Sternlos and a template with ``civic_modifier``; its
    campaign plays Sternlos (civic stars only show there)."""
    extension = sternlos_extension()
    character.extensions.add(extension)
    if character.campaign_id:
        character.campaign.world_extension = extension
        character.campaign.save()
    template = Template.objects.create(
        name_de="Bürger Basis",
        category=TemplateCategory.objects.create(name_de="Leben", sort_order=1),
    )
    TemplateModifier.objects.create(
        template=template, aspect="base_civic_score", aspect_modifier=civic_modifier
    )
    character.charactertemplate_set.create(template=template)
    return Character.objects.get(pk=character.pk)


class CivicTokenTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.character = make_sternlos(self.character)
        self.token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            character=self.character,
            data={"shape": "round", "civic": {"score": 40, "stars": 2}},
        )

    def committed(self, change):
        """Run ``change``, commit, and return the sent ``(group, message)``s."""
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            change()
        return [(c.args[0], c.args[1]) for c in group_send.call_args_list]

    def civic(self):
        self.token.refresh_from_db()
        return self.token.data.get("civic")

    def test_a_sternlos_token_starts_with_its_civic_score(self):
        for kind in (KIND_CHARACTER, KIND_NPC):
            with self.subTest(kind=kind):
                data = token_defaults(kind, self.character)["data"]
                self.assertEqual(data["civic"], {"score": 40, "stars": 2})

        other = Character.objects.get(name="Other character")
        self.assertNotIn("civic", token_defaults(KIND_CHARACTER, other)["data"])
        foe = Foe.objects.create(
            name_de="Drohne", health=4, type=FoeType.objects.create(name_de="Technik")
        )
        self.assertNotIn("civic", token_defaults("world_foe", foe)["data"])

    def test_the_stepper_updates_and_broadcasts_the_tokens(self):
        sent = self.committed(lambda: self.character.modify_civic_score(5))

        self.assertEqual(self.civic(), {"score": 45, "stars": 3})
        self.assertEqual(
            [group for group, _message in sent],
            [self.table.gm_group, self.table.players_group],
        )
        for _group, message in sent:
            self.assertEqual(
                message["object"]["data"]["civic"], {"score": 45, "stars": 3}
            )
        # Unrated at 0.
        self.committed(lambda: self.character.modify_civic_score(-50))
        self.assertEqual(self.civic(), {"score": 0, "stars": 0})

    def test_a_step_on_a_stale_character_syncs_the_saved_score(self):
        stale = Character.objects.get(pk=self.character.pk)
        self.committed(lambda: self.character.modify_civic_score(5))
        self.assertEqual(self.civic(), {"score": 45, "stars": 3})

        self.committed(lambda: stale.modify_civic_score(-5))

        # From the stored 45, not the stale 40.
        self.assertEqual(self.civic(), {"score": 40, "stars": 2})
        self.assertEqual(Character.objects.get(pk=stale.pk).civic_score, 40)

    def test_a_full_save_updates_the_tokens_too(self):
        # As the MCP writes civic_score together with other fields.
        def change():
            self.character.set_civic_score(81)
            self.character.size = 170
            self.character.save()

        self.committed(change)
        self.assertEqual(self.civic(), {"score": 81, "stars": 5})

    def test_a_health_change_fills_in_a_missing_civic_score(self):
        self.token.data = {"shape": "round"}
        self.token.save()
        self.committed(lambda: self.character.modify_health("wound"))
        self.assertEqual(self.civic(), {"score": 40, "stars": 2})

    def test_characters_without_sternlos_get_no_stars(self):
        other = Character.objects.get(name="Other character")
        token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            character=other,
            data={"shape": "round", "health": {"value": 6, "max": 6}},
        )
        sent = self.committed(lambda: other.modify_civic_score(20))
        token.refresh_from_db()
        self.assertNotIn("civic", token.data)
        self.assertEqual(sent, [])

    def test_no_client_patch_writes_the_civic_score(self):
        operations.update_object(
            self.table,
            str(self.token.pk),
            {"data": {"civic": {"score": 100, "stars": 5}, "shape": "square"}},
        )
        self.assertEqual(self.civic(), {"score": 40, "stars": 2})
        self.assertEqual(self.token.data["shape"], "square")

        new = operations.create_object(
            self.table,
            self.gm,
            TableObject.KIND_TOKEN,
            {
                "character_id": self.character.pk,
                "data": {"civic": {"score": 100, "stars": 5}},
            },
        )
        self.assertEqual(new.data["civic"], {"score": 40, "stars": 2})

    def test_players_see_the_stars(self):
        self.assertEqual(
            self.token.as_dict()["data"]["civic"], {"score": 40, "stars": 2}
        )


class TemplateChangeSyncTests(TestCase):
    """A template or quirk added or removed syncs the character's tokens:
    max health and civic score come from their modifiers."""

    def setUp(self):
        create_table_world(self)
        # Committed (its template sync has run), as before any request.
        with self.captureOnCommitCallbacks(execute=True):
            self.character = make_sternlos(self.character)
        self.token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            character=self.character,
            data=token_defaults(KIND_CHARACTER, self.character)["data"],
        )
        category = TemplateCategory.objects.create(name_de="Status", sort_order=2)
        self.premium = Template.objects.create(name_de="Premium", category=category)
        TemplateModifier.objects.create(
            template=self.premium, aspect="base_civic_score", aspect_modifier=50
        )
        TemplateModifier.objects.create(
            template=self.premium, aspect="base_max_health", aspect_modifier=2
        )

    def committed(self, change):
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            change()
        return [(c.args[0], c.args[1]) for c in group_send.call_args_list]

    def data(self):
        self.token.refresh_from_db()
        return self.token.data

    def test_adding_and_removing_a_template_syncs_civic_and_max_health(self):
        before = self.data()["health"]
        sent = self.committed(
            lambda: self.character.charactertemplate_set.create(template=self.premium)
        )
        self.assertEqual(self.data()["civic"], {"score": 90, "stars": 5})
        self.assertEqual(self.data()["health"]["max"], before["max"] + 2)
        self.assertEqual(
            [group for group, _message in sent],
            [self.table.gm_group, self.table.players_group],
        )

        self.committed(
            lambda: self.character.charactertemplate_set.filter(
                template=self.premium
            ).delete()
        )
        self.assertEqual(self.data()["civic"], {"score": 40, "stars": 2})
        self.assertEqual(self.data()["health"]["max"], before["max"])

    def test_a_quirk_counts_too(self):
        from apps.horror.models import Quirk, QuirkCategory, QuirkModifier

        quirk = Quirk.objects.create(
            name_de="Angepasst", category=QuirkCategory.objects.create(name_de="K")
        )
        QuirkModifier.objects.create(
            quirk=quirk, aspect="base_civic_score", aspect_modifier=-40
        )
        self.committed(lambda: self.character.characterquirk_set.create(quirk=quirk))
        self.assertEqual(self.data()["civic"], {"score": 0, "stars": 0})

    def test_several_rows_in_one_transaction_sync_once(self):
        other = Template.objects.create(
            name_de="Anderes",
            category=TemplateCategory.objects.create(name_de="X", sort_order=3),
        )

        def change():
            with transaction.atomic():
                self.character.charactertemplate_set.create(template=self.premium)
                self.character.charactertemplate_set.create(template=other)

        with (
            mock.patch("apps.table.signals.sync_token_health") as sync,
            self.captureOnCommitCallbacks(execute=True),
        ):
            change()
        self.assertEqual(sync.call_count, 1)

        # The next change queues its own sync.
        with (
            mock.patch("apps.table.signals.sync_token_health") as sync,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.character.charactertemplate_set.filter(template=other).delete()
        self.assertEqual(sync.call_count, 1)

    def test_an_edited_row_and_other_saves_queue_nothing(self):
        row = self.character.charactertemplate_set.get()
        with self.captureOnCommitCallbacks() as callbacks:
            row.save()
        self.assertFalse(
            [
                c
                for c in callbacks
                if getattr(c, "__module__", "") == "apps.table.signals"
            ]
        )

    def test_master_plot_tables_take_the_civic_score_but_keep_their_health(self):
        from apps.plots.models import Plot

        plot = Plot.objects.create(
            name="Feldversuch",
            created_by=self.gm,
            epoch_extension=self.campaign.epoch_extension,
            world_extension=self.campaign.world_extension,
        )
        master = Table.objects.create(plot=plot, name="Vorlage")
        token = TableObject.objects.create(
            table=master,
            kind=TableObject.KIND_TOKEN,
            character=self.character,
            data={"health": {"value": 1, "max": 99}},
        )
        self.committed(
            lambda: self.character.charactertemplate_set.create(template=self.premium)
        )
        token.refresh_from_db()
        self.assertEqual(token.data["civic"], {"score": 90, "stars": 5})
        self.assertEqual(token.data["health"], {"value": 1, "max": 99})

    def test_an_undone_delete_or_a_paste_gets_the_civic_score_from_the_character(self):
        # The client sends the old object, with its links and (stripped) data.
        new = operations.create_object(
            self.table,
            self.gm,
            TableObject.KIND_TOKEN,
            {
                "character_id": self.character.pk,
                "x": 10,
                "y": 10,
                "data": {
                    "shape": "round",
                    "health": {"value": 3, "max": 6},
                    "civic": {"score": 5, "stars": 1},
                },
            },
        )
        self.assertEqual(new.data["civic"], {"score": 40, "stars": 2})


class SyncCharacterTokensCommandTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.character = make_sternlos(self.character)
        self.other = Character.objects.get(name="Other character")
        self.tokens = [
            TableObject.objects.create(
                table=self.table,
                kind=TableObject.KIND_TOKEN,
                character=character,
                data={"shape": "round", "health": {"value": 2, "max": 6}},
            )
            for character in (self.character, self.character, self.other)
        ]

    def run_command(self, *args):
        out = StringIO()
        with (
            mock.patch("apps.table.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            call_command("sync_character_tokens", *args, stdout=out)
        return out.getvalue().strip(), group_send.call_count

    def data(self, token):
        token.refresh_from_db()
        return token.data

    def test_dry_run_counts_and_changes_nothing(self):
        modified = Character.objects.get(pk=self.character.pk).modified_at
        out, sends = self.run_command("--extension", "project2070", "--dry-run")

        self.assertEqual(out, "1 characters with 2 tokens: 2 tokens would change.")
        self.assertEqual(sends, 0)
        self.assertNotIn("civic", self.data(self.tokens[0]))
        self.assertEqual(
            Character.objects.get(pk=self.character.pk).modified_at, modified
        )

    def test_run_writes_civic_only_and_is_idempotent(self):
        modified = Character.objects.get(pk=self.character.pk).modified_at
        out, sends = self.run_command("--extension", "project2070")

        self.assertEqual(out, "1 characters with 2 tokens: 2 tokens changed.")
        self.assertEqual(sends, 4)  # two tokens, GM and players each
        for token in self.tokens[:2]:
            data = self.data(token)
            self.assertEqual(data["civic"], {"score": 40, "stars": 2})
            # Health set by hand on the table stays.
            self.assertEqual(data["health"], {"value": 2, "max": 6})
        self.assertNotIn("civic", self.data(self.tokens[2]))
        self.assertEqual(
            Character.objects.get(pk=self.character.pk).modified_at, modified
        )

        out, sends = self.run_command("--extension", "project2070")
        self.assertEqual(out, "1 characters with 2 tokens: 0 tokens changed.")
        self.assertEqual(sends, 0)

    def test_health_option_brings_every_token_to_its_character(self):
        out, _sends = self.run_command("--health")

        self.assertEqual(out, "2 characters with 3 tokens: 3 tokens changed.")
        for token in self.tokens:
            self.assertEqual(self.data(token)["health"], {"value": 6, "max": 6})
