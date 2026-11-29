import base64

from apps.armory.models import ProtectionType
from apps.characters.models import Character
from apps.knowledge.docs import image_url
from apps.knowledge.models import AccessToken
from apps.knowledge.prompts import world_prompt
from apps.knowledge.tests.test_data import DataTestCase
from apps.knowledge.tests.utils import create_user, image_bytes
from apps.rules.models import (
    Extension,
    Foe,
    FoeAction,
    FoeResistanceOrWeakness,
    FoeType,
)
from apps.worlds.models import World


class FoeEditTestCase(DataTestCase):
    """``self.user`` brewed the homebrew foe ``self.foe`` for their character
    ``self.pc`` in ``self.campaign``; ``self.core`` is core."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.beast = FoeType.objects.create(name_de="Bestie", name_en="Beast")
        cls.undead = FoeType.objects.create(name_de="Untot", name_en="Undead")
        FoeResistanceOrWeakness.objects.create(name_de="Feuer", name_en="Fire")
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
            homebrew_character=cls.pc,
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
        # Another player of the campaign: reads the foe, changes nothing.
        cls.fellow = create_user("fellow")
        Character.objects.create(
            name="Fellow",
            created_by=cls.fellow,
            campaign=cls.campaign,
            lineage=cls.pc.lineage,
            pronoun=cls.pc.pronoun,
            currency_map=cls.pc.currency_map,
        )
        cls.other_token = AccessToken.issue(cls.fellow)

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

    def test_resource_is_the_page_that_shows_the_foe(self):
        from django.urls import reverse

        from apps.campaigns.models import Campaign
        from apps.homebrew.models import make_lore
        from apps.homebrew.pages import site_url
        from apps.knowledge.tests.utils import create_plot

        feature = self.foe.foefeature_set.create(name_de="Rudel", description_de=".")
        campaign = self.campaign.get_absolute_url()
        for path in (self.path, f"/foes/ash-hound/features/{feature.pk}.md"):
            with self.subTest(path=path):
                text = self.call("read", path=path)
                self.assertIn('resource: "http', text)
                self.assertIn(f'{campaign}"', text)
                self.assertNotIn("/rules/foes/ash-hound", text)
        canon = self.call("read", path="/foes/wolf.md")
        self.assertIn(reverse("rules:foe_detail", kwargs={"slug": "wolf"}), canon)

        with self.subTest("through a plot of another campaign"):
            # The other campaign's game master reads the foe through their
            # plot, but may not open the campaign it belongs to.
            Campaign.objects.filter(pk=self.campaign.pk).update(
                visibility=Campaign.Visibility.PARTICIPANTS
            )
            create_plot(
                "Secret plot", self.outsider, campaign=self.other_campaign
            ).foes.add(self.foe)
            text = self.call("read", token=self.outsider_token, path=self.path)
            self.assertIn("Ash hound", text)
            self.assertNotIn(campaign, text)
            self.assertNotIn('resource: "http', text)

        with self.subTest("plot lore"):
            master = create_plot("Master", self.admin, extensions_from=self.campaign)
            lore = make_lore(
                Foe.objects.create(
                    name_de="Tresorgeist", slug="vault-ghost", type=self.beast
                ),
                master,
            )
            text = self.call(
                "read", token=self.admin_token, path="/foes/vault-ghost.md"
            )
            self.assertIn(f'{master.get_editor_url()}"', text)
            # Only for who may open the master's editor.
            self.assertIsNone(site_url(lore, self.user))

    def test_encounter_values_and_protection_are_written_and_read(self):
        fur = ProtectionType.objects.create(
            name_de="Fell", name_en="Fur", letter_de="F", ordering=1
        )
        fire = ProtectionType.objects.create(name_de="Feuer", name_en="Fire")
        fields = self.call("read", path=self.path, lang="en")
        for name in ("role", "tier", "motives_and_tactics", "group_size"):
            self.assertIn(f'"{name}":', fields)
        self.assertIn("Protection is the exception", fields)
        self.assertNotIn('"extensions":', fields)

        self.write(
            self.path,
            {
                "role": "horde",
                "tier": 3,
                "group_size": 2,
                "protections": [
                    {"type": "Fur", "value": 2},
                    {"type": fire.pk, "value": 1},
                ],
            },
        )
        self.write(self.path, {"motives_and_tactics": "Jagt im Rudel."}, lang="de")
        self.foe.refresh_from_db()
        self.assertEqual(
            (self.foe.role, self.foe.tier, self.foe.group_size), ("horde", 3, 2)
        )
        self.assertEqual(self.foe.motives_and_tactics_de, "Jagt im Rudel.")
        self.assertEqual(
            {(p.protection_type, p.value) for p in self.foe.foeprotection_set.all()},
            {(fur, 2), (fire, 1)},
        )
        self.assertFalse(self.foe.foeprotection_set.filter(is_homebrew=True).exists())

        text = self.call("read", path=self.path, lang="en")
        self.assertIn('role: "horde"', text)
        self.assertIn("tier: 3", text)
        self.assertIn("group_size: 2", text)
        self.assertIn(
            f'protections: [{{"type": "Fur", "id": {fur.pk}, "letter": "F", '
            '"value": 2}, {"type": "Fire", ',
            text,
        )
        self.assertIn('protection_kinds: "/foes/protections/available.md"', text)
        # The German motives show through until the English text exists.
        self.assertIn('"motives_and_tactics"', text.split("untranslated: ", 1)[1])
        self.assertIn("## Motives and tactics\n\nJagt im Rudel.", text)
        self.assertIn("* protection: Fur (F) 2, Fire 1", text)
        self.assertIn("* health: 6", text)
        kinds = self.call("read", path="/foes/protections/available.md", lang="en")
        self.assertIn(f"* Fur - id {fur.pk}, letter F", kinds)
        # In the site's order of the kinds, the highest ordering first.
        self.assertLess(kinds.index("* Fire"), kinds.index("* Fur"))

        # Another role without a group size of its own clears the size.
        self.write(self.path, {"role": "bruiser"})
        self.foe.refresh_from_db()
        self.assertEqual((self.foe.role, self.foe.group_size), ("bruiser", None))

        # Nulls and "" clear, [] removes the protection.
        self.write(
            self.path, {"role": "", "tier": None, "group_size": None, "protections": []}
        )
        self.foe.refresh_from_db()
        self.assertEqual(
            (self.foe.role, self.foe.tier, self.foe.group_size), ("", None, None)
        )
        self.assertFalse(self.foe.foeprotection_set.exists())

    def test_only_a_superuser_sets_the_extensions_of_a_canon_foe(self):
        horror = Extension.objects.create(
            name_de="Horror", identifier="horror", type="x"
        )
        core = "/foes/wolf.md"
        own = Foe.objects.create(
            name_de="Eigen",
            slug="own",
            type=self.beast,
            is_homebrew=True,
            homebrew_campaign=self.campaign,
            created_by=self.admin,
        )
        cases = [
            (self.token, self.path, "only a superuser sets a foe's extensions"),
            (self.admin_token, "/foes/own.md", "a homebrew foe takes its extensions"),
            (self.admin_token, core, "expected a list of at least one identifier"),
            (self.admin_token, core, "no extension 'nowhere'"),
        ]
        values = [["horror"], ["horror"], [], ["horror", "nowhere"]]
        for (token, path, message), value in zip(cases, values, strict=True):
            with self.subTest(message=message):
                text = self.write(
                    path, {"extensions": value}, token=token, expect_error=True
                )
                self.assertIn(message, text)
        self.assertFalse(self.foe.extensions.exists() or own.extensions.exists())
        self.assertNotIn(
            '"extensions":',
            self.call("read", token=self.admin_token, path="/foes/own.md"),
        )

        admin = self.call("read", token=self.admin_token, path=core)
        self.assertIn('"extensions":', admin)
        self.write(core, {"extensions": ["horror"]}, token=self.admin_token)
        self.assertEqual(list(self.core.extensions.all()), [horror])
        self.assertIn('extensions: ["horror"]', self.call("read", path=core, lang="en"))

    def test_invalid_encounter_values_and_protection_are_refused(self):
        ProtectionType.objects.create(name_de="Fell", name_en="Fur")
        cases = [
            # In English like the other refusals, with the valid values.
            (
                {"role": "boss"},
                "role: must be one of minion, horde, standard, bruiser, ranged, "
                'skulk, support, leader, solo, social, or ""',
            ),
            ({"role": None}, "role: expected a string"),
            ({"tier": 5}, "tier: must be from 1 to 4"),
            ({"tier": 0}, "tier: must be from 1 to 4"),
            ({"group_size": 1001}, "group_size: must be from 1 to 1000"),
            # Only a minion or horde has a group size; the foe has no role.
            ({"group_size": 3}, "group_size: only a minion or horde"),
            ({"role": "solo", "group_size": 3}, "group_size: only a minion or horde"),
            ({"protections": {"Fur": 2}}, "protections: expected a list"),
            ({"protections": [{"type": "Fur"}]}, "each entry is"),
            ({"protections": [{"type": "Ice", "value": 1}]}, "no choice 'Ice'"),
            (
                {"protections": [{"type": "Fur", "value": 21}]},
                "protections Fur: must be from 1 to 20",
            ),
            (
                {"protections": [{"type": "Fur", "value": 1}] * 2},
                "protections: Fur is listed twice",
            ),
        ]
        for fields, message in cases:
            with self.subTest(fields=fields):
                text = self.write(self.path, fields, expect_error=True)
                self.assertIn(message, text)
        self.foe.refresh_from_db()
        self.assertEqual(
            (self.foe.role, self.foe.tier, self.foe.group_size), ("", None, None)
        )
        self.assertFalse(self.foe.foeprotection_set.exists())
        # Only who may write the foe writes its protection.
        self.write(
            self.path,
            {"protections": [{"type": "Fur", "value": 1}]},
            token=self.other_token,
            expect_error=True,
        )
        self.assertFalse(self.foe.foeprotection_set.exists())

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
        text = self.write(self.path, {"name": ""}, expect_error=True, lang="de")
        self.assertIn("name_de", text)
        for token, path in (
            (self.other_token, self.path),
            (self.outsider_token, self.path),
            (self.token, "/foes/wolf.md"),
        ):
            with self.subTest(path=path):
                self.write(path, {"health": 1}, token=token, expect_error=True)
        self.foe.refresh_from_db()
        self.core.refresh_from_db()
        self.assertEqual((self.foe.health, self.core.health), (6, 7))
        self.assertEqual(self.foe.type, self.beast)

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

    def test_homebrew_foes_are_changed_as_on_the_site(self):
        """As every rules object: the campaign's game master and staff, the
        creator while they may still edit the character it was brewed for,
        the master plot's editors for lore, a superuser alone for canon."""
        from apps.homebrew.models import make_lore
        from apps.knowledge.tests.utils import create_plot

        Foe.objects.filter(pk=self.foe.pk).update(motives_and_tactics_en="Lurks.")
        staff = AccessToken.issue(create_user("staff", is_staff=True))
        motives = "## Motives and tactics"
        cases = {
            "creator": (None, True),
            "game master": (self.gm_token, True),
            "staff": (staff, True),
            "superuser": (self.admin_token, True),
            "other player": (self.other_token, False),
        }
        for health, (who, (token, may)) in enumerate(cases.items(), start=10):
            with self.subTest(who=who):
                text = self.call("read", token=token, path=self.path, lang="en")
                self.assertIn(f"editable: {str(may).lower()}", text)
                self.assertEqual(motives in text, may)
                actions = self.call("read", token=token, path=f"{self.actions}index.md")
                self.assertEqual("Write here" in actions, may)
                self.write(self.path, {"health": health}, token, expect_error=not may)
        self.call("read", token=self.outsider_token, path=self.path, expect_error=True)

        # The creator handed the character over: the game master's foe now,
        # and its motives no longer theirs to read (on the site neither).
        self.pc.created_by = self.outsider
        self.pc.save()
        self.write(self.path, {"health": 2}, expect_error=True)
        text = self.call("read", path=self.path, lang="en")
        self.assertIn("editable: false", text)
        self.assertNotIn(motives, text)
        self.pc.created_by = self.user
        self.pc.save()
        # Brewed for no character: neither.
        Foe.objects.filter(pk=self.foe.pk).update(homebrew_character=None)
        self.write(self.path, {"health": 2}, expect_error=True)
        self.write(self.path, {"health": 3}, token=self.gm_token)
        self.foe.refresh_from_db()
        self.assertEqual(self.foe.health, 3)

        # Canon: a superuser alone.
        for token in (self.gm_token, staff):
            self.write("/foes/wolf.md", {"health": 1}, token, expect_error=True)
        self.write("/foes/wolf.md", {"health": 8}, self.admin_token)

        # Plot lore: whoever may edit the master plot (staff for a master).
        master = create_plot("Master", self.admin, extensions_from=self.campaign)
        make_lore(
            Foe.objects.create(
                name_de="Tresorgeist",
                slug="vault-ghost",
                type=self.beast,
                created_by=self.gm,
            ),
            master,
        )
        lore = "/foes/vault-ghost.md"
        self.write(lore, {"health": 4}, staff)
        # Its creator reads it, but the master is not theirs to edit.
        self.assertIn(
            "editable: false", self.call("read", token=self.gm_token, path=lore)
        )
        self.write(lore, {"health": 5}, self.gm_token, expect_error=True)
        self.assertEqual(
            list(
                Foe.objects.filter(slug__in=["wolf", "vault-ghost"])
                .order_by("slug")
                .values_list("health", flat=True)
            ),
            [4, 8],
        )


