"""The token sources (``providers.tokens``): the picker's kinds, entries and filters,
records, placing through Taflor, pet health write-back, policies and the foe meta.

Ported from the retired apps/table tests test_sources, test_world_foes, test_plot_foes,
test_vehicle_tokens and test_pets (their source and placing parts)."""

from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import translation
from taflor_server import api, shaping
from taflor_server.host import SourceBadge, SourceRef
from taflor_server.operations import TOKEN_SIZE
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until

from apps.characters.models import Character
from apps.table_phasesix.host import PhaseSixHost
from apps.table_phasesix.providers import tokens as sources
from apps.table_phasesix.providers.tokens import PhaseSixTokens, extend_object
from apps.table_phasesix.tests.token_fixtures import (
    character,
    create_sources,
    place,
    ref,
)
from apps.table_phasesix.tests.utils import TableObject, image_bytes


class TokenSourceTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_sources(cls)

    def setUp(self):
        # Foe names come in the active language.
        self.enterContext(translation.override("de"))
        self.provider = PhaseSixTokens()

    def entries(self, table=None, query="", kind=None, filters=None):
        return self.provider.list(
            table or self.table, self.gm, query, kind, filters or {}
        )

    def names(self, entries, group=None):
        return [e.name for e in entries if group is None or e.group == group]


class PickerTests(TokenSourceTestCase):
    def test_the_host_offers_the_provider(self):
        providers = PhaseSixHost().token_providers(self.table)
        self.assertEqual([p.id for p in providers], ["phasesix"])

    def test_a_campaign_table_lists_its_sources_by_kind(self):
        kinds = self.provider.kinds(self.table)
        self.assertEqual(
            [k.id for k in kinds],
            ["character", "npc", "pet", "vehicle", "plot_foe", "world_foe"],
        )
        self.assertEqual(
            [f.id for f in kinds[-1].filters], ["role", "tier"], "foe filters"
        )
        entries = self.entries()
        by_group = {
            group: self.names(entries, group)
            for group in ("character", "npc", "pet", "vehicle", "plot_foe", "world_foe")
        }
        self.assertEqual(
            by_group,
            {
                "character": ["Player character"],
                "npc": ["Innkeeper"],
                "pet": ["Rex"],
                # The stranger's bike is no vehicle of this table.
                # By their characters' names: the Innkeeper's truck first.
                "vehicle": ["Die Fuhre", "Stadtauto (Player character)"],
                "plot_foe": ["Augura"],
                # In scope, not on the plot; the Wyvern, Wolf and Imp are out of scope.
                "world_foe": ["Ghul", "Krake", "Seeschlange"],
            },
        )
        npc = next(e for e in entries if e.group == "npc")
        self.assertEqual(npc.ref.kind, "character")
        pet = next(e for e in entries if e.group == "pet")
        self.assertEqual(
            (pet.ref.kind, pet.detail, pet.health), ("pet", "Player character", (3, 5))
        )
        serpent = next(e for e in entries if e.name == "Seeschlange")
        self.assertEqual(
            (serpent.ref, serpent.type, serpent.health),
            (ref(self.serpent), "Bestien", (12, 12)),
        )
        # Role and tier as the picker's badges, translated.
        self.assertEqual(
            serpent.badges,
            (
                SourceBadge("Solo"),
                SourceBadge("Stufe 3", title="Stufe 3 von 4", meter=(3, 4)),
            ),
        )
        self.assertTrue(all(badge.problem() is None for badge in serpent.badges))

    def test_a_foe_hidden_in_the_world_is_offered_only_where_it_is_in_play(self):
        for foe in (self.ghoul, self.augura):
            foe.hidden_in_worlds.add(self.campaign.world_extension)

        entries = self.entries()

        self.assertEqual(self.names(entries, "world_foe"), ["Krake", "Seeschlange"])
        # On the plot, and Rex, a Ghoul the player's character has.
        self.assertEqual(self.names(entries, "plot_foe"), ["Augura"])
        self.assertEqual(self.names(entries, "pet"), ["Rex"])

    def test_a_master_table_offers_pregens_npcs_and_no_pets(self):
        kinds = [k.id for k in self.provider.kinds(self.master_table)]
        self.assertNotIn("pet", kinds)
        entries = self.entries(self.master_table)
        self.assertEqual(self.names(entries, "character"), ["Pregen"])
        self.assertEqual(self.names(entries, "npc"), ["Butler"])
        self.assertEqual(self.names(entries, "pet"), [])

    def test_search_and_filters_narrow_and_bad_values_filter_nothing(self):
        all_world = self.names(self.entries(kind="world_foe"))
        cases = {
            "role": ({"role": "solo"}, ["Seeschlange"]),
            "tier as text": ({"tier": "1"}, ["Ghul"]),
            "tier as int": ({"tier": 3}, ["Seeschlange"]),
            "superscript two": ({"tier": "²"}, all_world),
            "long number": ({"tier": "99999999999"}, all_world),
            "out of range": ({"tier": "9"}, all_world),
            "bool": ({"tier": True}, all_world),
            "unknown role": ({"role": "boss'; --"}, all_world),
            "not a dict": ("tier=1", all_world),
        }
        for label, (filters, expected) in cases.items():
            with self.subTest(label):
                self.assertEqual(
                    self.names(
                        self.provider.list(
                            self.table, self.gm, "", "world_foe", filters
                        )
                    ),
                    expected,
                )
        with self.subTest("search in either language"):
            self.assertEqual(self.names(self.entries(query="kraken")), ["Krake"])
            self.assertEqual(self.names(self.entries(query="krake")), ["Krake"])
        with self.subTest("a pet by its foe's name"):
            self.assertEqual(
                self.names(self.entries(query="ghul", kind="pet")), ["Rex"]
            )


