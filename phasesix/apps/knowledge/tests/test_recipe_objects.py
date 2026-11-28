"""Recipes as documents (``kinds/recipe_objects.py``): their ingredients and
the worlds that can brew them. Reading, writing, permissions, the lists and
search are the shared ones, tested with every type in ``test_rules_objects``."""

from apps.armory.models import Item, ItemType
from apps.knowledge.tests.test_rules_objects import RulesObjectTestCase
from apps.rules.models import Extension
from apps.worlds.models import World


class RecipeIngredientTest(RulesObjectTestCase):
    def test_the_ingredient_list_is_written_as_a_whole(self):
        path = self.path("recipes", "core")
        recipe = self.objects["recipes"][0]
        water = Item.objects.create(
            name_de="Wasser", name_en="Water", type=self.berry.type, weight=1, price=0
        )
        water.extensions.add(self.core)
        token = self.admin_token
        self.write(
            path,
            {
                "ingredients": [
                    {"ingredient": "Moosbeere", "quantity": 2, "unit": "Stück"},
                    {"ingredient": water.pk, "quantity": 1},
                ]
            },
            token=token,
        )
        doc = self.read(path, token=token)
        self.assertEqual(
            doc["ingredients"],
            [
                {"ingredient": "Moss berry", "quantity": 2, "unit": "Piece"},
                {"ingredient": "Water", "quantity": 1},
            ],
        )
        # The body links the items' documents.
        self.assertIn(
            f"2 Piece [Moss berry](/items/{self.berry.pk}.md), "
            f"1 [Water](/items/{water.pk}.md)",
            doc["text"],
        )
        # Change one, drop the other.
        self.write(
            path,
            {"ingredients": [{"ingredient": "Moss berry", "quantity": 5}]},
            token=token,
        )
        self.assertEqual(
            list(recipe.recipeingredient_set.values_list("ingredient", "quantity")),
            [(self.berry.pk, 5)],
        )
        for rows, message in (
            (
                [{"ingredient": "Drachenblut", "quantity": 1}],
                "ingredients[1].ingredient: no choice 'Drachenblut'; use an id or "
                "the exact name (search finds them)",
            ),
            ([{"ingredient": "Moosbeere"}], "ingredients[1].quantity: required"),
            ([{"ingredient": "Moosbeere", "quantity": 0}], "ingredients[1].quantity"),
            (
                [
                    {"ingredient": "Moosbeere", "quantity": 1},
                    {"ingredient": self.berry.pk, "quantity": 2},
                ],
                "is listed twice",
            ),
            ([{"ingredient": "Moosbeere", "quantity": 1, "unit": "Fass"}], "of: Piece"),
        ):
            with self.subTest(rows=rows):
                self.assertIn(
                    message,
                    self.write(
                        path, {"ingredients": rows}, token=token, expect_error=True
                    ),
                )
        # Refused lists change nothing.
        self.assertEqual(recipe.recipeingredient_set.count(), 1)
        # Only who may change the recipe changes its ingredients.
        self.write(
            path,
            {"ingredients": []},
            token=self.gm_token,
            expect_error=True,
        )

    def test_the_result_item_is_written_by_name_or_id(self):
        path = self.path("recipes", "core")
        recipe = self.objects["recipes"][0]
        token = self.admin_token
        self.write(path, {"result_item": "Moosbeere"}, token=token)
        self.assertIn(
            f"result item: [Moss berry](/items/{self.berry.pk}.md)",
            self.read(path, token=token)["text"],
        )
        recipe.refresh_from_db()
        self.assertEqual(recipe.result_item, self.berry)
        self.assertEqual(recipe.as_dict()["result_item"], recipe.result_item.name)
        self.write(path, {"result_item": None}, token=token)
        recipe.refresh_from_db()
        self.assertIsNone(recipe.result_item)

    def test_a_canon_recipe_takes_canon_items_only(self):
        brewed_item = Item.objects.create(
            name_de="Hausgebraut",
            type=self.berry.type,
            weight=0,
            price=0,
            is_homebrew=True,
            homebrew_campaign=self.campaign,
            created_by=self.user,
        )
        rows = [{"ingredient": brewed_item.pk, "quantity": 1}]
        # A superuser reads every homebrew, but its name would show to every
        # reader of the canon recipe: as an ingredient or as its result.
        for fields in ({"ingredients": rows}, {"result_item": brewed_item.pk}):
            with self.subTest(fields=fields):
                self.assertIn(
                    "no choice",
                    self.write(
                        self.path("recipes", "core"),
                        fields,
                        token=self.admin_token,
                        expect_error=True,
                    ),
                )
        # The campaign's homebrew recipe takes it.
        self.write(
            self.path("recipes"), {"ingredients": rows, "result_item": brewed_item.pk}
        )
        self.assertEqual(
            self.objects["recipes"][1]
            .__class__.objects.get(pk=self.objects["recipes"][1].pk)
            .result_item,
            brewed_item,
        )
        self.assertEqual(
            list(
                self.objects["recipes"][1].recipeingredient_set.values_list(
                    "ingredient", flat=True
                )
            ),
            [brewed_item.pk],
        )

    def test_an_ingredient_must_be_readable_for_the_writer(self):
        hidden = Item.objects.create(
            name_de="Geheimkraut",
            type=self.berry.type,
            weight=0,
            price=0,
            is_homebrew=True,
            created_by=self.outsider,
        )
        self.assertIn(
            "no choice",
            self.write(
                self.path("recipes"),
                {"ingredients": [{"ingredient": hidden.pk, "quantity": 1}]},
                expect_error=True,
            ),
        )


