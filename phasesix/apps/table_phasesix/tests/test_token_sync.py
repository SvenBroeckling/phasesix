"""Tokens follow their sources (``signals.tokens``): health, status effects, civic stars,
pet health, what the tables show besides data, and deleted sources.

Ported from the retired apps/table tests test_health_sync, test_civic_tokens, the
civic-gate and live-sync cases of test_token_status and the sync cases of test_pets."""

from unittest import mock

from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import translation
from taflor_server import api

from apps.characters.models import Character, CharacterFoe, CharacterVehicle
from apps.rules.models import Foe
from apps.table_phasesix.signals.tokens import (
    everywhere,
    placed_language,
    sync_tokens,
)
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
        self.committed(character.save)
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


class RenameTests(TokenSyncTestCase):
    """Tokens take their source's new name (``api.rename_source``, Taflor 1.4)."""

    def renamed(self, change):
        """Run ``change`` and commit; return the ``api.rename_source`` calls."""
        with mock.patch.object(
            api, "rename_source", wraps=api.rename_source
        ) as rename_source:
            self.committed(change)
        return rename_source.call_args_list

    def name(self, token):
        token.refresh_from_db()
        return token.name

    def test_a_renamed_character_renames_its_tokens_and_its_vehicles(self):
        token = place(self.table, self.character)
        numbered = place(self.table, self.character, name="Player character 2")
        by_hand = place(self.table, self.character, name="The boss")
        car = place(self.table, self.car)
        truck = place(self.table, self.truck)
        character = Character.objects.get(pk=self.character.pk)
        character.name = "Tilda"

        calls = self.renamed(character.save)
        self.assertIn(
            mock.call(ref(self.character), "Tilda", old="Player character"), calls
        )
        self.assertEqual(self.name(token), "Tilda")
        self.assertEqual(self.name(numbered), "Tilda 2")
        # The source's name wins over one given by hand.
        self.assertEqual(self.name(by_hand), "Tilda")
        # A vehicle without a name of its own is called after its character; the NPC's
        # truck has its own name.
        self.assertEqual(self.name(car), "Stadtauto (Tilda)")
        self.assertEqual(self.name(truck), "Die Fuhre")
        self.assertEqual(len(calls), 2)

    def test_a_pet_and_a_vehicle_follow_their_own_names(self):
        pet = place(self.table, self.pet)
        car = place(self.table, self.car)

        record = CharacterFoe.objects.get(pk=self.pet.pk)
        record.name = "Fang"
        self.assertEqual(
            self.renamed(record.save), [mock.call(ref(self.pet), "Fang", old="Rex")]
        )
        self.assertEqual(self.name(pet), "Fang")
        # Without a name of its own a pet is called after its foe.
        record.name = ""
        with translation.override("en"):
            self.renamed(record.save)
        self.assertEqual(self.name(pet), "Ghoul")

        vehicle = CharacterVehicle.objects.get(pk=self.car.pk)
        vehicle.name = "Lightning"
        self.renamed(vehicle.save)
        self.assertEqual(self.name(car), "Lightning")
        vehicle.name = ""
        self.renamed(vehicle.save)
        self.assertEqual(self.name(car), "Stadtauto (Player character)")

    def test_a_foe_renames_in_the_language_its_tokens_were_placed_in(self):
        with translation.override("en"):
            token = place(self.table, self.ghoul)
            numbered = place(self.table, self.ghoul, name="Ghoul 3")
            stray = CharacterFoe.objects.create(
                character=self.character, foe=self.ghoul, health=5, max_health=5
            )
            stray_token = place(self.table, stray)
        self.assertEqual(self.name(token), "Ghoul")
        self.assertEqual(self.name(stray_token), "Ghoul")

        foe = Foe.objects.get(pk=self.ghoul.pk)
        with translation.override("de"):
            # The German name changes, the English one the tokens carry doesn't.
            foe.name_de = "Gruftghul"
            self.assertEqual(self.renamed(foe.save), [])
            self.assertEqual(self.name(token), "Ghoul")

            foe.name_en = "Ghast"
            calls = self.renamed(foe.save)
        self.assertIn(mock.call(ref(self.ghoul), "Ghast", old="Ghoul"), calls)
        self.assertEqual(self.name(token), "Ghast")
        self.assertEqual(self.name(numbered), "Ghast 3")
        # The pet without a name of its own is called after its foe; Rex keeps his.
        self.assertEqual(self.name(stray_token), "Ghast")
        self.assertEqual(len(calls), 2)

    def test_tokens_of_a_foe_in_two_languages_keep_their_names(self):
        """A German table and an English one play the same core foe: a German edit
        would give the English tokens the German name without their numbers."""
        second = make_table(self.campaign, "Second")
        stray = CharacterFoe.objects.create(
            character=self.character, foe=self.ghoul, health=5, max_health=5
        )
        with translation.override("de"):
            german = place(self.table, self.ghoul)
            german_pet = place(self.table, stray)
        with translation.override("en"):
            first = place(second, self.ghoul, name="Ghoul 1")
            second_ghoul = place(second, self.ghoul, name="Ghoul 2")
            english_pet = place(second, stray)

        foe = Foe.objects.get(pk=self.ghoul.pk)
        foe.name_de = "Gruftghul"
        with translation.override("de"):
            self.assertEqual(self.renamed(foe.save), [])
        self.assertEqual(
            [
                self.name(token)
                for token in (german, german_pet, first, second_ghoul, english_pet)
            ],
            ["Ghul", "Ghul", "Ghoul 1", "Ghoul 2", "Ghoul"],
        )

    def test_a_rolled_back_rename_renames_with_the_next_save(self):
        token = place(self.table, self.character)
        character = Character.objects.get(pk=self.character.pk)
        character.name = "Rolled"
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(RuntimeError), transaction.atomic():
                character.save()
                raise RuntimeError
        self.assertEqual(self.name(token), "Player character")

        self.renamed(character.save)
        self.assertEqual(self.name(token), "Rolled")

    def test_saves_in_one_transaction_rename_once(self):
        token = place(self.table, self.character)
        character = Character.objects.get(pk=self.character.pk)

        def saves():
            with transaction.atomic():
                for name in ("First", "Second", "Third"):
                    character.name = name
                    character.save()

        calls = self.renamed(saves)
        self.assertEqual(
            calls, [mock.call(ref(self.character), "Third", old="Player character")]
        )
        self.assertEqual(self.name(token), "Third")

        # Back to the committed name in the same transaction: nothing to rename.
        def there_and_back():
            with transaction.atomic():
                for name in ("Fourth", "Third"):
                    character.name = name
                    character.save()

        self.assertEqual(self.renamed(there_and_back), [])
        self.assertEqual(self.name(token), "Third")

    def test_a_catalogue_vehicle_renames_the_vehicles_without_a_name(self):
        car = place(self.table, self.car)
        vehicle = self.car.vehicle
        vehicle.name_de = "Kleinwagen"
        self.renamed(vehicle.save)
        self.assertEqual(self.name(car), "Kleinwagen (Player character)")

    def test_the_language_is_the_one_whose_old_name_the_tokens_carry(self):
        old = {"de": "Ghul", "en": "Ghoul"}
        with translation.override("de"):
            self.assertEqual(placed_language(["Ghoul 2", "Boss"], old), "en")
            # Tokens of both languages: none.
            self.assertIsNone(placed_language(["Ghul", "Ghoul 1"], old))
            # An English name the same as the German one is one language.
            self.assertEqual(
                placed_language(["Augura", "Augura 2"], everywhere("Augura")), "de"
            )
            # Renamed by hand: the active language.
            self.assertEqual(placed_language(["Boss"], old), "de")
        with translation.override("en"):
            self.assertEqual(placed_language(["Boss"], old), "en")

    def test_saves_without_a_new_name_or_without_tokens_rename_nothing(self):
        place(self.table, self.character)
        character = Character.objects.get(pk=self.character.pk)

        def saves():
            character.save()
            character.health = 1
            character.save(update_fields=["health"])
            character.name = "Tilda"
            # Not saved with the name: renamed with the next save that has it.
            character.save(update_fields=["health"])

        def ours(callbacks, prefix=("name_saved.", "queue_rename.")):
            return [
                c
                for c in callbacks
                if getattr(c, "__qualname__", "").startswith(prefix)
            ]

        with self.captureOnCommitCallbacks() as callbacks:
            saves()
        self.assertEqual(ours(callbacks), [])
        with self.captureOnCommitCallbacks() as callbacks:
            character.save(update_fields=["name"])
        self.assertEqual(len(ours(callbacks, "queue_rename.")), 1)

        # A source without tokens: no call.
        npc = Character.objects.get(pk=self.npc.pk)
        npc.name = "Landlord"
        self.assertEqual(self.renamed(npc.save), [])