class FoeActionTest(FoeEditTestCase):
    def test_index_lists_actions(self):
        text = self.call("read", path=f"{self.actions}index.md", lang="en")
        self.assertIn(f"* [Bite](/foes/ash-hound/actions/{self.bite.pk}.md)", text)
        self.assertIn("Write here to add one", text)
        other = self.call(
            "read", token=self.other_token, path=f"{self.actions}index.md", lang="de"
        )
        self.assertIn("Biss", other)
        self.assertNotIn("Write here", other)
        action = f"{self.actions}{self.bite.pk}.md"
        self.write(
            self.actions,
            {"name": "Claw", "effect": "x"},
            token=self.other_token,
            expect_error=True,
        )
        self.write(action, {"skill": 1}, token=self.other_token, expect_error=True)
        self.call("delete", token=self.other_token, expect_error=True, path=action)
        self.bite.refresh_from_db()
        self.assertEqual(self.bite.skill, 5)
        self.assertEqual(self.foe.foeaction_set.count(), 1)

    def test_create_update_and_delete(self):
        for fields, message in (
            ({"skill": 3}, "name: required"),
            ({"name": "Claw", "effect": "x", "skill": 101}, "skill: must be from 0"),
        ):
            with self.subTest(fields=fields):
                text = self.write(self.actions, fields, expect_error=True)
                self.assertIn(message, text)
        self.assertEqual(self.foe.foeaction_set.count(), 1)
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
        text = self.write(path, {"skill": 1000}, expect_error=True)
        self.assertIn("skill: must be from 0 to 100", text)

        # The effect is optional: an action that is only its roll.
        bare = self.write(self.actions, {"name": "Rush", "skill": 3}).removeprefix(
            "Saved "
        )
        rush = self.foe.foeaction_set.get(name_en="Rush")
        self.assertEqual((rush.effect_de, rush.effect_en), ("", None))
        self.assertIn("(skill 3)\n", self.call("read", path="/foes/ash-hound.md"))
        self.write(bare, {"effect": ""})
        self.write(path, {"effect": ""})
        action.refresh_from_db()
        self.assertEqual(action.effect_en, "")
        howl = self.core.foeaction_set.create(name_de="Heulen", effect_de="Angst")
        self.call("read", expect_error=True, path=f"{self.actions}{howl.pk}.md")

        self.call("delete", path=path)
        self.assertFalse(FoeAction.objects.filter(pk=action.pk).exists())