class RecordTests(TokenSourceTestCase):
    def data(self, source, table=None):
        """What a new token of ``source`` starts with (``initial_data``)."""
        return self.provider.initial_data(table or self.table, ref(source))

    def test_records_by_kind(self):
        character = self.provider.resolve(self.table, ref(self.character))
        # The start data comes only from initial_data, not with every record.
        self.assertEqual(character.data, {})
        self.assertEqual(character.owner_user_ids, (self.player.pk,))
        self.assertEqual(character.frame_user_id, self.player.pk)
        self.assertEqual(
            set(character.mirrored_keys), {"health", "status_effects", "civic"}
        )
        self.assertTrue(character.reveals_fog)
        self.assertEqual(self.data(self.character)["border"]["color"], "#3d8bfd")
        self.assertIn("health", self.data(self.character))

        npc = self.provider.resolve(self.table, ref(self.npc))
        self.assertEqual((npc.owner_user_ids, npc.frame_user_id), ((), None))
        self.assertEqual(self.data(self.npc)["border"]["color"], "#adb5bd")

        pet = self.provider.resolve(self.table, ref(self.pet))
        self.assertEqual(pet.owner_user_ids, (self.player.pk,))
        self.assertEqual(self.data(self.pet)["health"], {"value": 3, "max": 5})
        self.assertIn("protection_used", self.data(self.pet))
        self.assertEqual(set(pet.mirrored_keys), {"health", "protection_used"})

        car = self.provider.resolve(self.table, ref(self.car))
        truck = self.provider.resolve(self.table, ref(self.truck))
        self.assertEqual((car.footprint, truck.footprint), ((3, 2), (5, 3)))
        self.assertEqual(car.owner_user_ids, (self.player.pk,))
        # An NPC's vehicle is the GM's to move, as the NPC.
        self.assertEqual(truck.owner_user_ids, ())
        self.assertEqual(self.data(self.car)["shape"], "square")

        foe = self.provider.resolve(self.table, ref(self.serpent))
        # The initiative comes only on its own (``initiative``), for the combat: its
        # dexterity in exploding d6, ties on it; entered by hand where the campaign rolls
        # with real dice. A character's is its quickness, a vehicle has none.
        self.assertEqual(
            [r.initiative for r in (character, npc, pet, car, foe)], [None] * 5
        )
        spec = self.provider.initiative(self.table, ref(self.serpent))
        self.assertEqual(
            (spec.expression, spec.tiebreak),
            (f"{self.serpent.dexterity}d6", (self.serpent.dexterity,) * 2),
        )
        self.assertEqual(
            self.provider.initiative(self.table, ref(self.character)).label,
            "Initiative (Schnelligkeit W6)",
        )
        self.assertIsNone(self.provider.initiative(self.table, ref(self.car)))
        self.campaign.roll_on_site = False
        self.campaign.save()
        self.assertTrue(self.provider.initiative(self.table, ref(self.serpent)).manual)
        self.assertEqual(self.data(self.serpent)["health"], {"value": 12, "max": 12})
        self.assertEqual((foe.owner_user_ids, foe.mirrored_keys), ((), ()))

        # Only characters reveal fog (user decision): pets, vehicles and foes don't.
        self.assertEqual(
            [r.reveals_fog for r in (character, pet, car, foe)],
            [True, False, False, False],
        )

    def test_a_cold_state_resolves_no_initiative(self):
        """A table's state resolves each source without its initiative (Taflor 0.8.0,
        ``initiative(table, ref)``), so it reads no character's attributes. The combat
        asks for it when a token joins. Five tokens: 11 queries, 13 before."""
        tokens = [
            place(self.table, record, self.gm)
            for record in (self.character, self.npc, self.pet, self.serpent, self.ghoul)
        ]
        cache.clear()
        with (
            mock.patch.object(
                sources, "initiative_of", wraps=sources.initiative_of
            ) as initiative,
            CaptureQueriesContext(connection) as queries,
        ):
            api.snapshot(self.table)
        self.assertEqual(initiative.call_count, 0)
        self.assertFalse(
            [q for q in queries.captured_queries if "characterattribute" in q["sql"]]
        )
        self.assertLessEqual(len(queries), 11)
        with mock.patch.object(
            sources, "initiative_of", wraps=sources.initiative_of
        ) as initiative:
            api.add_combatant(self.table, tokens[0].pk)
        self.assertEqual(initiative.call_args.args[0], self.character)

    def test_a_master_tables_pregen_has_no_owner_and_its_health_is_the_tables(self):
        pregen = self.provider.resolve(self.master_table, ref(self.pregen))
        self.assertEqual(pregen.owner_user_ids, ())
        self.assertEqual(set(pregen.mirrored_keys), {"status_effects", "civic"})
        # Its health is only the starting value.
        self.assertIn("health", self.data(self.pregen, self.master_table))

    def test_a_claimed_pregen_is_its_players_character(self):
        """A pregen a player took from the campaign's plot keeps ``is_pregen`` and is
        their player character on the campaign's tables: its tokens and its pets' are
        theirs (owner, frame, fog), also when placed after the claim (HGF2)."""
        claimer = get_user_model().objects.create_user("table-claimer")
        pregen = character(
            self,
            "Claimed pregen",
            self.gm,
            plot=self.campaign.get_or_create_plot(),
            is_pregen=True,
        )
        pregen.claim(claimer)
        pregen.refresh_from_db()
        self.assertTrue(pregen.is_pregen)
        pet = pregen.characterfoe_set.create(foe=self.ghoul, name="Bello")

        record = self.provider.resolve(self.table, ref(pregen))
        self.assertEqual(record.owner_user_ids, (claimer.pk,))
        self.assertEqual(record.frame_user_id, claimer.pk)
        self.assertTrue(record.reveals_fog)
        self.assertEqual(
            self.provider.resolve(self.table, ref(pet)).owner_user_ids, (claimer.pk,)
        )
        self.assertIn(
            "Claimed pregen",
            self.names(self.provider.list(self.table, self.gm, "", "character", {})),
        )
        token = place(self.table, pregen, self.gm)
        self.assertTrue(shaping.controls(token, claimer))
        self.assertFalse(shaping.controls(token, self.player))

    def test_sources_outside_the_table_are_unknown(self):
        refused = {
            "a stranger's vehicle": ref(self.bike),
            "a foe of another world": ref(self.wyvern),
            "a foe without extension": ref(self.wolf),
            "another campaign's homebrew": ref(self.imp),
            "the campaign's character at the master table": ref(self.character),
            "the master's pregen at the campaign table": ref(self.pregen),
            "a malformed id": SourceRef("phasesix", "character", "²"),
            "an unknown kind": SourceRef("phasesix", "handout", str(self.character.pk)),
            "another provider": SourceRef("other", "character", str(self.character.pk)),
        }
        tables = {"the master's pregen at the campaign table": self.table}
        for label, source in refused.items():
            with self.subTest(label):
                table = tables.get(
                    label, self.master_table if "master table" in label else self.table
                )
                with self.assertRaises(LookupError):
                    self.provider.resolve(table, source)
                with self.assertRaises(LookupError):
                    self.provider.initial_data(table, source)
                with self.assertRaises(LookupError):
                    self.provider.initiative(table, source)
        with self.subTest("a pet at the master table"):
            with self.assertRaises(LookupError):
                self.provider.resolve(self.master_table, ref(self.pet))

    def test_the_tokens_of_a_foe_hidden_later_stay_valid(self):
        self.ghoul.image = SimpleUploadedFile("ghoul.png", image_bytes())
        self.ghoul.save()
        place(self.table, self.ghoul)
        world = self.campaign.world_extension
        for foe in (self.ghoul, self.wyvern):
            foe.hidden_in_worlds.add(world)

        for label, table in (
            ("campaign", self.table),
            ("master plot", self.master_table),
        ):
            with self.subTest(label):
                # Not offered any more, but its tokens resolve, copy and fight.
                self.assertNotIn("Ghul", self.names(self.entries(table), "world_foe"))
                record = self.provider.resolve(table, ref(self.ghoul))
                self.assertIsNotNone(record.image_url)
                self.assertIsNotNone(self.provider.initiative(table, ref(self.ghoul)))
                self.assertEqual(
                    api.source_of(place(table, self.ghoul)), ref(self.ghoul)
                )
                # A foe of another world stays unknown.
                with self.assertRaises(LookupError):
                    self.provider.resolve(table, ref(self.wyvern))

    def test_image_is_the_whole_picture_or_none(self):
        self.assertIsNone(
            self.provider.image(self.table, ref(self.serpent), self.gm, 1024)
        )
        self.assertIsNone(
            self.provider.image(self.table, ref(self.wyvern), self.gm, 1024)
        )


