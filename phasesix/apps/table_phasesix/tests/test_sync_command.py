"""``manage.py sync_character_tokens``: brings character tokens up to date with their
characters, as the live sync does. Ported from the command cases of the retired apps/table
tests test_civic_tokens, test_token_status and test_health_sync."""

from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from taflor_server import api

from apps.characters.models import Character
from apps.table_phasesix.tests.token_fixtures import (
    BLEEDING,
    create_sources,
    create_status_effects,
    make_sternlos,
    place,
    sent_tokens,
)


class SyncCharacterTokensTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_sources(cls)
        create_status_effects(cls)

    def run_command(self, *args):
        out = StringIO()
        with sent_tokens(), self.captureOnCommitCallbacks(execute=True):
            call_command("sync_character_tokens", *args, stdout=out)
        return out.getvalue().strip()

    def data(self, token):
        token.refresh_from_db()
        return token.data

    def test_the_command_brings_in_what_the_signals_missed(self):
        character = make_sternlos(self.character)
        token = place(self.table, character)
        master_token = place(self.master_table, self.pregen)
        api.update_object(
            self.table, token.pk, {"data": {"health": {"value": 1, "max": 9}}}
        )
        api.update_object(
            self.master_table,
            master_token.pk,
            {"data": {"health": {"value": 2, "max": 9}}},
        )
        # Changes the signals don't see: a queryset update and a lost civic key.
        Character.objects.filter(pk=character.pk).update(civic_score_gained=20)
        character.characterstatuseffect_set.bulk_create(
            [
                character.characterstatuseffect_set.model(
                    character=character, status_effect=self.bleeding, base_value=2
                )
            ]
        )
        token.data = {k: v for k, v in self.data(token).items() if k != "civic"}
        token.save(update_fields=["data"])

        self.assertEqual(
            self.run_command("--dry-run"),
            "2 characters with 2 tokens: 1 tokens would change.",
        )
        self.assertNotIn("status_effects", self.data(token))

        self.assertEqual(
            self.run_command(), "2 characters with 2 tokens: 1 tokens changed."
        )
        data = self.data(token)
        self.assertEqual(data["status_effects"], [BLEEDING])
        self.assertEqual(data["civic"], {"score": 60, "stars": 3})
        # Health only with --health.
        self.assertEqual(data["health"], {"value": 1, "max": 9})

        with self.subTest("--extension"):
            self.assertEqual(
                self.run_command("--health", "--extension", "nothing"),
                "0 characters with 0 tokens: 0 tokens changed.",
            )

        self.run_command("--health")
        self.assertEqual(self.data(token)["health"]["value"], character.health)
        # The master plot's table keeps its health.
        self.assertEqual(self.data(master_token)["health"], {"value": 2, "max": 9})