class FoeMotivesTest(FoeEditTestCase):
    """Motives and tactics: public on canon foes, the game master's and the
    writers' alone on a campaign's foes (``data.shows_motives``)."""

    SECTION = "## Motives and tactics"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        motives = {
            "motives_and_tactics_de": "Lauert.",
            "motives_and_tactics_en": "Lurks.",
        }
        # The game master's foe, shown to the players.
        cls.shown = Foe.objects.create(
            name_de="Moorhexe",
            slug="moor-hag",
            type=cls.beast,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
            created_by=cls.gm,
            visible_to_players=True,
            **motives,
        )
        Foe.objects.filter(pk__in=[cls.foe.pk, cls.core.pk]).update(**motives)

    def reads_motives(self, path, token=None, lang="en"):
        return self.SECTION in self.call("read", token=token, path=path, lang=lang)

    def test_players_never_read_a_campaign_foes_motives(self):
        from apps.characters.models import Character
        from apps.knowledge.models import AccessToken
        from apps.knowledge.tests.utils import create_user

        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                player = self.call("read", path="/foes/moor-hag.md", lang=lang)
                self.assertIn("Moorhexe", player)
                self.assertNotIn(self.SECTION, player)
                # Neither the text of the language nor the other one as a
                # fallback.
                self.assertNotIn("Lauert.", player)
                self.assertNotIn("Lurks.", player)
                self.assertTrue(
                    self.reads_motives("/foes/moor-hag.md", self.gm_token, lang)
                )
        # A player-brewed foe: its creator and the game master, not the
        # other players of the campaign, who see the foe itself.
        self.assertTrue(self.reads_motives(self.path))
        self.assertTrue(self.reads_motives(self.path, self.gm_token))
        other = create_user("other_player")
        Character.objects.create(
            name="Other",
            created_by=other,
            campaign=self.campaign,
            lineage=self.pc.lineage,
            pronoun=self.pc.pronoun,
            currency_map=self.pc.currency_map,
        )
        other_player = self.call(
            "read", token=AccessToken.issue(other), path=self.path, lang="en"
        )
        self.assertIn("Ash hound", other_player)
        self.assertNotIn(self.SECTION, other_player)
        self.assertNotIn("Lurks.", other_player)
        # A superuser may write every foe.
        from apps.knowledge.kinds.data import shows_motives
        from apps.knowledge.kinds.foes import may_write

        self.assertTrue(
            shows_motives(self.shown, self.admin, may_write(self.shown, self.admin))
        )
        self.assertFalse(
            shows_motives(self.shown, self.user, may_write(self.shown, self.user))
        )

    def test_a_characters_own_foe_shows_them_to_its_campaigns_game_master(self):
        from apps.characters.models import Character
        from apps.homebrew.visibility import shows_motives
        from apps.knowledge.models import AccessToken
        from apps.knowledge.tests.utils import create_user

        # Brewed for the character, not for the campaign (as before it joined).
        own = Foe.objects.create(
            name_de="Irrlicht",
            name_en="Will-o'-wisp",
            slug="wisp",
            type=self.beast,
            is_homebrew=True,
            homebrew_character=self.pc,
            created_by=self.user,
            motives_and_tactics_en="Lurks.",
        )
        action = own.foeaction_set.create(name_de="Blendet", effect_de="Blind")
        feature = own.foefeature_set.create(name_de="Schwebt", description_de=".")
        path = "/foes/wisp.md"
        self.assertTrue(self.reads_motives(path))
        # The game master reads the foe (as on the character's sheet), its
        # actions and features, but does not write it.
        gm = self.call("read", token=self.gm_token, path=path)
        self.assertIn(self.SECTION, gm)
        self.assertNotIn("editable: true", gm)
        for document in (
            f"/foes/wisp/actions/{action.pk}.md",
            f"/foes/wisp/features/{feature.pk}.md",
            "/foes/wisp/actions/index.md",
        ):
            with self.subTest(document=document):
                self.call("read", token=self.gm_token, path=document)
        self.call(
            "write",
            token=self.gm_token,
            path=path,
            fields={"name": "Mine"},
            expect_error=True,
        )
        other = create_user("wisp_player")
        Character.objects.create(
            name="Other",
            created_by=other,
            campaign=self.campaign,
            lineage=self.pc.lineage,
            pronoun=self.pc.pronoun,
            currency_map=self.pc.currency_map,
        )
        # Another player of the campaign (who may see the foe on the sheet)
        # and a visitor never do; in the MCP the other player has no
        # document of the foe at all.
        self.call("read", token=AccessToken.issue(other), path=path, expect_error=True)
        self.assertFalse(shows_motives(own, other))
        self.assertFalse(shows_motives(own, None))
        # Out of the campaign, the character has no game master.
        self.pc.campaign = None
        self.pc.save(update_fields=["campaign"])
        own.refresh_from_db()
        self.assertFalse(shows_motives(own, self.gm))
        self.assertTrue(shows_motives(own, self.user))
        self.call("read", token=self.gm_token, path=path, expect_error=True)

    def test_canon_motives_are_public(self):
        for token in (None, self.gm_token, self.outsider_token):
            with self.subTest(token=token):
                self.assertTrue(self.reads_motives("/foes/wolf.md", token))

    def test_a_lore_copy_in_a_campaign_follows_the_campaigns_rule(self):
        from apps.homebrew.models import make_lore
        from apps.knowledge.tests.utils import create_plot
        from apps.plots.lore import copy_homebrew

        master = create_plot("Master", self.admin, extensions_from=self.campaign)
        lore = make_lore(
            Foe.objects.create(
                name_de="Tresorgeist",
                slug="vault-ghost",
                type=self.beast,
                created_by=self.admin,
                motives_and_tactics_en="Guards the vault.",
            ),
            master,
        )
        copy = copy_homebrew([lore], campaign=self.campaign)[lore]
        copy.visible_to_players = True
        copy.save()
        path = f"/foes/{copy.slug}.md"
        self.assertIn("Tresorgeist", self.call("read", path=path))
        self.assertFalse(self.reads_motives(path))
        self.assertTrue(self.reads_motives(path, self.gm_token))


