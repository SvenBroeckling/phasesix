import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import override_settings
from django.urls import reverse
from django.utils import translation

from apps.campaigns.models import Roll
from apps.characters.models import Character, CharacterFoe
from apps.rules.models import Foe, FoeAction
from apps.table import combat
from apps.table.models import Combatant, Table, TableObject
from apps.table.tests.test_dice import fixed_roll
from apps.table.tests.test_foe_panel import (
    DiceRolls,
    FoeBlocks,
    FoePanelFixtures,
    equip_foe,
)
from apps.table.tests.utils import IN_MEMORY_LAYERS


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PetPanelTest(FoePanelFixtures):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.character = Character.objects.get(created_by=cls.player)
        cls.pet = CharacterFoe.objects.create(
            character=cls.character, foe=cls.foe, name="Ash", health=5, max_health=7
        )
        cls.token = TableObject.objects.create(
            table=cls.table,
            kind=TableObject.KIND_TOKEN,
            character_foe=cls.pet,
            data={"health": {"value": 5, "max": 7}},
        )
        cls.action = FoeAction.objects.get(foe=cls.foe)
        cls.other_player = User.objects.create_user("other-player")
        Character.objects.create(
            name="Other",
            created_by=cls.other_player,
            campaign=cls.campaign,
            lineage=cls.character.lineage,
            pronoun=cls.character.pronoun,
            currency_map=cls.character.currency_map,
        )

    def url(self, name, pk=None, **kwargs):
        return reverse(name, kwargs={"pk": pk or self.token.pk, **kwargs})

    def test_pet_panel_shows_the_pets_own_spent_protection_and_features(self):
        normal, fire = equip_foe(self.foe)
        self.pet.spend_protection(normal)
        self.client.force_login(self.player)
        blocks = FoeBlocks(
            self.client.get(self.url("table:pet_panel")).content.decode()
        )
        self.assertEqual(
            blocks.protection, {str(normal.pk): [1, 1], str(fire.pk): [1, 0]}
        )
        self.assertEqual(blocks.features, ["passive", "action", "reaction"])
        self.assertEqual(blocks.rolls_in_features, 0)
        self.assertEqual(blocks.motives, 1)
        # Its owner spends and restores through the pet token, as for a foe token.
        self.assertEqual(
            [control[1] for control in blocks.controls],
            [
                self.url("table:pet_protection_spend", protection_type_pk=normal.pk),
                self.url("table:pet_protection_restore", protection_type_pk=normal.pk),
                self.url("table:pet_protection_spend", protection_type_pk=fire.pk),
                self.url("table:pet_protection_restore_all"),
            ],
        )

    def test_owner_and_gm_open_own_pet_panel(self):
        for user in (self.player, self.gm):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(self.url("table:pet_panel"))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
                self.assertEqual(response.context["pet"], self.pet)
                self.assertEqual(list(response.context["actions"]), [self.action])
                self.assertEqual(response.context["token"], self.token)
                config = self.client.get(
                    reverse("table:detail", kwargs={"pk": self.table.pk})
                ).context["config"]
                self.assertEqual(
                    config["pet_panel_url"].replace("{id}", str(self.token.pk)),
                    self.url("table:pet_panel"),
                )

    def test_other_players_hidden_and_foreign_tokens_are_refused(self):
        url = self.url("table:pet_panel")
        self.assertEqual(self.client.get(url).status_code, 403)
        for user in (self.other_player, self.outsider):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.player)
        self.token.hidden = True
        self.token.save(update_fields=["hidden"])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.gm)
        self.assertEqual(self.client.get(url).status_code, 200)

        nonpet = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, foe=self.foe
        )
        self.assertEqual(
            self.client.get(self.url("table:pet_panel", nonpet.pk)).status_code, 404
        )
        self.assertEqual(
            self.client.get(self.url("table:pet_panel", uuid.uuid4())).status_code, 404
        )
        other_campaign = self.campaign.__class__.objects.create(
            name="Elsewhere",
            created_by=self.outsider,
            world_extension=self.campaign.world_extension,
            epoch_extension=self.campaign.epoch_extension,
            currency_map=self.campaign.currency_map,
        )
        wrong_table = Table.objects.create(campaign=other_campaign, name="Elsewhere")
        wrong_token = TableObject.objects.create(
            table=wrong_table,
            kind=TableObject.KIND_TOKEN,
            character_foe=self.pet,
        )
        self.assertEqual(
            self.client.get(self.url("table:pet_panel", wrong_token.pk)).status_code,
            404,
        )

    @patch("apps.campaigns.consumers._send_to_channel")
    @patch("apps.table.protocol.group_send")
    def test_owner_and_gm_roll_fixed_action_into_pet_log(self, group_send, _channel):
        second = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            character_foe=self.pet,
        )
        url = self.url("table:pet_action_roll", pk=second.pk, action_pk=self.action.pk)
        for user in (self.player, self.gm):
            with (
                self.subTest(user=user.username),
                fixed_roll(4, 2) as rolled,
                self.captureOnCommitCallbacks(execute=True),
            ):
                self.client.force_login(user)
                response = self.client.post(
                    url, {"roll": "999d6", "character": self.other_player.pk}
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["status"], "ok")
                rolled.assert_called_once_with("7d6")
            saved = Roll.objects.get(pk=response.json()["roll_id"])
            self.assertEqual(
                (saved.campaign_id, saved.character_id),
                (self.campaign.pk, self.character.pk),
            )
            self.assertEqual(saved.header, "Ash: Klaue")
            messages = [
                call.args[1]
                for call in group_send.call_args_list
                if call.args[0] == self.table.gm_group
            ]
            self.assertEqual(messages[-1]["character_foe_id"], self.pet.pk)
            self.assertEqual(messages[-1]["character_id"], self.character.pk)
            self.assertEqual(messages[-1]["token_id"], str(second.pk))
            self.assertNotIn("initiative", messages[-1])
        # A long action name is cut to what Roll.header holds, not a 500.
        self.action.name_de = self.action.name_en = "K" * 200
        self.action.save()
        with self.subTest(name="long"), fixed_roll(4, 2):
            response = self.client.post(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                Roll.objects.get(pk=response.json()["roll_id"]).header,
                ("Ash: " + "K" * 200)[:120],
            )

    @patch("apps.campaigns.consumers._send_to_channel")
    @patch("apps.table.protocol.group_send")
    def test_hidden_pet_action_redacts_its_token_id_for_players(
        self, group_send, _channel
    ):
        hidden = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            character_foe=self.pet,
            hidden=True,
        )
        self.client.force_login(self.gm)
        with fixed_roll(4), self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                self.url(
                    "table:pet_action_roll", pk=hidden.pk, action_pk=self.action.pk
                )
            )
        self.assertEqual(response.status_code, 200)
        sent = {call.args[0]: call.args[1] for call in group_send.call_args_list}
        self.assertEqual(sent[self.table.gm_group]["token_id"], str(hidden.pk))
        self.assertIsNone(sent[self.table.players_group]["token_id"])
        self.assertNotIn("initiative", sent[self.table.gm_group])
        self.assertNotIn("initiative", sent[self.table.players_group])

    @patch("apps.campaigns.consumers._send_to_channel")
    @patch("apps.table.protocol.group_send")
    def test_initiative_roll_anchors_on_pet_and_updates_combat(
        self, group_send, _channel
    ):
        with self.captureOnCommitCallbacks(execute=True):
            combat.add(self.table, [str(self.token.pk)], self.player, False)
        self.client.force_login(self.player)
        with fixed_roll(4, 2, 1) as rolled, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url("table:pet_roll", mode="initiative"))
        self.assertEqual(response.status_code, 200)
        rolled.assert_called_once_with("3d6")
        saved = Roll.objects.get(pk=response.json()["roll_id"])
        self.assertEqual(
            (saved.campaign_id, saved.character_id),
            (self.campaign.pk, self.character.pk),
        )
        self.assertEqual(Combatant.objects.get(token=self.token).initiative, 7)
        self.character.refresh_from_db()
        self.assertEqual(self.character.latest_initiative, 0)
        messages = [
            call.args[1]
            for call in group_send.call_args_list
            if call.args[0] == self.table.gm_group
            and call.args[1]["type"] == "dice.rolled"
        ]
        self.assertEqual(messages[-1]["character_foe_id"], self.pet.pk)
        self.assertEqual(messages[-1]["token_id"], str(self.token.pk))
        self.assertTrue(messages[-1]["initiative"])
        self.assertEqual(saved.character_foe, self.pet)

        # Like combat.roll, a second roll keeps the stored initiative.
        with fixed_roll(1, 1, 1), self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url("table:pet_roll", mode="initiative"))
        self.assertEqual(response.json()["status"], "ok")
        self.assertEqual(Combatant.objects.get(token=self.token).initiative, 7)

        # A combat that ended meanwhile is a conflict; the shown roll stays saved.
        Combatant.objects.filter(token=self.token).delete()
        with (
            patch("apps.table.combat.is_combatant", return_value=True),
            fixed_roll(2, 2, 2),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.client.post(self.url("table:pet_roll", mode="initiative"))
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Roll.objects.filter(pk=response.json()["roll_id"]).exists())

    @patch("apps.campaigns.consumers._send_to_channel")
    @patch("apps.table.protocol.group_send")
    def test_owner_and_gm_test_the_pets_attributes_on_its_token(
        self, group_send, _channel
    ):
        # The panel's attribute tiles ask the server to roll; no client dice.
        self.client.force_login(self.player)
        response = self.client.get(self.url("table:pet_panel"))
        self.assertContains(response, "foe-attribute-tiles is-rollable")
        self.assertContains(
            response, '<button type="button" class="foe-attribute-tile', count=3
        )
        for mode in ("strength", "dexterity", "mind"):
            self.assertContains(
                response,
                f'data-action-trigger-url="{self.url("table:pet_roll", mode=mode)}"',
            )
        self.assertEqual(DiceRolls(response.content.decode()).rolls, [])

        # In combat with its initiative stored, which an attribute test keeps.
        with self.captureOnCommitCallbacks(execute=True):
            combat.add(self.table, [str(self.token.pk)], self.player, False)
        Combatant.objects.filter(token=self.token).update(initiative=9)
        with translation.override("de"):
            labels = {
                mode: translation.gettext(label)
                for mode, label in (
                    ("strength", "Strength"),
                    ("dexterity", "Dexterity"),
                    ("mind", "Mind"),
                )
            }
            description = translation.gettext("Attribute test (*%(attribute)s*d6)")
        for user in (self.player, self.gm):
            for mode, dice in (
                ("strength", "5d6"),
                ("dexterity", "3d6"),
                ("mind", "1d6"),
            ):
                with self.subTest(user=user.username, mode=mode):
                    with (
                        fixed_roll(4) as rolled,
                        self.captureOnCommitCallbacks(execute=True),
                    ):
                        self.client.force_login(user)
                        response = self.client.post(
                            self.url("table:pet_roll", mode=mode)
                        )
                    self.assertEqual(response.status_code, 200)
                    rolled.assert_called_once_with(dice)
                    saved = Roll.objects.get(pk=response.json()["roll_id"])
                    self.assertEqual(saved.header, f"Ash: {labels[mode]}")
                    self.assertEqual(
                        saved.description, description % {"attribute": labels[mode]}
                    )
                    self.assertEqual(
                        (saved.campaign_id, saved.character_id, saved.character_foe),
                        (self.campaign.pk, self.character.pk, self.pet),
                    )
                    message = [
                        call.args[1]
                        for call in group_send.call_args_list
                        if call.args[0] == self.table.gm_group
                        and call.args[1]["type"] == "dice.rolled"
                    ][-1]
                    self.assertEqual(message["token_id"], str(self.token.pk))
                    self.assertEqual(message["character_foe_id"], self.pet.pk)
                    self.assertNotIn("initiative", message)
        self.assertEqual(Combatant.objects.get(token=self.token).initiative, 9)

        # Another player may not roll for the pet.
        self.client.force_login(self.other_player)
        self.assertEqual(
            self.client.post(self.url("table:pet_roll", mode="mind")).status_code, 403
        )

    def test_foreign_actions_users_and_methods_cannot_roll(self):
        other_foe = Foe.objects.create(name_en="Other", type=self.foe.type)
        foreign_action = FoeAction.objects.create(
            foe=other_foe, name_en="Bite", skill=3
        )
        nonpet = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_TOKEN, foe=self.foe
        )
        self.client.force_login(self.player)
        self.assertEqual(
            self.client.post(
                self.url("table:pet_action_roll", action_pk=foreign_action.pk)
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(self.url("table:pet_roll", mode="other")).status_code, 404
        )
        self.assertEqual(
            self.client.post(
                self.url(
                    "table:pet_action_roll", pk=nonpet.pk, action_pk=self.action.pk
                )
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(self.url("table:pet_roll", mode="initiative")).status_code,
            405,
        )
        for user in (self.other_player, self.outsider):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.post(
                    self.url("table:pet_roll", mode="initiative")
                )
                self.assertEqual(response.status_code, 403)
                # The table shows the reason as a toast (panel_embed.js).
                self.assertTrue(response.json()["error"])
        self.assertFalse(Roll.objects.exists())

    @patch("apps.table.protocol.group_send")
    def test_health_changes_on_character_foe_and_syncs_token(self, group_send):
        self.client.force_login(self.player)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url("table:pet_health", mode="wound"))
        self.assertEqual(response.json(), {"status": "ok", "health": 4, "max": 7})
        self.pet.refresh_from_db()
        self.token.refresh_from_db()
        self.assertEqual(self.pet.health, 4)
        self.assertEqual(self.token.data["health"], {"value": 4, "max": 7})
        self.assertTrue(
            any(
                call.args[1]["type"] == "object.upserted"
                for call in group_send.call_args_list
            )
        )
        self.client.force_login(self.other_player)
        self.assertEqual(
            self.client.post(self.url("table:pet_health", mode="heal")).status_code, 403
        )
        self.assertEqual(
            self.client.post(
                self.url("table:pet_health", pk=uuid.uuid4(), mode="heal")
            ).status_code,
            404,
        )
        self.client.force_login(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(
                self.client.post(self.url("table:pet_health", mode="heal")).json()[
                    "health"
                ],
                5,
            )
        self.pet.refresh_from_db()
        self.assertEqual(self.pet.health, 5)

    @patch("apps.table.protocol.group_send")
    def test_a_pet_token_follows_its_companions_protection(self, group_send):
        from apps.armory.models import ProtectionType

        normal = ProtectionType.objects.create(name_de="Normal")
        fire = ProtectionType.objects.create(name_de="Feuer")
        self.foe.foeprotection_set.create(protection_type=normal, value=2)
        second = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            character_foe=self.pet,
            data={"health": {"value": 5, "max": 7}},
        )

        def post(user, action, kind=None, pk=None):
            self.client.force_login(user)
            kwargs = {"pk": pk or self.token.pk}
            if kind is not None:
                kwargs["protection_type_pk"] = kind.pk
            name = f"table:pet_protection_{action.replace('-', '_')}"
            with self.captureOnCommitCallbacks(execute=True):
                return self.client.post(reverse(name, kwargs=kwargs))

        # Owner and GM spend on the companion; both its tokens follow, and
        # players see a pet's spent protection.
        response = post(self.player, "spend", normal)
        self.assertEqual(
            response.json()["protection"],
            [{"protection_type": normal.pk, "value": 2, "used": 1, "available": 1}],
        )
        post(self.gm, "spend", normal)
        self.pet.refresh_from_db()
        self.assertEqual(self.pet.protection_used, {str(normal.pk): 2})
        for token in (self.token, second):
            token.refresh_from_db()
            self.assertEqual(token.data["protection_used"], {str(normal.pk): 2})
            self.assertEqual(token.data["health"], {"value": 5, "max": 7})
        player_shapes = [
            call.args[1]["object"]
            for call in group_send.call_args_list
            if call.args[0] == self.table.players_group
        ]
        self.assertEqual(
            player_shapes[-1]["data"]["protection_used"], {str(normal.pk): 2}
        )

        # The companion sidebar's endpoint moves the tokens too.
        group_send.reset_mock()
        self.client.force_login(self.player)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse(
                    "characters:foe_restore_all_protection", kwargs={"pk": self.pet.pk}
                )
            )
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["protection_used"], {})
        self.assertTrue(group_send.called)

        # A kind the foe lacks; another player; a hidden token for its owner.
        self.assertEqual(post(self.gm, "spend", fire).status_code, 400)
        self.assertEqual(post(self.other_player, "spend", normal).status_code, 403)
        self.token.hidden = True
        self.token.save(update_fields=["hidden"])
        response = post(self.player, "restore-all")
        self.assertEqual(response.status_code, 403)
        self.assertTrue(response.json()["error"])
        self.assertEqual(post(self.gm, "restore", normal).status_code, 200)

        # A new token of the pet starts with what its companion has spent.
        from apps.table import sources

        self.pet.refresh_from_db()
        self.pet.spend_protection(normal)
        defaults = sources.token_defaults(sources.KIND_PET, self.pet)
        self.assertEqual(defaults["data"]["protection_used"], {str(normal.pk): 1})

    @patch("apps.table.protocol.group_send")
    def test_a_sync_writes_only_what_changed_at_the_companion(self, _group_send):
        from apps.armory.models import ProtectionType

        normal = ProtectionType.objects.create(name_de="Normal")
        self.foe.foeprotection_set.create(protection_type=normal, value=2)
        # A token whose health differs from its companion's: set by hand
        # before edits on the table were written through
        # (``operations.write_pet_health``), as old tokens may still be.
        self.token.data = {**self.token.data, "health": {"value": 1, "max": 7}}
        self.token.save()

        # A spent point of protection never rewrites the health ...
        with self.captureOnCommitCallbacks(execute=True):
            CharacterFoe.objects.get(pk=self.pet.pk).spend_protection(normal)
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 1, "max": 7})
        self.assertEqual(self.token.data["protection_used"], {str(normal.pk): 1})

        # ... and a health change, which brings that token to the
        # companion's health, never rewrites its protection.
        self.token.data = {**self.token.data, "protection_used": {str(normal.pk): 2}}
        self.token.save()
        with self.captureOnCommitCallbacks(execute=True):
            CharacterFoe.objects.get(pk=self.pet.pk).modify_health("wound")
        self.token.refresh_from_db()
        self.assertEqual(self.token.data["health"], {"value": 4, "max": 7})
        self.assertEqual(self.token.data["protection_used"], {str(normal.pk): 2})

        # A token placed before tokens carried protection gets the
        # companion's from a health change, too.
        self.token.data = {"health": {"value": 4, "max": 7}}
        self.token.save()
        with self.captureOnCommitCallbacks(execute=True):
            CharacterFoe.objects.get(pk=self.pet.pk).modify_health("wound")
        self.token.refresh_from_db()
        self.assertEqual(
            self.token.data,
            {"health": {"value": 3, "max": 7}, "protection_used": {str(normal.pk): 1}},
        )

    def test_the_pet_panel_loads_features_and_protection_once(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from apps.armory.models import ProtectionType

        normal = ProtectionType.objects.create(name_de="Normal")
        self.foe.foeprotection_set.create(protection_type=normal, value=2)
        self.foe.foefeature_set.create(name_de="Rudel", description_de="Zu viert.")
        self.pet.protection_used = {str(normal.pk): 1}
        self.pet.save(update_fields=["protection_used"])
        self.client.force_login(self.player)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.url("table:pet_panel"))
        self.assertEqual(
            [
                (row.protection_type, row.used)
                for row in response.context["protection_rows"]
            ],
            [(normal, 1)],
        )
        self.assertIn(f'data-protection-type="{normal.pk}"', response.content.decode())
        for table in ("rules_foefeature", "rules_foeprotection"):
            with self.subTest(table=table):
                self.assertEqual(
                    sum(f'FROM "{table}"' in query["sql"] for query in queries), 1
                )
        # A foe without protection: the panel's empty rows are taken as they are.
        self.foe.foeprotection_set.all().delete()
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.url("table:pet_panel"))
        self.assertEqual(response.context["protection_rows"], [])
        self.assertEqual(
            sum('FROM "rules_foeprotection"' in query["sql"] for query in queries), 1
        )

    def test_a_pets_motives_are_its_foes_writers_and_game_masters_alone(self):
        """A game master's foe kept as a pet keeps its motives and tactics from
        the players, in the companion sidebar and in the pet panel; a canon
        pet's are public, a player-brewed pet's are its creator's and the
        game master's, and so are those of a foe of the character's own, brewed
        before it joined the campaign
        (``apps.homebrew.visibility.shows_motives``)."""
        motives = "Lures the party into the bog."

        def pet_of(foe, name):
            foe.motives_and_tactics_de = foe.motives_and_tactics_en = motives
            foe.save()
            pet = CharacterFoe.objects.create(
                character=self.character, foe=foe, name=name, health=5, max_health=5
            )
            token = TableObject.objects.create(
                table=self.table, kind=TableObject.KIND_TOKEN, character_foe=pet
            )
            return pet, token

        canon = pet_of(self.foe, "Canon")
        gm_foe = pet_of(
            Foe.objects.create(
                name_de="Moorlicht",
                type=self.foe.type,
                health=5,
                is_homebrew=True,
                homebrew_campaign=self.campaign,
                visible_to_players=True,
                created_by=self.gm,
            ),
            "Moorlicht",
        )
        brewed = pet_of(
            Foe.objects.create(
                name_de="Krähe",
                type=self.foe.type,
                health=5,
                is_homebrew=True,
                homebrew_campaign=self.campaign,
                homebrew_character=self.character,
                created_by=self.player,
            ),
            "Krähe",
        )
        own = pet_of(
            Foe.objects.create(
                name_de="Irrlicht",
                type=self.foe.type,
                health=5,
                is_homebrew=True,
                homebrew_character=self.character,
                created_by=self.player,
            ),
            "Irrlicht",
        )
        readers = {
            "owner": self.player,
            "gm": self.gm,
            "other": self.other_player,
            "anonymous": None,
        }
        expected = {
            "canon": (canon, {"owner", "gm", "other", "anonymous"}),
            "gm foe": (gm_foe, {"gm"}),
            "player-brewed": (brewed, {"owner", "gm"}),
            "the character's own": (own, {"owner", "gm"}),
        }
        for kind, ((pet, token), sees) in expected.items():
            for who, user in readers.items():
                with self.subTest(pet=kind, reader=who):
                    self.client.logout()
                    if user is not None:
                        self.client.force_login(user)
                    sidebar = self.client.get(
                        reverse(
                            "characters:xhr_sidebar",
                            kwargs={"pk": pet.pk, "sidebar_template": "foe"},
                        )
                    )
                    self.assertEqual(sidebar.status_code, 200)
                    self.assertEqual(motives in sidebar.content.decode(), who in sees)
                    # The pet panel is its owner's and the game master's.
                    if who in ("owner", "gm"):
                        panel = self.client.get(self.url("table:pet_panel", token.pk))
                        self.assertEqual(
                            FoeBlocks(panel.content.decode()).motives,
                            int(who in sees),
                        )
