"""Tokens follow their sources (``signals.tokens``): health, status effects, civic stars,
pet health, what the tables show besides data, and deleted sources.

Ported from the retired apps/table tests test_health_sync, test_civic_tokens, the
civic-gate and live-sync cases of test_token_status and the sync cases of test_pets."""

from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from taflor_server import api

from apps.characters.models import Character, CharacterFoe
from apps.rules.models import Foe
from apps.table_phasesix.signals.tokens import sync_tokens
from apps.table_phasesix.tests.token_fixtures import (
    BLEEDING,
    create_sources,
    create_status_effects,
    make_sternlos,
    place,
    ref,
    sent_tokens,
)
from apps.table_phasesix.tests.utils import TableObject, make_table


class TokenSyncTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_sources(cls)
        create_status_effects(cls)

    def committed(self, change):
        """Run ``change``, commit, and return the tokens sent to their tables."""
        with sent_tokens() as sent, self.captureOnCommitCallbacks(execute=True):
            change()
        return sent

    def data(self, token):
        token.refresh_from_db()
        return token.data


class HealthSyncTests(TokenSyncTestCase):
    def test_a_characters_health_follows_on_campaign_tables_only(self):
        token = place(self.table, self.character)
        second = place(make_table(self.campaign, "Second"), self.character)
        master_token = place(self.master_table, self.pregen)
        api.update_object(
            self.master_table,
            master_token.pk,
            {"data": {"health": {"value": 2, "max": 9}}},
        )

        def hurt(character):
            character.health = 1
            character.save()

        sent = self.committed(lambda: hurt(Character.objects.get(pk=self.character.pk)))
        self.assertEqual(self.data(token)["health"]["value"], 1)
        self.assertEqual(self.data(second)["health"]["value"], 1)
        self.assertEqual({t.pk for t in sent}, {token.pk, second.pk})

        # The master plot's table keeps the plot author's health.
        self.committed(lambda: hurt(Character.objects.get(pk=self.pregen.pk)))
        self.assertEqual(self.data(master_token)["health"], {"value": 2, "max": 9})

    def test_a_hand_set_health_stays_until_the_character_changes(self):
        token = place(self.table, self.character)
        api.update_object(
            self.table, token.pk, {"data": {"health": {"value": 1, "max": 9}}}
        )
        character = Character.objects.get(pk=self.character.pk)
        character.name = "Renamed"
        self.assertEqual(self.committed(character.save), [])
        self.assertEqual(self.data(token)["health"], {"value": 1, "max": 9})

        character.health = 3
        self.committed(character.save)
        self.assertEqual(self.data(token)["health"]["value"], 3)

    def test_saves_without_tokens_or_changes_cost_little(self):
        character = Character.objects.get(pk=self.character.pk)
        with self.assertNumQueries(1):
            self.assertEqual(sync_tokens(Character, character.pk), [])
        place(self.table, self.character)
        with self.captureOnCommitCallbacks() as callbacks:
            character.save(update_fields=["name"])
        # (The search index's callback is not ours.)
        self.assertFalse(
            [
                c
                for c in callbacks
                if c.__module__ == "apps.table_phasesix.signals.tokens"
            ]
        )

        # Reading the source and the table's scope costs the same with one token on a
        # table as with three (each further table costs its scope and lock).
        def queries():
            character.health += 1
            Character.objects.filter(pk=character.pk).update(health=character.health)
            with CaptureQueriesContext(connection) as context, sent_tokens():
                sync_tokens(Character, character.pk, {"health"})
            # Taflor's sync_source saves each changed token on its own.
            return len(
                [
                    q
                    for q in context.captured_queries
                    if not q["sql"].startswith(f'UPDATE "{TableObject._meta.db_table}"')
                ]
            )

        one = queries()
        place(self.table, self.character)
        place(self.table, self.character)
        self.assertEqual(queries(), one)

    def test_a_pets_health_and_protection_follow_on_campaign_tables(self):
        token = place(self.table, self.pet)
        pet = CharacterFoe.objects.get(pk=self.pet.pk)
        pet.health = 1
        sent = self.committed(pet.save)
        self.assertEqual(self.data(token)["health"], {"value": 1, "max": 5})
        self.assertEqual([t.pk for t in sent], [token.pk])


