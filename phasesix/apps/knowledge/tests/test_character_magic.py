from apps.characters.models import CharacterSpellTemplate
from apps.knowledge.tests.test_character_traits import CharacterTestCase
from apps.magic.models import (
    BaseSpell,
    SpellOrigin,
    SpellTemplate,
    SpellTemplateCategory,
    SpellType,
    SpellVariant,
)
from apps.potions.models import Recipe, RecipeCategory, RecipeDifficulty
from apps.rules.models import Template, TemplateCategory, TemplateModifier
from apps.worlds.models import World


class SpellsTest(CharacterTestCase):
    """``self.pc`` has 3 spell points and a template unlocking ``Ember``."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.pc.lineage.base_spell_points = 3
        cls.pc.lineage.save()
        cls.ember = SpellOrigin.objects.create(name_de="Glut", name_en="Ember")
        locked = SpellOrigin.objects.create(name_de="Eis", name_en="Ice")
        mage = Template.objects.create(
            name_de="Mage",
            category=TemplateCategory.objects.create(name_de="Magic"),
            cost=0,
        )
        TemplateModifier.objects.create(template=mage, unlocks_spell_origin=cls.ember)
        cls.pc.charactertemplate_set.create(template=mage)
        kind = SpellType.objects.create(
            name_de="Feuer",
            name_en="Fire",
            reference_attribute=cls.attributes["logic"].attribute,
        )
        variant = SpellVariant.objects.create(name_de="Hell")

        def spell(name, origin, cost):
            spell = BaseSpell.objects.create(
                name_de=name,
                name_en=name,
                rules_de=f"{name} rules",
                rules_en=f"{name} rules",
                spell_point_cost=cost,
                type=kind,
                variant=variant,
                origin=origin,
            )
            spell.extensions.add(cls.world)
            return spell

        cls.spark = spell("Spark", cls.ember, 1)
        cls.blaze = spell("Blaze", cls.ember, 3)
        cls.frost = spell("Frost", locked, 1)
        category = SpellTemplateCategory.objects.create(name_de="Kraft")
        cls.wide = SpellTemplate.objects.create(
            name_de="Wide", name_en="Wide", category=category, spell_point_cost=1
        )
        cls.huge = SpellTemplate.objects.create(
            name_de="Huge", name_en="Huge", category=category, spell_point_cost=5
        )
        # Another world's template: not offered to the character.
        cls.alien = SpellTemplate.objects.create(
            name_de="Alien", name_en="Alien", category=category, spell_point_cost=1
        )
        for template in (cls.wide, cls.huge):
            template.extensions.add(cls.world)
        cls.alien.extensions.add(cls.elsewhere)

    def test_spells_from_unlocked_origins_within_spell_points(self):
        available = self.call("read", path=self.path("spells", "available.md"))
        self.assertIn(
            f"* [Spark](/spells/{self.spark.pk}.md) - id {self.spark.pk}", available
        )
        self.assertIn("Spell points available: 3", available)
        self.assertNotIn("Frost", available)
        index = self.path("spells")
        self.assertIn(
            "use an id from",
            self.write(index, {"id": self.frost.pk}, expect_error=True),
        )
        path = self.write(index, {"id": self.spark.pk})
        row = self.pc.characterspell_set.get()
        self.assertEqual(path, self.path("spells", f"{row.pk}.md"))
        self.assertIn("Spark rules", self.call("read", path=path))
        text = self.write(index, {"id": self.blaze.pk}, expect_error=True)
        self.assertIn("Not enough spell points: Blaze costs 3", text)

        self.call("delete", path=path)
        self.assertFalse(self.pc.characterspell_set.exists())

    def test_spell_templates_modify_a_spell_of_the_character(self):
        spell = self.pc.characterspell_set.create(spell=self.spark)
        other = self.other_pc.characterspell_set.create(spell=self.spark)
        setting = World.objects.create(
            name_de="Welt",
            slug="magic-world",
            extension=self.world,
            visibility=World.Visibility.PUBLIC,
        )
        index = self.path("spell-templates")
        available = self.call("read", path=self.path("spell-templates", "available.md"))
        document = f"/spell-templates/{self.wide.pk}.md"
        self.assertIn(
            f"* [Wide]({document}) - id {self.wide.pk}; spell points 1", available
        )
        self.assertNotIn("Alien", available)

        for fields, message in (
            ({"id": self.alien.pk, "spell": spell.pk}, "use an id from"),
            ({"id": self.wide.pk}, "spell: required"),
            ({"id": self.wide.pk, "spell": other.pk}, "use an id from"),
            ({"id": self.huge.pk, "spell": spell.pk}, "Not enough spell points"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(index, fields, expect_error=True))
        path = self.write(index, {"id": self.wide.pk, "spell": spell.pk})
        row = spell.characterspelltemplate_set.get()
        self.assertEqual(path, self.path("spell-templates", f"{row.pk}.md"))
        self.assertIn(f"on Spark; document: {document}", self.call("read", path=index))
        self.assertIn(f'catalog: "{document}"', self.call("read", path=path))
        # In a world the reader may not see, the document is closed: no link.
        setting.visibility = World.Visibility.PRIVATE
        setting.save()
        self.assertNotIn("document:", self.call("read", path=index))
        self.assertNotIn("catalog:", self.call("read", path=path))
        self.assertIn(
            'spell_templates: ["Wide"]',
            self.call("read", path=self.path("spells", f"{spell.pk}.md")),
        )
        self.assertIn(
            "remove the spell instead",
            self.call("delete", expect_error=True, path=path),
        )
        self.assertTrue(CharacterSpellTemplate.objects.filter(pk=row.pk).exists())

        # A new affinity replaces the old one and gives its spell points back: with
        # 1 point left, Glow fits, and Dark (1) fits after it because Glow goes.
        affinities = {}
        for name in ("Glow", "Dark"):
            template = SpellTemplate.objects.create(
                name_de=name, name_en=name, category=self.wide.category
            )
            template.extensions.add(self.world)
            template.spelltemplatemodifier_set.create(
                variant_change=SpellVariant.objects.create(name_de=name, name_en=name)
            )
            affinities[name] = template
        for name in ("Glow", "Dark"):
            self.write(index, {"id": affinities[name].pk, "spell": spell.pk})
        self.assertEqual(
            sorted(str(t) for t in spell.characterspelltemplate_set.all()),
            ["Dark", "Wide"],
        )
        self.assertEqual(str(spell.variant), "Dark")


class RecipesTest(CharacterTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        category = RecipeCategory.objects.create(name_de="Tränke", name_en="Potions")
        difficulty = RecipeDifficulty.objects.create(name_de="leicht", name_en="easy")

        def recipe(name, extension):
            obj = Recipe.objects.create(
                name_de=name, name_en=name, category=category, difficulty=difficulty
            )
            obj.extensions.add(extension)
            return obj

        cls.salve = recipe("Salve", cls.world)
        cls.foreign = recipe("Foreign brew", cls.elsewhere)

    def test_add_and_remove_a_recipe(self):
        available = self.call("read", path=self.path("recipes", "available.md"))
        # The catalog links the recipe's document (recipe_objects).
        self.assertIn(
            f"* [Salve](/recipes/{self.salve.pk}.md) - id {self.salve.pk}", available
        )
        self.assertNotIn("Foreign brew", available)
        index = self.path("recipes")
        self.assertIn(
            "use an id from",
            self.write(index, {"id": self.foreign.pk}, expect_error=True),
        )
        path = self.write(index, {"id": self.salve.pk})
        self.assertIn(
            "already has this recipe",
            self.write(index, {"id": self.salve.pk}, expect_error=True),
        )
        self.assertIn("prepared_amount: 0", self.call("read", path=path))
        self.write(
            path, {"prepared_amount": 3}, expect_error=True
        )  # a counter of the sheet
        self.write(path, {}, token=self.outsider_token, expect_error=True)
        self.write(
            index, {"id": self.salve.pk}, token=self.outsider_token, expect_error=True
        )
        self.call("delete", token=self.outsider_token, expect_error=True, path=path)
        self.call("delete", path=path)
        self.assertFalse(self.pc.characterrecipe_set.exists())