class RecipeWorldsTest(RulesObjectTestCase):
    """Two worlds: Nebelreich has the alchemy extension as a fixed extension,
    Glutland is the recipe's own; the herb grows only in Glutland."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        alchemy = Extension.objects.create(
            name_de="Alchemie", identifier="recipe-alchemy", type="x"
        )
        worlds = {}
        for name, slug in (("Nebelreich", "nebelreich"), ("Glutland", "glutland")):
            extension = Extension.objects.create(
                name_de=name, identifier=f"recipe-{slug}", type="w"
            )
            worlds[slug] = World.objects.create(
                name_de=name,
                brand_name_de=name,
                slug=slug,
                is_core=True,
                is_active=True,
                extension=extension,
                created_by=cls.gm,
            )
        worlds["nebelreich"].extension.fixed_extensions.add(alchemy)
        cls.fog, cls.glow = worlds["nebelreich"], worlds["glutland"]
        cls.herb = Item.objects.create(
            name_de="Glutkraut",
            name_en="Ember herb",
            type=ItemType.objects.create(name_de="Pflanzen"),
            weight=0,
            price=1,
        )
        cls.herb.extensions.add(cls.glow.extension)
        cls.recipe = cls.objects["recipes"][0]
        cls.recipe.extensions.set([alchemy, cls.glow.extension])
        for item, quantity in ((cls.berry, 2), (cls.herb, 1)):
            cls.recipe.recipeingredient_set.create(ingredient=item, quantity=quantity)

    def test_the_recipe_names_the_worlds_that_can_brew_it(self):
        doc = self.read(self.path("recipes", "core"))
        worlds = {entry["world"]: entry for entry in doc["worlds"]}
        self.assertEqual(
            worlds["/worlds/glutland.md"],
            {"world": "/worlds/glutland.md", "brewable": True, "missing": []},
        )
        self.assertEqual(
            worlds["/worlds/nebelreich.md"],
            {
                "world": "/worlds/nebelreich.md",
                "brewable": False,
                "missing": [f"/items/{self.herb.pk}.md"],
            },
        )
        self.assertIn("* brewable in: Glutland", doc["text"])
        self.assertIn(
            f"* missing in Nebelreich: 1 [Ember herb](/items/{self.herb.pk}.md)",
            doc["text"],
        )

    def test_a_world_lists_its_recipes_with_what_is_missing(self):
        glow = self.call("read", path="/worlds/glutland/recipes/index.md", lang="en")
        self.assertIn("## Brewable", glow)
        self.assertIn(f"/recipes/{self.recipe.pk}.md", glow)
        fog = self.call("read", path="/worlds/nebelreich/recipes/index.md", lang="en")
        self.assertIn("## Missing ingredients", fog)
        self.assertIn("missing: 1 [Ember herb]", fog)
        self.assertNotIn("## Brewable", fog)
        # The world's own documents link the list.
        self.assertIn(
            "/worlds/nebelreich/recipes/index.md",
            self.call("read", path="/worlds/nebelreich.md"),
        )
        # Homebrew recipes are not the world's.
        self.assertNotIn(
            f"/recipes/{self.objects['recipes'][1].pk}.md",
            glow,
        )
