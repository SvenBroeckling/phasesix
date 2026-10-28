import base64

from apps.knowledge.docs import image_url
from apps.knowledge.tests.test_data import DataTestCase
from apps.knowledge.tests.utils import image_bytes
from apps.rules.models import (
    Extension,
    Foe,
    FoeAction,
    FoeResistanceOrWeakness,
    FoeType,
)


class FoeEditTestCase(DataTestCase):
    """``self.user`` created the homebrew foe ``self.foe``; ``self.core`` is core."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.beast = FoeType.objects.create(name_de="Bestie", name_en="Beast")
        cls.undead = FoeType.objects.create(name_de="Untot", name_en="Undead")
        cls.fire = FoeResistanceOrWeakness.objects.create(
            name_de="Feuer", name_en="Fire"
        )
        cls.silver = FoeResistanceOrWeakness.objects.create(
            name_de="Silber", name_en="Silver"
        )
        cls.foe = Foe.objects.create(
            name_de="Aschehund",
            name_en="Ash hound",
            slug="ash-hound",
            type=cls.beast,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
            created_by=cls.user,
        )
        cls.bite = cls.foe.foeaction_set.create(
            name_de="Biss", name_en="Bite", skill=5, effect_de="2 Schaden"
        )
        cls.core = Foe.objects.create(
            name_de="Wolf", slug="wolf", type=cls.beast, health=7
        )
        cls.path = "/foes/ash-hound.md"
        cls.actions = "/foes/ash-hound/actions/"

    def write(self, path, fields, token=None, expect_error=False, lang="en"):
        return self.call(
            "write",
            token=token,
            expect_error=expect_error,
            path=path,
            fields=fields,
            lang=lang,
        )


class FoeDocTest(FoeEditTestCase):
    def test_creator_reads_fields_choices_and_action_links(self):
        text = self.call("read", path=self.path, lang="en")
        self.assertIn("editable: true", text)
        self.assertIn("Choices: Beast, Undead.", text)
        self.assertIn("Choices: Fire, Silver.", text)
        self.assertIn('image_slots: ["main"]', text)
        self.assertIn('action_list: "/foes/ash-hound/actions/index.md"', text)
        self.assertIn(f"[**Bite**](/foes/ash-hound/actions/{self.bite.pk}.md)", text)
        self.assertNotIn("Read-only.", text)

    def test_others_read_without_fields(self):
        text = self.call("read", token=self.gm_token, path=self.path, lang="en")
        self.assertIn("editable: false", text)
        self.assertIn("fields: {}", text)
        self.assertNotIn("image_slots", text)
        self.assertIn("Read-only.", text)
        self.assertIn("* **Bite** (skill 5)", text)

    def test_creator_writes_values_type_and_relations(self):
        self.write(
            self.path,
            {
                "name": "Cinder hound",
                "short_description": "Smoulders.",
                "type": "Undead",
                "health": 9,
                "movement": 6,
                "strength": 4,
                "dexterity": 3,
                "mind": 1,
                "actions": 3,
                "stress_test_succeeded_stress": 1,
                "stress_test_failed_stress": 3,
                "resistances": ["fire"],
                "weaknesses": [self.silver.pk],
            },
        )
        self.foe.refresh_from_db()
        self.assertEqual(self.foe.name_en, "Cinder hound")
        self.assertEqual(self.foe.name_de, "Aschehund")
        self.assertEqual(self.foe.short_description_en, "Smoulders.")
        self.assertEqual(self.foe.type, self.undead)
        self.assertEqual(
            (self.foe.health, self.foe.movement, self.foe.actions), (9, 6, 3)
        )
        self.assertEqual(
            (self.foe.strength, self.foe.dexterity, self.foe.mind), (4, 3, 1)
        )
        self.assertEqual(self.foe.stress_test_succeeded_stress, 1)
        self.assertEqual(self.foe.stress_test_failed_stress, 3)
        self.assertEqual(list(self.foe.resistances.all()), [self.fire])
        self.assertEqual(list(self.foe.weaknesses.all()), [self.silver])

        self.write(self.path, {"resistances": []})
        self.assertFalse(self.foe.resistances.exists())
        self.assertEqual(list(self.foe.weaknesses.all()), [self.silver])

    def test_invalid_values_are_refused_with_clear_messages(self):
        cases = [
            ({"health": 0}, "health: must be from 1 to 1000"),
            ({"mind": -1}, "mind: must be from 0 to 100"),
            ({"health": 1001}, "health: must be from 1 to 1000"),
            ({"dexterity": 2_000_000_000}, "dexterity: must be from 0 to 100"),
            ({"actions": 21}, "actions: must be from 1 to 20"),
            ({"health": "many"}, "health: expected an integer"),
            ({"type": "Dragon"}, "type: no choice 'Dragon'; use a name or id of: "),
            ({"type": 99999}, "use a name or id of: Beast, Undead"),
            ({"weaknesses": ["Ice"]}, "use a name or id of: Fire, Silver"),
            ({"resistances": "Fire"}, "resistances: expected a list"),
            ({"slug": "x"}, "unknown field 'slug'; writable: name, "),
        ]
        for fields, message in cases:
            with self.subTest(fields=fields):
                text = self.write(self.path, fields, expect_error=True)
                self.assertIn(message, text)
        self.foe.refresh_from_db()
        self.assertEqual(self.foe.health, 6)
        self.assertEqual(self.foe.type, self.beast)

    def test_name_is_required_in_the_fallback_language(self):
        text = self.write(self.path, {"name": ""}, expect_error=True, lang="de")
        self.assertIn("name_de", text)

    def test_others_may_not_write(self):
        for token, path in (
            (self.gm_token, self.path),
            (self.token, "/foes/wolf.md"),
        ):
            with self.subTest(path=path):
                self.write(path, {"health": 1}, token=token, expect_error=True)
        self.write(
            self.path, {"health": 1}, token=self.outsider_token, expect_error=True
        )
        self.foe.refresh_from_db()
        self.core.refresh_from_db()
        self.assertEqual((self.foe.health, self.core.health), (6, 7))

    def test_superuser_edits_a_core_foe(self):
        self.write("/foes/wolf.md", {"health": 8}, token=self.admin_token)
        self.core.refresh_from_db()
        self.assertEqual(self.core.health, 8)

    def test_action_skill_above_the_limit_is_refused_on_write(self):
        path = f"{self.actions}{self.bite.pk}.md"
        text = self.write(path, {"skill": 1000}, expect_error=True)
        self.assertIn("skill: must be from 0 to 100", text)
        self.bite.refresh_from_db()
        self.assertEqual(self.bite.skill, 5)

    def test_author_of_an_accepted_foe_may_not_change_it(self):
        # A curator accepting homebrew sets is_homebrew=False but keeps created_by.
        self.foe.is_homebrew = False
        self.foe.save()
        action = f"{self.actions}{self.bite.pk}.md"
        text = self.call("read", path=self.path, lang="en")
        self.assertIn("editable: false", text)
        self.assertNotIn("image_slots", text)
        self.assertNotIn(
            "Write here", self.call("read", path=f"{self.actions}index.md")
        )
        self.assertIn("editable: false", self.call("read", path=action))
        self.write(self.path, {"health": 1}, expect_error=True)
        self.write(self.actions, {"name": "Claw", "effect": "x"}, expect_error=True)
        self.write(action, {"skill": 1}, expect_error=True)
        self.call("delete", expect_error=True, path=action)
        self.assertEqual(self.upload(self.path).status_code, 403)
        self.foe.refresh_from_db()
        self.bite.refresh_from_db()
        self.assertEqual((self.foe.health, self.bite.skill), (6, 5))
        self.assertFalse(self.foe.image)
        self.assertEqual(self.foe.foeaction_set.count(), 1)

        self.write(self.path, {"health": 2}, token=self.admin_token)
        self.foe.refresh_from_db()
        self.assertEqual(self.foe.health, 2)


class FoeActionTest(FoeEditTestCase):
    def test_index_lists_actions(self):
        text = self.call("read", path=f"{self.actions}index.md", lang="en")
        self.assertIn(f"* [Bite](/foes/ash-hound/actions/{self.bite.pk}.md)", text)
        self.assertIn("Write here to add one", text)
        other = self.call(
            "read", token=self.gm_token, path=f"{self.actions}index.md", lang="de"
        )
        self.assertIn("Biss", other)
        self.assertNotIn("Write here", other)

    def test_create_update_and_delete(self):
        path = self.write(
            self.actions, {"name": "Claw", "skill": 4, "effect": "1 damage"}
        ).removeprefix("Saved ")
        action = self.foe.foeaction_set.get(name_en="Claw")
        self.assertEqual(path, f"/foes/ash-hound/actions/{action.pk}.md")
        # The site needs the German name and effect; English fills them.
        self.assertEqual((action.name_de, action.effect_de), ("Claw", "1 damage"))
        self.assertEqual(action.skill, 4)

        text = self.call("read", path=path, lang="en")
        self.assertIn('type: "foe-action"', text)
        self.assertIn("1 damage", text)
        self.assertIn("skill: 4", text)

        self.write(path, {"effect": "3 damage", "skill": 6})
        action.refresh_from_db()
        self.assertEqual((action.effect_en, action.skill), ("3 damage", 6))
        self.assertEqual(action.effect_de, "1 damage")

        self.call("delete", path=path)
        self.assertFalse(FoeAction.objects.filter(pk=action.pk).exists())

    def test_invalid_actions_are_refused(self):
        cases = [
            ({"skill": 3}, "name: required"),
            ({"name": "Claw"}, "effect: required"),
            (
                {"name": "Claw", "effect": "x", "skill": -1},
                "skill: must be from 0 to 100",
            ),
            (
                {"name": "Claw", "effect": "x", "skill": 101},
                "skill: must be from 0 to 100",
            ),
            ({"name": "Claw", "effect": "x", "skill": "high"}, "skill: expected"),
            ({"name": "Claw", "effect": "x", "foe": 1}, "unknown field 'foe'"),
        ]
        for fields, message in cases:
            with self.subTest(fields=fields):
                text = self.write(self.actions, fields, expect_error=True)
                self.assertIn(message, text)
        self.assertEqual(self.foe.foeaction_set.count(), 1)

    def test_others_may_not_change_actions(self):
        action = f"{self.actions}{self.bite.pk}.md"
        self.write(
            self.actions,
            {"name": "Claw", "effect": "x"},
            token=self.gm_token,
            expect_error=True,
        )
        self.write(action, {"skill": 1}, token=self.gm_token, expect_error=True)
        self.call("delete", token=self.gm_token, expect_error=True, path=action)
        self.call("read", token=self.outsider_token, expect_error=True, path=action)
        self.bite.refresh_from_db()
        self.assertEqual(self.bite.skill, 5)
        self.assertEqual(self.foe.foeaction_set.count(), 1)

    def test_action_of_another_foe_is_not_found(self):
        howl = self.core.foeaction_set.create(name_de="Heulen", effect_de="Angst")
        self.call(
            "read", expect_error=True, path=f"{self.actions}{howl.pk}.md", lang="en"
        )


class FoeImageTest(FoeEditTestCase):
    def test_creator_uploads_to_main(self):
        data = base64.b64encode(image_bytes()).decode()
        text = self.call("upload_image", path=self.path, data=data, copyright="Artist")
        self.foe.refresh_from_db()
        self.assertEqual(
            text, f"Saved image: {image_url(self.foe.image)} (document {self.path})"
        )
        self.assertEqual(self.foe.image_copyright, "Artist")

        response = self.upload(self.path, multipart=True, filename="b.png")
        self.assertEqual(response.status_code, 200, response.content)
        self.foe.refresh_from_db()
        self.assertEqual(response.json()["image"], image_url(self.foe.image))

    def test_only_slot_main(self):
        response = self.upload(self.path, slot="backdrop")
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"image_slots: main", response.content)
        self.foe.refresh_from_db()
        self.assertFalse(self.foe.image)

    def test_others_may_not_upload(self):
        for path, token in ((self.path, self.gm_token), ("/foes/wolf.md", None)):
            with self.subTest(path=path):
                self.assertEqual(self.upload(path, token=token).status_code, 403)
        self.foe.refresh_from_db()
        self.assertFalse(self.foe.image)


class CampaignFoesTest(FoeEditTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.foes = f"/campaigns/{cls.campaign.slug}/foes/"
        cls.extra = Extension.objects.create(
            name_de="Extra", identifier="extra", type="x"
        )
        cls.campaign.extensions.add(cls.extra)

    def test_index_lists_the_campaigns_homebrew(self):
        gm = self.call("read", token=self.gm_token, path=self.foes, lang="en")
        self.assertIn("* [Ash hound](/foes/ash-hound.md)", gm)
        self.assertIn("Write here to create one", gm)
        player = self.call("read", path=self.foes, lang="en")
        self.assertIn("Ash hound", player)
        self.assertNotIn("Write here", player)
        self.call(
            "read",
            expect_error=True,
            path=f"/campaigns/{self.other_campaign.slug}/foes/",
        )
        campaign = self.call("read", path=f"/campaigns/{self.campaign.slug}.md")
        self.assertIn(
            f'foes: "/campaigns/{self.campaign.slug}/foes/index.md"', campaign
        )

    def test_game_master_creates_a_homebrew_foe(self):
        path = self.write(
            self.foes,
            {
                "name": "Ember wraith",
                "type": "Undead",
                "health": 5,
                "weaknesses": ["Silver"],
            },
            token=self.gm_token,
        ).removeprefix("Saved ")
        foe = Foe.objects.get(name_en="Ember wraith")
        self.assertEqual(path, f"/foes/{foe.slug}.md")
        self.assertEqual(foe.name_de, "Ember wraith")
        self.assertEqual((foe.type, foe.health), (self.undead, 5))
        self.assertTrue(foe.is_homebrew)
        self.assertEqual(foe.homebrew_campaign, self.campaign)
        self.assertEqual(foe.created_by, self.gm)
        self.assertEqual(list(foe.extensions.all()), [self.extra])
        self.assertEqual(list(foe.weaknesses.all()), [self.silver])
        holding = self.campaign.get_or_create_plot().get_or_create_holding_element()
        self.assertTrue(holding.foes.filter(pk=foe.pk).exists())

        # The creator edits it and adds actions.
        self.write(path, {"mind": 4}, token=self.gm_token)
        self.write(
            f"/foes/{foe.slug}/actions/",
            {"name": "Touch", "effect": "Chills"},
            token=self.gm_token,
        )
        self.assertEqual(foe.foeaction_set.get().name_de, "Touch")

    def test_create_needs_name_and_type(self):
        cases = [
            ({"name": "Nameless"}, "type: required; use a name or id of: "),
            ({"type": "Beast"}, "name: required"),
            (
                {"name": "X", "type": "Beast", "health": 0},
                "health: must be from 1 to 1000",
            ),
            (
                {"name": "X", "type": "Beast", "mind": 101},
                "mind: must be from 0 to 100",
            ),
        ]
        for fields, message in cases:
            with self.subTest(fields=fields):
                text = self.write(
                    self.foes, fields, token=self.gm_token, expect_error=True
                )
                self.assertIn(message, text)
        self.assertEqual(Foe.objects.count(), 2)

    def test_players_may_not_create_foes(self):
        self.write(self.foes, {"name": "Rat", "type": "Beast"}, expect_error=True)
        self.assertFalse(Foe.objects.filter(name_en="Rat").exists())