class CopyTests(TableSocketTestMixin, TokenSourceTestCase):
    def test_a_copy_takes_the_sources_mirrored_keys_as_they_are_now(self):
        """Taflor copies a token with ``initial_data``'s mirrored keys, not the cached
        record's (which carries no data since 0.7.1)."""
        token = place(self.table, self.character)
        # Not synced (no signals), so only a fresh initial_data knows it.
        Character.objects.filter(pk=self.character.pk).update(health=1)
        gm = self.join(self.gm)
        gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(token.pk)],
                "x": 0,
                "y": 0,
                "request": "copy",
            }
        )
        messages = receive_until(
            gm, lambda got: any(m["type"] == "object.duplicated" for m in got)
        )
        (reply,) = [m for m in messages if m["type"] == "object.duplicated"]
        copy = TableObject.objects.get(pk=reply["ids"][0])
        self.assertEqual(copy.data["health"]["value"], 1)
        self.assertEqual(copy.data["border"], token.data["border"])
        token.refresh_from_db()
        self.assertEqual(token.data["health"]["value"], self.character.health)


class PlacingTests(TokenSourceTestCase):
    def test_placed_tokens_take_their_records(self):
        token = place(self.table, self.character)
        self.assertEqual(token.name, "Player character")
        self.assertEqual(api.source_of(token), ref(self.character))
        self.assertEqual(token.data["health"]["value"], self.character.health)

        first, second = place(self.table, self.serpent), place(self.table, self.serpent)
        self.assertNotEqual(first.pk, second.pk)
        api.update_object(
            self.table, first.pk, {"data": {"health": {"value": 4, "max": 12}}}
        )
        second.refresh_from_db()
        self.assertEqual(second.data["health"], {"value": 12, "max": 12})

        car = place(self.table, self.car)
        cell = TOKEN_SIZE  # no cell under the drop point: the default cell
        self.assertEqual((car.width, car.height), (3 * cell, 2 * cell))

        with self.assertRaises(api.ProtocolError):
            place(self.table, self.bike)

    def test_a_pet_tokens_health_is_its_pets(self):
        token = place(self.table, self.pet)
        api.update_object(
            self.table, token.pk, {"data": {"health": {"value": 99, "max": 1}}}
        )
        self.pet.refresh_from_db()
        token.refresh_from_db()
        self.assertEqual(self.pet.health, 5)
        self.assertEqual(token.data["health"], {"value": 5, "max": 5})

        api.update_object(
            self.table, token.pk, {"data": {"health": {"value": -3, "max": 5}}}
        )
        self.pet.refresh_from_db()
        self.assertEqual(self.pet.health, 0)

        # Once its character left the campaign, the old table can't change the pet.
        self.character.campaign = None
        self.character.save()
        with self.assertRaises(api.ProtocolError):
            api.update_object(
                self.table, token.pk, {"data": {"health": {"value": 2, "max": 5}}}
            )
        self.pet.refresh_from_db()
        self.assertEqual(self.pet.health, 0)

    def test_a_character_tokens_health_set_by_hand_stays_on_the_token(self):
        token = place(self.table, self.character)
        before = self.character.health
        api.update_object(
            self.table, token.pk, {"data": {"health": {"value": 1, "max": 9}}}
        )
        token.refresh_from_db()
        self.character.refresh_from_db()
        self.assertEqual(token.data["health"], {"value": 1, "max": 9})
        self.assertEqual(self.character.health, before)


