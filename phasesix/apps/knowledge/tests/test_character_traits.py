from apps.characters.models import CharacterReputationAward, CharacterStatusEffect
from apps.horror.models import Quirk, QuirkCategory
from apps.knowledge.tests.test_data import DataTestCase
from apps.rules.models import Attribute, Extension, Skill, StatusEffect
from apps.worlds.models import Language, LanguageGroup


class CharacterTestCase(DataTestCase):
    """``self.pc`` uses the ``Ashes`` world and has the attributes the sheet
    counts for its language and contact slots (two of each)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.world = cls.campaign.world_extension
        cls.world.is_active = True
        cls.world.save()
        cls.pc.extensions.add(cls.world)
        cls.elsewhere = Extension.objects.create(
            name_de="Elsewhere", identifier="elsewhere", is_active=True
        )
        cls.attributes = {}
        for identifier in ("strength", "education", "logic", "charm", "attractiveness"):
            attribute = Attribute.objects.create(
                name_de=identifier.title(),
                name_en=identifier.title(),
                identifier=identifier,
                kind="phy",
            )
            cls.attributes[identifier] = cls.pc.characterattribute_set.create(
                attribute=attribute
            )

    def path(self, relation, name="index.md"):
        return f"/characters/{self.pc.slug}/{relation}/{name}"

    def write(self, path, fields, token=None, expect_error=False):
        return self.call(
            "write", token=token, expect_error=expect_error, path=path, fields=fields
        ).removeprefix("Saved ")


class AttributesTest(CharacterTestCase):
    def test_list_and_row_show_values(self):
        row = self.attributes["strength"]
        listing = self.call("read", path=self.path("attributes"))
        self.assertIn(
            f"* [Strength]({self.path('attributes', f'{row.pk}.md')}) - "
            "value 1 (base 1, modifier +0)",
            listing,
        )
        self.assertIn("cannot be added or removed", listing)
        doc = self.call("read", path=self.path("attributes", f"{row.pk}.md"))
        self.assertIn('type: "character-attribute"', doc)
        self.assertIn("value: 1", doc)

    def test_modifier_is_writable_within_range(self):
        row = self.attributes["strength"]
        path = self.path("attributes", f"{row.pk}.md")
        self.write(path, {"modifier": 2})
        row.refresh_from_db()
        self.assertEqual(row.modifier, 2)
        for fields, message in (
            ({"modifier": 11}, "modifier: must be from -10 to 10"),
            ({"modifier": "high"}, "modifier: expected an integer"),
            ({"attribute": 1}, "unknown field 'attribute'; writable: modifier"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(path, fields, expect_error=True))
        self.write(self.path("attributes"), {"id": 1}, expect_error=True)
        self.call("delete", expect_error=True, path=path)
        row.refresh_from_db()
        self.assertEqual(row.modifier, 2)

    def test_non_editor_may_not_change(self):
        row = self.attributes["strength"]
        path = self.path("attributes", f"{row.pk}.md")
        self.call("read", token=self.outsider_token, path=path)
        self.write(path, {"modifier": 3}, token=self.outsider_token, expect_error=True)
        row.refresh_from_db()
        self.assertEqual(row.modifier, 0)


class SkillsTest(CharacterTestCase):
    def test_skills_show_values_and_are_read_only(self):
        strength = self.attributes["strength"]
        strength.modifier = 2
        strength.save()
        skill = Skill.objects.create(
            name_de="Klettern",
            name_en="Climbing",
            kind="p",
            reference_attribute_1=strength.attribute,
            reference_attribute_2=strength.attribute,
        )
        row = self.pc.characterskill_set.create(skill=skill)
        path = self.path("skills", f"{row.pk}.md")
        listing = self.call("read", path=self.path("skills"), lang="en")
        self.assertIn("[Climbing]", listing)
        self.assertIn("value 3 (with Strength)", listing)
        self.assertIn("value: 3", self.call("read", path=path))
        text = self.write(path, {"value": 9}, expect_error=True)
        self.assertIn("has no writable fields", text)
        self.call("delete", expect_error=True, path=path)
        self.assertTrue(self.pc.characterskill_set.filter(pk=row.pk).exists())


class LanguagesTest(CharacterTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        group = LanguageGroup.objects.create(name_de="Alt", name_en="Old")
        cls.languages = []
        for name, extension in (
            ("Ashic", cls.world),
            ("Embric", cls.world),
            ("Cindric", cls.world),
            ("Farish", cls.elsewhere),
        ):
            language = Language.objects.create(
                name_de=name,
                name_en=name,
                country_name_de="Land",
                amount_of_people_speaking=10,
                group=group,
            )
            language.extensions.add(extension)
            cls.languages.append(language)

    def test_available_add_and_remove(self):
        ashic, embric, cindric, farish = self.languages
        available = self.call("read", path=self.path("languages", "available.md"))
        self.assertIn(f"* Ashic - id {ashic.pk}", available)
        self.assertIn("Language slots used: 0 of 2", available)
        self.assertNotIn("Farish", available)

        path = self.write(self.path("languages"), {"id": ashic.pk})
        row = self.pc.characterlanguage_set.get()
        self.assertEqual(path, self.path("languages", f"{row.pk}.md"))
        self.assertIn(
            "already has this language",
            self.write(self.path("languages"), {"id": ashic.pk}, expect_error=True),
        )
        text = self.write(self.path("languages"), {"id": farish.pk}, expect_error=True)
        self.assertIn("use an id from", text)

        self.write(self.path("languages"), {"id": embric.pk})
        text = self.write(self.path("languages"), {"id": cindric.pk}, expect_error=True)
        self.assertIn("already knows 2 of 2 languages", text)

        self.call("delete", path=path)
        self.assertEqual(
            list(self.pc.characterlanguage_set.values_list("language", flat=True)),
            [embric.pk],
        )

    def test_non_editor_may_not_add_or_remove(self):
        row = self.pc.characterlanguage_set.create(language=self.languages[0])
        token = self.outsider_token
        self.write(
            self.path("languages"),
            {"id": self.languages[1].pk},
            token=token,
            expect_error=True,
        )
        self.call(
            "delete",
            token=token,
            expect_error=True,
            path=self.path("languages", f"{row.pk}.md"),
        )
        self.assertEqual(list(self.pc.characterlanguage_set.all()), [row])


class QuirksTest(CharacterTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        category = QuirkCategory.objects.create(name_de="Angst", name_en="Fear")
        cls.quirk = Quirk.objects.create(
            name_de="Angst vor Feuer",
            name_en="Fear of fire",
            category=category,
            negative_effects_en="Flees from flames.",
        )
        cls.other_brew = Quirk.objects.create(
            name_de="Fremd",
            category=category,
            is_homebrew=True,
            homebrew_campaign=cls.other_campaign,
        )

    def test_quirks_are_added_only_when_one_is_to_be_chosen(self):
        index = self.path("quirks")
        text = self.write(index, {"id": self.quirk.pk}, expect_error=True)
        self.assertIn("has no quirk to choose", text)

        self.pc.quirks_gained = 1
        self.pc.save()
        available = self.call("read", path=self.path("quirks", "available.md"))
        self.assertIn("Quirks to choose: 1", available)
        self.assertNotIn("Fremd", available)
        self.assertIn(
            "use an id from",
            self.write(index, {"id": self.other_brew.pk}, expect_error=True),
        )
        path = self.write(index, {"id": self.quirk.pk})
        self.assertIn("Flees from flames.", self.call("read", path=path, lang="en"))
        self.call("delete", path=path)
        self.assertFalse(self.pc.characterquirk_set.exists())

    def test_non_editor_may_not_add(self):
        self.pc.quirks_gained = 1
        self.pc.save()
        self.write(
            self.path("quirks"),
            {"id": self.quirk.pk},
            token=self.outsider_token,
            expect_error=True,
        )
        self.assertFalse(self.pc.characterquirk_set.exists())


class StatusEffectsTest(CharacterTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.bleeding = StatusEffect.objects.create(
            name_de="Blutung", name_en="Bleeding", rules_en="Lose 1 health a round."
        )
        cls.retired = StatusEffect.objects.create(
            name_de="Alt", name_en="Retired", is_active=False
        )

    def test_add_change_and_end_an_effect(self):
        index = self.path("status-effects")
        available = self.call(
            "read", path=self.path("status-effects", "available.md"), lang="en"
        )
        self.assertIn(f"* Bleeding - id {self.bleeding.pk}", available)
        self.assertNotIn("Retired", available)

        path = self.write(index, {"id": self.bleeding.pk, "base_value": 2})
        row = self.pc.characterstatuseffect_set.get()
        self.assertEqual(row.base_value, 2)
        self.assertIn(
            "already has this status-effect",
            self.write(index, {"id": self.bleeding.pk}, expect_error=True),
        )
        self.assertIn(
            "use an id from",
            self.write(index, {"id": self.retired.pk}, expect_error=True),
        )
        self.write(path, {"base_value": 3})
        row.refresh_from_db()
        self.assertEqual(row.base_value, 3)
        for value in (0, 21):
            self.assertIn(
                "base_value: must be from 1 to 20",
                self.write(path, {"base_value": value}, expect_error=True),
            )
        self.call("delete", path=path)
        self.assertFalse(CharacterStatusEffect.objects.filter(pk=row.pk).exists())

    def test_default_strength_is_one(self):
        self.write(self.path("status-effects"), {"id": self.bleeding.pk})
        self.assertEqual(self.pc.characterstatuseffect_set.get().base_value, 1)

    def test_non_editor_may_not_change(self):
        self.write(
            self.path("status-effects"),
            {"id": self.bleeding.pk},
            token=self.outsider_token,
            expect_error=True,
        )
        self.assertFalse(self.pc.characterstatuseffect_set.exists())


class ReputationAwardsTest(CharacterTestCase):
    def test_game_master_awards_reputation(self):
        before = self.pc.reputation
        index = self.path("reputation-awards")
        self.assertIn(
            "logged with you as the awarding user",
            self.call("read", token=self.gm_token, path=index),
        )
        path = self.write(
            index, {"amount": 3, "reason": "Saved the mill."}, token=self.gm_token
        )
        award = self.pc.reputation_awards.get()
        self.assertEqual(path, self.path("reputation-awards", f"{award.pk}.md"))
        self.assertEqual((award.amount, award.awarded_by), (3, self.gm))
        self.pc.refresh_from_db()
        self.assertEqual(self.pc.reputation, before + 3)

        doc = self.call("read", path=path)
        self.assertIn("# +3: Saved the mill.", doc)
        self.assertIn('awarded_by: "gm"', doc)
        self.assertIn(
            "cannot be removed", self.call("delete", expect_error=True, path=path)
        )
        self.assertIn(
            "has no writable fields",
            self.write(path, {"amount": 9}, expect_error=True),
        )

    def test_invalid_awards_are_refused(self):
        index = self.path("reputation-awards")
        for fields, message in (
            ({"reason": "x"}, "amount: required"),
            ({"amount": 0}, "amount: must not be 0"),
            ({"amount": 101}, "amount: must be from -100 to 100"),
            ({"amount": "lots"}, "amount: expected an integer"),
            ({"amount": 1, "reason": "x" * 201}, "reason"),
            ({"amount": 1, "awarded_by": 1}, "unknown field 'awarded_by'"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(index, fields, expect_error=True))
        self.assertFalse(CharacterReputationAward.objects.exists())

    def test_non_editor_may_not_award(self):
        self.write(
            self.path("reputation-awards"),
            {"amount": 5},
            token=self.outsider_token,
            expect_error=True,
        )
        self.assertFalse(self.pc.reputation_awards.exists())

    def test_character_links_the_relations(self):
        text = self.call("read", path=f"/characters/{self.pc.slug}.md")
        for name in ("status_effects", "reputation_awards", "spell_templates", "foes"):
            self.assertIn(f"{name}: ", text)
