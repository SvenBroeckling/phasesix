"""Civic stars over Sternlos tokens: a character with the world extension
project2070 carries its civic score in ``data.civic`` (``sources.character_civic``),
the server alone writes it, and it follows the character's changes."""

from unittest import mock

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
from apps.table.models import TableObject
from apps.table.sources import KIND_CHARACTER, KIND_NPC, token_defaults
from apps.table.tests.utils import create_table_world


def make_sternlos(character, civic_modifier=40):
    """Give ``character`` Sternlos and a template with ``civic_modifier``."""
    extension, _created = Extension.objects.get_or_create(
        identifier="project2070", defaults={"name_de": "Sternlos", "type": "w"}
    )
    character.extensions.add(extension)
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