class PolicyAndMetaTests(TokenSourceTestCase):
    def test_every_mirrored_key_has_a_policy(self):
        keys = {policy.key for policy in sources.POLICIES}
        mirrored = set(sources.CHARACTER_KEYS) | set(sources.PET_KEYS)
        self.assertLessEqual(mirrored | {"hide_status", "hide_civic"}, keys)
        writers = {
            policy.key: policy.writable_by for policy in reversed(sources.POLICIES)
        }
        self.assertEqual(writers["health"], "controller")
        self.assertEqual(
            {writers[key] for key in ("status_effects", "civic", "protection_used")},
            {"server"},
        )
        foe_protection = sources.POLICIES[1]
        self.assertEqual(
            (
                foe_protection.key,
                foe_protection.writable_by,
                foe_protection.visible_to,
                dict(foe_protection.when),
            ),
            ("protection_used", "server", "gm", {"source.kind": "foe"}),
        )

    def test_the_server_writes_a_foe_tokens_spent_protection(self):
        """The foe panel's spend and restore (SW10) go through api.update_object."""
        foe = place(self.table, self.serpent)
        spent = {"normal": 2}
        api.update_object(self.table, foe.pk, {"data": {"protection_used": spent}})
        foe.refresh_from_db()
        self.assertEqual(foe.data["protection_used"], spent)

    def test_a_patch_cannot_set_a_pets_spent_protection(self):
        """A pet token's spent protection mirrors the pet."""
        spent = {"normal": 2}
        pet = place(self.table, self.pet)
        before = pet.data["protection_used"]
        api.update_object(self.table, pet.pk, {"data": {"protection_used": spent}})
        pet.refresh_from_db()
        self.assertEqual(pet.data["protection_used"], before)

    def test_a_foe_token_carries_its_role_and_tier(self):
        foe = place(self.table, self.serpent)
        self.assertEqual(
            extend_object(foe, for_gm=False), {"foe": {"role": "solo", "tier": 3}}
        )
        kraken = place(self.table, self.kraken)
        self.assertEqual(extend_object(kraken, for_gm=True)["foe"]["role"], None)
        self.assertEqual(extend_object(place(self.table, self.character), True), {})