class FoeFeatureTest(FoeEditTestCase):
    def test_features_are_created_listed_changed_and_deleted_by_the_writer(self):
        features = "/foes/ash-hound/features/"
        self.assertIn(
            'feature_list: "/foes/ash-hound/features/index.md"',
            self.call("read", path=self.path),
        )
        for fields, message in (
            ({"name": "Pack tactics"}, "description: required"),
            (
                {"name": "X", "description": "y", "kind": "bonus"},
                "kind: must be one of passive, action, or reaction",
            ),
            ({"name": "X", "description": "y", "ordering": -1}, "ordering: must be"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(features, fields, expect_error=True))
        first = self.write(
            features, {"name": "Pack tactics", "description": "Surrounds prey."}
        ).removeprefix("Saved ")
        second = self.write(
            features,
            {"name": "Howl", "description": "Calls the pack.", "kind": "action"},
        ).removeprefix("Saved ")
        howl = self.foe.foefeature_set.get(name_en="Howl")
        self.assertEqual(second, f"/foes/ash-hound/features/{howl.pk}.md")
        # New ones go last; the site needs the German text, English fills it.
        self.assertEqual(
            [(f.name_de, f.kind, f.is_homebrew) for f in self.foe.foefeature_set.all()],
            [("Pack tactics", "passive", False), ("Howl", "action", False)],
        )

        listed = self.call("read", path=f"{features}index.md", lang="en")
        self.assertIn(f"* [Howl]({second}) - action: Calls the pack.", listed)
        self.assertIn("Write here to add one", listed)
        foe = self.call("read", path=self.path, lang="en")
        self.assertIn(f"### Passive\n\n* [**Pack tactics**]({first})", foe)
        self.assertIn("### Action\n\n", foe)

        self.write(second, {"kind": "reaction", "description": "Rattelt."}, lang="de")
        howl.refresh_from_db()
        self.assertEqual(
            (howl.kind, howl.description_de, howl.description_en),
            ("reaction", "Rattelt.", "Calls the pack."),
        )
        text = self.call("read", path=second, lang="en")
        self.assertIn('type: "foe-feature"', text)
        self.assertIn('kind: "reaction"', text)

        # Others read them but change nothing.
        other = self.call("read", token=self.other_token, path=f"{features}index.md")
        self.assertNotIn("Write here", other)
        self.write(
            second, {"kind": "passive"}, token=self.other_token, expect_error=True
        )
        self.write(
            features,
            {"name": "X", "description": "y"},
            token=self.other_token,
            expect_error=True,
        )
        self.call("delete", token=self.other_token, expect_error=True, path=second)
        self.assertEqual(self.foe.foefeature_set.count(), 2)

        self.call("delete", path=second)
        self.assertEqual(
            [f.name_en for f in self.foe.foefeature_set.all()], ["Pack tactics"]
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
        # On the campaign's plot, in no scene yet.
        plot = self.campaign.get_or_create_plot()
        self.assertIn(foe, plot.unassigned_foes())
        self.assertFalse(plot.plotelement_set.exists())

        # The creator edits it and adds actions.
        self.write(path, {"mind": 4}, token=self.gm_token)
        self.write(
            f"/foes/{foe.slug}/actions/",
            {"name": "Touch", "effect": "Chills"},
            token=self.gm_token,
        )
        self.assertEqual(foe.foeaction_set.get().name_de, "Touch")

    def test_hidden_foes_are_the_game_masters_alone(self):
        """A foe made through the list starts hidden: players neither list nor
        read it, nor take it as a pet, until the game master shows it or a
        scene does. Hiding it again hides its scene links."""
        from apps.plots.models import PlotElement, PlotElementFoe

        path = self.write(
            self.foes, {"name": "Ember wraith", "type": "Undead"}, token=self.gm_token
        ).removeprefix("Saved ")
        foe = Foe.objects.get(name_en="Ember wraith")
        self.assertFalse(foe.visible_to_players)
        pets = f"/characters/{self.pc.slug}/foes/available.md"

        self.assertNotIn("Ember wraith", self.call("read", path=self.foes))
        self.assertNotIn(f"id {foe.pk};", self.call("read", path=pets))
        self.call("read", path=path, expect_error=True)
        self.write(
            f"/characters/{self.pc.slug}/foes/index.md",
            {"id": foe.pk},
            expect_error=True,
        )
        self.write(path, {"visible_to_players": True}, expect_error=True)

        gm_list = self.call("read", token=self.gm_token, path=self.foes)
        self.assertIn("hidden from players", gm_list)
        gm_doc = self.call("read", token=self.gm_token, path=path)
        self.assertIn("visible_to_players: false", gm_doc)
        self.assertIn("shown_to_players: false", gm_doc)
        self.assertIn('"visible_to_players":', gm_doc)  # a writable field
        # The game master's pets catalog offers it.
        self.assertIn(
            f"id {foe.pk};", self.call("read", token=self.gm_token, path=pets)
        )

        self.write(path, {"visible_to_players": True}, token=self.gm_token)
        self.assertIn("Ember wraith", self.call("read", path=self.foes))
        self.assertIn(f"id {foe.pk};", self.call("read", path=pets))
        self.assertIn("Ember wraith", self.call("read", path=path))

        # Hiding it again also hides the scene that showed it.
        element = PlotElement.objects.create(plot=self.plot, name="Ambush")
        link = PlotElementFoe.objects.create(
            plotelement=element, foe=foe, is_visible=True
        )
        self.write(path, {"visible_to_players": False}, token=self.gm_token)
        link.refresh_from_db()
        self.assertFalse(link.is_visible)
        self.assertNotIn("Ember wraith", self.call("read", path=self.foes))
        # A scene shown again reveals it, and says so to the game master.
        PlotElementFoe.objects.filter(pk=link.pk).update(is_visible=True)
        self.assertIn("Ember wraith", self.call("read", path=self.foes))
        self.assertIn(
            'shown_because: "scene"', self.call("read", token=self.gm_token, path=path)
        )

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


class WorldFoesTest(FoeEditTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.world = World.objects.create(
            is_core=True,
            is_active=True,
            name_de="Aschewelt",
            brand_name_de="Asche",
            slug="ash-world",
            extension=cls.campaign.world_extension,
        )
        cls.foes = "/worlds/ash-world/foes/"

    def test_superuser_creates_a_canon_foe(self):
        admin = self.call("read", token=self.admin_token, path=self.foes, lang="en")
        self.assertIn("Write here to create a canon foe", admin)
        self.assertIn("types: Beast, Undead", admin)
        self.assertIn("canon foes", world_prompt(self.world, self.admin))
        path = self.write(
            self.foes,
            {"name": "Cinder drake", "type": "Beast", "resistances": ["Fire"]},
            token=self.admin_token,
        ).removeprefix("Saved ")
        foe = Foe.objects.get(name_en="Cinder drake")
        self.assertEqual(path, f"/foes/{foe.slug}.md")
        self.assertEqual((foe.name_de, foe.type), ("Cinder drake", self.beast))
        self.assertFalse(foe.is_homebrew)
        self.assertEqual(foe.created_by, self.admin)
        self.assertEqual(list(foe.extensions.all()), [self.world.extension])
        self.assertEqual([r.name_en for r in foe.resistances.all()], ["Fire"])

        listed = self.call("read", path=self.foes, lang="en")
        self.assertIn(f"* [Cinder drake]({path})", listed)
        self.assertNotIn("Write here", listed)
        self.assertNotIn("canon foes", world_prompt(self.world, self.user))
        self.assertIn(
            "editable: true", self.call("read", token=self.admin_token, path=path)
        )
        self.write(path, {"name": "Aschedrache"}, token=self.admin_token, lang="de")
        foe.refresh_from_db()
        self.assertEqual((foe.name_de, foe.name_en), ("Aschedrache", "Cinder drake"))

        # Further extensions next to the world's own.
        horror = Extension.objects.create(
            name_de="Horror", identifier="horror", type="x"
        )
        self.write(
            self.foes,
            {"name": "Ash wraith", "type": "Undead", "extensions": ["horror"]},
            token=self.admin_token,
        )
        self.assertEqual(
            set(Foe.objects.get(name_en="Ash wraith").extensions.all()),
            {self.world.extension, horror},
        )

    def test_only_superusers_create_them_with_a_type(self):
        for token in (self.token, self.gm_token):
            with self.subTest(token=token):
                text = self.write(
                    self.foes,
                    {"name": "Rat", "type": "Beast"},
                    token=token,
                    expect_error=True,
                )
                self.assertIn("Only a superuser may create a world's foes.", text)
        text = self.write(
            self.foes, {"name": "Rat"}, token=self.admin_token, expect_error=True
        )
        self.assertIn("type: required; use a name or id of: Beast, Undead", text)
        self.world.extension = None
        self.world.save()
        text = self.write(
            self.foes,
            {"name": "Rat", "type": "Beast"},
            token=self.admin_token,
            expect_error=True,
        )
        self.assertIn("has no extension", text)
        self.assertFalse(Foe.objects.filter(name_en="Rat").exists())

    def test_rows_give_role_and_tier_without_a_query_per_row(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.core.extensions.add(self.world.extension)
        Foe.objects.filter(pk=self.core.pk).update(role="leader", tier=2)

        def read():
            with CaptureQueriesContext(connection) as queries:
                text = self.call("read", path=self.foes, lang="en")
            return text, len(queries)

        read()  # The first call of a token records its use.
        text, before = read()
        self.assertIn("* [Wolf](/foes/wolf.md) - leader, tier 2", text)
        for name in ("Rat", "Crow", "Boar"):
            Foe.objects.create(name_de=name, type=self.beast, tier=1).extensions.add(
                self.world.extension
            )
        text, after = read()
        self.assertIn("* [Rat](", text)
        self.assertEqual(before, after)


class ExtensionFoesTest(FoeEditTestCase):
    """``/extensions/``: what a reader may see, and canon foes per extension."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.core_extension = Extension.objects.create(
            name_de="Kern", name_en="Core", identifier="core", is_mandatory=True
        )
        cls.ancient = Extension.objects.create(
            name_de="Antike", name_en="Antiquity", identifier="ca", type="e"
        )
        cls.retired = Extension.objects.create(
            name_de="Alt", identifier="retired", type="x", is_active=False
        )
        cls.hidden_world = Extension.objects.create(
            name_de="Geheim", identifier="secret-world", type="w"
        )
        World.objects.create(
            name_de="Geheimwelt",
            brand_name_de="Geheim",
            slug="secret",
            extension=cls.hidden_world,
            is_active=False,
        )
        cls.core.extensions.add(cls.ancient)
        Foe.objects.filter(pk=cls.core.pk).update(role="standard", tier=1)
        # Homebrew in the epoch is not canon.
        cls.foe.extensions.add(cls.ancient)

    def test_the_index_lists_what_the_reader_may_see_with_canon_counts(self):
        text = self.call("read", path="/extensions/index.md", lang="en")
        self.assertIn(
            "* [Antiquity](/extensions/ca/foes/index.md) - `ca`, epoch, canon foes: 1",
            text,
        )
        self.assertIn("## Core\n\n* [Core](/extensions/core/foes/index.md)", text)
        self.assertNotIn("retired", text)
        self.assertNotIn("secret-world", text)
        self.assertNotIn("Write to", text)
        admin = self.call("read", token=self.admin_token, path="/extensions/index.md")
        self.assertIn("`retired`", admin)
        self.assertIn("`secret-world`", admin)
        for hidden in ("retired", "secret-world"):
            with self.subTest(hidden=hidden):
                self.call(
                    "read",
                    expect_error=True,
                    path=f"/extensions/{hidden}/foes/index.md",
                )
        # A foe document names only the extensions the reader may see.
        self.core.extensions.add(self.retired, self.hidden_world)
        self.assertIn('extensions: ["ca"]', self.call("read", path="/foes/wolf.md"))
        self.assertIn(
            'extensions: ["ca", "retired", "secret-world"]',
            self.call("read", token=self.admin_token, path="/foes/wolf.md"),
        )
        self.assertIn("Extensions", self.call("read", path="/index.md"))

        foes = self.call("read", path="/extensions/ca/foes/index.md", lang="en")
        self.assertIn("* [Wolf](/foes/wolf.md) - standard, tier 1", foes)
        self.assertNotIn("Ash hound", foes)
        self.assertNotIn("Write here", foes)

    def test_only_a_superuser_creates_canon_foes_of_an_extension(self):
        epoch = "/extensions/ca/foes/"
        for token in (self.token, self.gm_token):
            with self.subTest(token=token):
                text = self.write(
                    epoch,
                    {"name": "Legionary", "type": "Beast"},
                    token=token,
                    expect_error=True,
                )
                self.assertIn("Only a superuser may create canon foes.", text)
        self.assertFalse(Foe.objects.filter(name_en="Legionary").exists())

        admin = self.call("read", token=self.admin_token, path=f"{epoch}index.md")
        self.assertIn("Write here to create a canon foe", admin)
        path = self.write(
            epoch,
            {
                "name": "Legionary",
                "type": "Beast",
                "role": "standard",
                "tier": 2,
                "extensions": ["core"],
            },
            token=self.admin_token,
        ).removeprefix("Saved ")
        foe = Foe.objects.get(name_en="Legionary")
        self.assertEqual(path, f"/foes/{foe.slug}.md")
        self.assertFalse(foe.is_homebrew)
        self.assertEqual(set(foe.extensions.all()), {self.ancient, self.core_extension})
        self.assertEqual((foe.role, foe.tier), ("standard", 2))
        self.assertIn(
            "Legionary", self.call("read", path=f"{epoch}index.md", lang="en")
        )
        text = self.write(
            "/extensions/nowhere/foes/",
            {"name": "X", "type": "Beast"},
            token=self.admin_token,
            expect_error=True,
        )
        self.assertIn("No such extension", text)