class StatusAndCivicSyncTests(TokenSyncTestCase):
    def test_status_effects_follow_and_the_last_one_removes_the_key(self):
        token = place(self.table, self.character)
        self.committed(
            lambda: self.character.characterstatuseffect_set.create(
                status_effect=self.bleeding, base_value=1
            )
        )
        self.assertEqual(self.data(token)["status_effects"], [{**BLEEDING, "value": 1}])

        row = self.character.characterstatuseffect_set.get()
        row.base_value = 2
        self.committed(row.save)
        self.assertEqual(self.data(token)["status_effects"], [BLEEDING])

        self.committed(row.delete)
        self.assertNotIn("status_effects", self.data(token))
        self.assertIn("health", self.data(token))

    def test_changes_in_one_transaction_sync_once(self):
        token = place(self.table, self.character)

        def several():
            with transaction.atomic():
                for value in (1, 2):
                    self.character.characterstatuseffect_set.create(
                        status_effect=self.bleeding, base_value=value
                    )

        with self.captureOnCommitCallbacks() as callbacks:
            several()
        self.assertEqual(len(callbacks), 1)
        with sent_tokens() as sent, self.captureOnCommitCallbacks(execute=True):
            for callback in callbacks:
                callback()
        self.assertEqual([t.pk for t in sent], [token.pk])
        self.assertEqual(len(self.data(token)["status_effects"]), 2)

    def test_civic_stars_show_only_where_sternlos_is_played(self):
        character = make_sternlos(self.character)
        sternlos_token = place(self.table, character)
        self.assertEqual(self.data(sternlos_token)["civic"], {"score": 40, "stars": 2})
        # The same character on a table of a campaign in another world: no stars.
        npc = make_sternlos(Character.objects.get(pk=self.butler.pk))
        master_token = place(self.master_table, npc)
        self.assertNotIn("civic", self.data(master_token))

        character.civic_score_gained = 20
        self.committed(character.save)
        self.assertEqual(self.data(sternlos_token)["civic"], {"score": 60, "stars": 3})
        self.assertNotIn("civic", self.data(master_token))


class ShownAndRemovedTests(TokenSyncTestCase):
    def test_a_foes_role_change_and_a_hand_over_send_the_tokens_again(self):
        foe_token = place(self.table, self.serpent)
        character_token = place(self.table, self.character)
        pet_token = place(self.table, self.pet)

        foe = Foe.objects.get(pk=self.serpent.pk)
        foe.role = "minion"
        self.assertEqual([t.pk for t in self.committed(foe.save)], [foe_token.pk])

        character = Character.objects.get(pk=self.character.pk)
        character.created_by = self.gm
        sent = self.committed(character.save)
        self.assertEqual({t.pk for t in sent}, {character_token.pk, pet_token.pk})
        shape = api.shape_objects(self.table, [character_token], for_gm=True)[0]
        self.assertEqual(
            shape["owner"], {"user_ids": [self.gm.pk], "frame_user_id": self.gm.pk}
        )

    def test_a_deleted_source_unlinks_its_tokens_which_keep_their_data(self):
        cases = {
            # The vehicle before its NPC, whose deletion takes it along.
            "vehicle": self.truck,
            "character": self.npc,
            "pet": self.pet,
            "foe": self.kraken,
        }
        for label, record in cases.items():
            with self.subTest(label):
                token = place(self.table, record)
                data = dict(self.data(token))
                source = ref(record)
                record.delete()
                token.refresh_from_db()
                self.assertIsNone(api.source_of(token))
                self.assertEqual(token.data, data)
                self.assertFalse(api.objects_with_source(source).exists())
