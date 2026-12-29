import hashlib
import json
import os
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from apps.armory.models import (
    Item,
    ItemBrewingEffect,
    ItemType,
    ProtectionType,
    RiotGear,
    RiotGearType,
    Weapon,
    WeaponType,
)
from apps.body_modifications.models import (
    BodyModification,
    BodyModificationModifier,
    BodyModificationType,
)
from apps.horror.models import Quirk, QuirkCategory
from apps.magic.models import (
    BaseSpell,
    SpellOrigin,
    SpellTemplate,
    SpellTemplateCategory,
    SpellType,
    SpellVariant,
)
from apps.portal.models import Profile
from apps.potions.models import (
    Recipe,
    RecipeCategory,
    RecipeDifficulty,
    RecipeIngredient,
    RecipeIngredientUnit,
)
from apps.rulebook.models import Book, WorldBook, WorldBookSections
from apps.rules.models import (
    Attribute,
    Extension,
    Foe,
    FoeFeature,
    FoeResistanceOrWeakness,
    FoeType,
    Knowledge,
    Lineage,
    Skill,
    Template,
    TemplateCategory,
    TemplateModifier,
)
from apps.worlds.models import World


class DumpApiViewRecipeTests(TestCase):
    def test_recipes_dump_uses_recursive_natural_keys_and_extension_filtering(self):
        user = User.objects.create_user(username="dump-user")
        Profile.objects.filter(user=user).update(api_key="secret")

        core = Extension.objects.create(
            name_de="Kern",
            name_en="Core",
            identifier="core",
            is_mandatory=True,
            fa_icon_latex="core-icon",
        )
        alchemy = Extension.objects.create(
            name_de="Alchemie",
            name_en="Alchemy",
            identifier="alchemy",
            fa_icon_latex="alchemy-icon",
        )
        other = Extension.objects.create(
            name_de="Andere",
            name_en="Other",
            identifier="other",
            is_active=False,
        )

        # potions migration 0005 already seeds the "Potions" category.
        category, _ = RecipeCategory.objects.update_or_create(
            name_en="Potions",
            defaults={
                "name_de": "Traenke",
                "description_de": "Gebräue",
                "description_en": "Brewed concoctions",
            },
        )
        difficulty = RecipeDifficulty.objects.create(
            name_de="Einfach",
            name_en="Simple",
        )
        unit = RecipeIngredientUnit.objects.create(
            name_de="Prise",
            name_en="Pinch",
        )
        item_type = ItemType.objects.create(
            name_de="Kraut",
            name_en="Herb",
            description_de="Zutat",
            description_en="Ingredient",
        )
        ingredient = Item.objects.create(
            name_de="Mondkraut",
            name_en="Moon herb",
            description_de="Silbrige Blätter",
            description_en="Silver leaves",
            rules_en="Heals one wound.",
            type=item_type,
            weight=Decimal("0.10"),
            price=Decimal("3.00"),
        )
        ingredient.extensions.add(core)

        recipe = Recipe.objects.create(
            category=category,
            difficulty=difficulty,
            name_de="Heiltrank",
            name_en="Healing potion",
            description_de="Heilt Wunden",
            description_en="Restores health",
            expected_amount=2,
            result_item=Item.objects.create(
                name_de="Heiltrank",
                name_en="Healing draught",
                type=item_type,
                weight=Decimal("0.20"),
                price=Decimal("12.00"),
            ),
        )
        recipe.extensions.add(alchemy)
        RecipeIngredient.objects.create(
            recipe=recipe,
            ingredient=ingredient,
            quantity=3,
            unit=unit,
        )

        filtered_recipe = Recipe.objects.create(
            category=category,
            difficulty=difficulty,
            name_de="Schattenelixier",
            name_en="Shadow elixir",
        )
        filtered_recipe.extensions.add(other)

        response = self.client.get(
            reverse("api:dump_api", kwargs={"model": "recipes"}),
            headers={"authorization": "secret", "accept-language": "en"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            [
                {
                    "name": "Potions",
                    "description": "Brewed concoctions",
                    "objects": [
                        {
                            "extensions": [
                                {
                                    "name": "Alchemy",
                                    "identifier": "alchemy",
                                    "icon": "alchemy-icon",
                                }
                            ],
                            "name": "Healing potion",
                            "description": "Restores health",
                            "category": "Potions",
                            "difficulty": "Simple",
                            "knowledge": None,
                            "knowledge_skill": None,
                            "minimum_roll_modifier": 0,
                            "successes_needed": 1,
                            "expected_amount": 2,
                            "result_item": "Healing draught",
                            "ingredients": [
                                {
                                    "ingredient": "Moon herb",
                                    "ingredient_type": "Herb",
                                    "ingredient_description": "Silver leaves",
                                    "ingredient_rules": "Heals one wound.",
                                    "quantity": 3,
                                    "unit": "Pinch",
                                }
                            ],
                        }
                    ],
                }
            ],
        )


class DumpApiViewWikiTagTests(TestCase):
    def test_dump_replaces_wiki_links_with_labels_and_drops_wiki_images(self):
        user = User.objects.create_user(username="dump-user")
        Profile.objects.filter(user=user).update(api_key="secret")
        core = Extension.objects.create(
            name_de="Kern",
            name_en="Core",
            identifier="core",
            is_mandatory=True,
        )
        item_type = ItemType.objects.create(
            name_de="Reittier",
            name_en="Mount",
            description_de="Tiere der [[die-stamme-der-barbaren|Barbaren]]",
            description_en="Animals of the [[die-stamme-der-barbaren|barbarians]]",
        )
        item = Item.objects.create(
            name_de="Streifenpferd",
            name_en="Striped horse",
            description_de="Gezüchtet in [[ostmark]].{{streifenpferd|float-end}}",
            description_en="Bred in [[ostmark]].{{streifenpferd|float-end}}",
            type=item_type,
            weight=Decimal("400.00"),
            price=Decimal("300.00"),
        )
        item.extensions.add(core)

        response = self.client.get(
            reverse("api:dump_api", kwargs={"model": "items"}),
            headers={"authorization": "secret", "accept-language": "en"},
        )

        self.assertEqual(response.status_code, 200)
        dumped_type = next(t for t in response.json() if t["name"] == "Mount")
        self.assertEqual(dumped_type["description"], "Animals of the barbarians")
        self.assertEqual(
            [o["description"] for o in dumped_type["objects"]], ["Bred in ostmark."]
        )


class DumpApiViewWorldScopingTests(TestCase):
    def setUp(self):
        user = User.objects.create_user(username="dump-user")
        Profile.objects.filter(user=user).update(api_key="secret")
        self.core = Extension.objects.create(
            name_en="Core", identifier="core", is_mandatory=True
        )
        self.tirakan = Extension.objects.create(
            name_en="Tirakan", identifier="tirakan", type="w"
        )
        self.nexus = Extension.objects.create(
            name_en="Nexus", identifier="nexus", type="w"
        )
        self.horror = Extension.objects.create(name_en="Horror", identifier="horror")
        self.disabled = Extension.objects.create(
            name_en="Disabled", identifier="disabled", is_active=False
        )
        book = Book.objects.create(name_en="Rules")
        for name, extension in (("Tirakan", self.tirakan), ("Nexus", self.nexus)):
            world = World.objects.create(
                name_en=name, slug=name.lower(), extension=extension
            )
            # Both have a rulebook, so the generic book keeps their content (RB9).
            WorldBook.objects.create(
                world=world, book=book, book_title_en=name, book_claim_en="Claim"
            )

        self.beasts = FoeType.objects.create(name_en="Beasts")
        self.robots = FoeType.objects.create(name_en="Robots")
        for name, foe_type, extension in [
            ("Rat", self.beasts, self.core),
            ("Striped horse", self.beasts, self.tirakan),
            ("Drone", self.robots, self.nexus),
            ("Ghoul", self.beasts, self.horror),
            ("Forgotten", self.beasts, self.disabled),
        ]:
            Foe.objects.create(name_en=name, type=foe_type).extensions.add(extension)
        Foe.objects.create(
            name_en="Homebrew rat", type=self.beasts, is_homebrew=True
        ).extensions.add(self.core)

    def dump(self, world=None, language="en", model="foes"):
        params = {"world": world} if world else {}
        return self.client.get(
            reverse("api:dump_api", kwargs={"model": model}),
            params,
            headers={"authorization": "secret", "accept-language": language},
        )

    def foe_names(self, response):
        self.assertEqual(response.status_code, 200)
        return {
            category["name"]: sorted(foe["name"] for foe in category["objects"])
            for category in response.json()
        }

    def test_world_dump_contains_world_and_core_foes_only(self):
        every_active_extension = {
            "Beasts": ["Ghoul", "Rat", "Striped horse"],
            "Robots": ["Drone"],
        }
        for world, expected in (
            ("tirakan", {"Beasts": ["Rat", "Striped horse"]}),
            ("nexus", {"Beasts": ["Rat"], "Robots": ["Drone"]}),
            # The PhaseSix dump has the foes of every active extension.
            ("phasesix", every_active_extension),
            (None, every_active_extension),
        ):
            with self.subTest(world=world):
                self.assertEqual(self.foe_names(self.dump(world)), expected)

    def test_a_hidden_foe_is_missing_in_the_dump_of_that_world_only(self):
        epoch = Extension.objects.create(
            name_en="Modern", identifier="modern", type="e"
        )
        for world in (self.tirakan, self.nexus):
            world.fixed_epoch = epoch
            world.save()
        officer = Foe.objects.create(name_en="Officer", type=self.robots)
        officer.extensions.add(epoch)
        officer.hidden_in_worlds.add(self.tirakan)

        for world, robots in (
            ("tirakan", None),
            ("nexus", ["Drone", "Officer"]),
            ("phasesix", ["Drone", "Officer"]),
            (None, ["Drone", "Officer"]),
        ):
            with self.subTest(world=world):
                self.assertEqual(self.foe_names(self.dump(world)).get("Robots"), robots)

    def test_the_generic_book_leaves_out_what_only_bookless_worlds_have(self):
        """RB9: in the phasesix dump an object only of worlds without a rulebook
        drops out, in every dumped kind; one that also has a book world or a
        genre extension stays; the bookless world's own dump keeps it."""
        from apps.armory.models import WeaponModification, WeaponModificationType
        from apps.pantheon.models import Entity, EntityCategory
        from apps.vehicles.models import Vehicle, VehicleMachinery, VehicleType

        valken = Extension.objects.create(
            name_en="Valken", identifier="valken", type="w"
        )
        World.objects.create(name_en="Valken", slug="valken", extension=valken)
        mind = Attribute.objects.create(name_en="Mind", identifier="mind", kind="per")
        spell_fields = {
            "origin": SpellOrigin.objects.create(name_en="Arcane"),
            "type": SpellType.objects.create(name_en="Hex", reference_attribute=mind),
            "variant": SpellVariant.objects.create(name_en="Attack"),
            "spell_point_cost": 1,
            "rules_en": "-",
        }
        kinds = {
            "templates": lambda n: Template.objects.create(
                name_en=n,
                category=TemplateCategory.objects.get_or_create(name_en="T")[0],
            ),
            "weapons": lambda n: Weapon.objects.create(
                name_en=n,
                type=WeaponType.objects.get_or_create(name_en="W")[0],
                weight=1,
                price=1,
            ),
            "weapon_modifications": lambda n: WeaponModification.objects.create(
                name_en=n,
                type=WeaponModificationType.objects.get_or_create(name_en="M")[0],
                price=1,
            ),
            "riot_gear": lambda n: RiotGear.objects.create(
                name_en=n,
                type=RiotGearType.objects.get_or_create(name_en="R")[0],
                weight=1,
                price=1,
            ),
            "items": lambda n: Item.objects.create(
                name_en=n,
                type=ItemType.objects.get_or_create(name_en="I")[0],
                weight=1,
                price=1,
            ),
            "spells": lambda n: BaseSpell.objects.create(name_en=n, **spell_fields),
            "spell_templates": lambda n: SpellTemplate.objects.create(
                name_en=n,
                category=SpellTemplateCategory.objects.get_or_create(name_en="S")[0],
            ),
            "body_modifications": lambda n: BodyModification.objects.create(
                name_en=n,
                description_en="-",
                type=BodyModificationType.objects.get_or_create(name_en="B")[0],
                price=1,
            ),
            "foes": lambda n: Foe.objects.create(name_en=n, type=self.beasts),
            "recipes": lambda n: Recipe.objects.create(
                name_en=n,
                category=RecipeCategory.objects.get_or_create(name_en="P")[0],
                difficulty=RecipeDifficulty.objects.get_or_create(name_en="D")[0],
            ),
            "vehicles": lambda n: Vehicle.objects.create(
                name_en=n, type=VehicleType.objects.get_or_create(name_en="V")[0]
            ),
            "vehicle_machinery": lambda n: VehicleMachinery.objects.create(name_en=n),
            "entities": lambda n: Entity.objects.create(
                name_en=n, category=EntityCategory.objects.get_or_create(name_en="E")[0]
            ),
        }
        variants = {
            "only Valken": [valken],
            "Valken and Tirakan": [valken, self.tirakan],
            "Valken and Horror": [valken, self.horror],
        }
        for kind, make in kinds.items():
            for variant, extensions in variants.items():
                make(f"{kind}: {variant}").extensions.add(*extensions)

        def names(world, kind):
            response = self.dump(world, model=kind)
            self.assertEqual(response.status_code, 200)
            return {
                obj["name"]
                for category in response.json()
                for obj in category["objects"]
                if obj["name"].startswith(f"{kind}: ")
            }

        for kind in kinds:
            with self.subTest(kind=kind):
                self.assertEqual(
                    names("phasesix", kind),
                    {f"{kind}: Valken and Tirakan", f"{kind}: Valken and Horror"},
                )
                self.assertEqual(
                    names("valken", kind), {f"{kind}: {v}" for v in variants}
                )

    def test_spell_and_spell_template_dumps_follow_the_world(self):
        origin = SpellOrigin.objects.create(name_en="Arcane")
        spell_fields = {
            "origin": origin,
            "type": SpellType.objects.create(
                name_en="Hex",
                reference_attribute=Attribute.objects.create(
                    name_en="Mind", identifier="mind", kind="per"
                ),
            ),
            "variant": SpellVariant.objects.create(name_en="Attack"),
            "spell_point_cost": 1,
        }
        category = SpellTemplateCategory.objects.create(name_en="Form")
        for name, extension in (("Lizard bolt", self.tirakan), ("Dread", self.horror)):
            BaseSpell.objects.create(
                name_en=name,
                rules_en="-",
                duration_en="1",
                duration_unit="hours",
                **spell_fields,
            ).extensions.add(extension)
            SpellTemplate.objects.create(
                name_en=f"{name} form", category=category
            ).extensions.add(extension)
        BaseSpell.objects.create(
            name_en="Homebrew bolt", rules_en="-", is_homebrew=True, **spell_fields
        ).extensions.add(self.tirakan)

        for world, spells in (
            ("tirakan", ["Lizard bolt"]),
            ("nexus", []),
            ("phasesix", ["Dread", "Lizard bolt"]),
        ):
            with self.subTest(world=world):
                expected = {"Arcane": spells} if spells else {}
                dumped = self.foe_names(self.dump(world, model="spells"))
                self.assertEqual(dumped, expected)
                templates = {"Form": [f"{name} form" for name in spells]}
                dumped = self.foe_names(self.dump(world, model="spell_templates"))
                self.assertEqual(dumped, templates if spells else {})
        # Spells and spell templates list their extensions, as items do.
        spell = self.dump("tirakan", model="spells").json()[0]["objects"][0]
        # The unit comes apart from the duration, in its number.
        self.assertEqual((spell["duration"], spell["duration_unit"]), ("1", "hour"))
        template = self.dump("tirakan", model="spell_templates").json()[0]
        for dumped in (spell, template["objects"][0]):
            self.assertEqual(
                dumped["extensions"],
                [{"name": "Tirakan", "identifier": "tirakan", "icon": ""}],
            )

        # The queries do not grow with the spells and templates.
        def queries(model):
            with CaptureQueriesContext(connection) as context:
                self.assertEqual(self.dump(model=model).status_code, 200)
            return len(context.captured_queries)

        before = {model: queries(model) for model in ("spells", "spell_templates")}
        for n in range(3):
            spell = BaseSpell.objects.create(
                name_en=f"Bolt {n}", rules_en="-", **spell_fields
            )
            spell.extensions.add(self.tirakan, self.horror)
            template = SpellTemplate.objects.create(
                name_en=f"Form {n}", category=category
            )
            template.extensions.add(self.tirakan, self.horror)
            template.spelltemplatemodifier_set.create(
                attribute="range", attribute_modifier=n
            )
        for model, count in before.items():
            with self.subTest(model=model):
                self.assertEqual(queries(model), count)

    def test_dump_keeps_the_rulebook_keys_and_adds_the_encounter_keys(self):
        rat = Foe.objects.get(name_en="Rat")
        Foe.objects.filter(pk=rat.pk).update(
            role=Foe.Role.HORDE,
            tier=1,
            group_size=12,
            motives_and_tactics_en="Swarms whatever bleeds.",
            actions=3,
        )
        FoeFeature.objects.create(
            foe=rat,
            name_en="Pack tactics",
            description_en="Gnaws at [[wound|wounded]] targets first.",
        )
        rat.foeprotection_set.create(
            protection_type=ProtectionType.objects.create(
                name_en="Poison Protection", letter_en="P"
            ),
            value=2,
        )

        response = self.dump("tirakan")

        self.assertEqual(response.status_code, 200)
        foes = {
            foe["name"]: foe
            for category in response.json()
            for foe in category["objects"]
        }
        # The LaTeX rulebook reads these keys; they stay as they are.
        rulebook_keys = {
            "name",
            "short_description",
            "type",
            "health",
            "movement",
            "strength",
            "dexterity",
            "mind",
            "stress_test_succeeded_stress",
            "stress_test_failed_stress",
            "resistances",
            "weaknesses",
            "actions",
            "extensions",
        }
        new_keys = {
            "role",
            "role_display",
            "tier",
            "motives_and_tactics",
            "group_size",
            "features",
            "protections",
            "action_count",
        }
        for name in ("Rat", "Striped horse"):
            with self.subTest(foe=name):
                self.assertEqual(set(foes[name]), rulebook_keys | new_keys)
        self.assertEqual(
            {key: foes["Rat"][key] for key in new_keys},
            {
                "role": "horde",
                "role_display": "Horde",
                "tier": 1,
                "motives_and_tactics": "Swarms whatever bleeds.",
                "group_size": 12,
                # Wiki links are plain text in the dump, in features too.
                "features": [
                    {
                        "name": "Pack tactics",
                        "kind": "passive",
                        "description": "Gnaws at wounded targets first.",
                    }
                ],
                "protections": [
                    {"type": "Poison Protection", "letter": "P", "value": 2}
                ],
                "action_count": 3,
            },
        )
        self.assertEqual(
            {key: foes["Striped horse"][key] for key in new_keys},
            {
                "role": None,
                "role_display": None,
                "tier": None,
                "motives_and_tactics": None,
                "group_size": None,
                "features": [],
                "protections": [],
                "action_count": 2,
            },
        )

    def test_dump_sorts_types_foes_and_their_lists_by_name_in_the_language(self):
        FoeType.objects.filter(pk=self.beasts.pk).update(name_de="Tiere")
        FoeType.objects.filter(pk=self.robots.pk).update(name_de="Roboter")
        Foe.objects.filter(name_en="Rat").update(name_de="Ratte")
        Foe.objects.filter(name_en="Striped horse").update(name_de="Streifenpferd")
        fire = FoeResistanceOrWeakness.objects.create(name_de="Feuer", name_en="Fire")
        acid = FoeResistanceOrWeakness.objects.create(name_de="Säure", name_en="Acid")
        # The German and the English names sort differently; "Ä" goes with "A".
        for name_de, name_en in (("Kobold", "Goblin"), ("Ärgerling", "Nuisance")):
            foe = Foe.objects.create(name_de=name_de, name_en=name_en, type=self.robots)
            # In two extensions of the world, and listed once.
            foe.extensions.add(self.tirakan, self.core)
            foe.resistances.add(fire, acid)
            for action in ("Kratzen", "Beißen"):
                foe.foeaction_set.create(name_de=action, effect_de="1")
        expected = {
            "de": [
                ("Roboter", ["Ärgerling", "Kobold"]),
                ("Tiere", ["Ratte", "Streifenpferd"]),
            ],
            "en": [
                ("Beasts", ["Rat", "Striped horse"]),
                ("Robots", ["Goblin", "Nuisance"]),
            ],
        }
        for language, types in expected.items():
            with self.subTest(language=language):
                response = self.dump("tirakan", language=language)
                self.assertEqual(response.status_code, 200)
                dump = response.json()
                self.assertEqual(
                    [(t["name"], [f["name"] for f in t["objects"]]) for t in dump],
                    types,
                )
                robots = next(t for t in dump if t["name"] in ("Roboter", "Robots"))
                robot = next(
                    f
                    for f in robots["objects"]
                    if f["name"] in ("Ärgerling", "Nuisance")
                )
                self.assertEqual(
                    robot["resistances"],
                    ["Feuer", "Säure"] if language == "de" else ["Acid", "Fire"],
                )
                self.assertEqual(
                    [action["name"] for action in robot["actions"]],
                    ["Kratzen", "Beißen"],
                )
                self.assertEqual(robot["extensions"], ["core", "tirakan"])

    def test_dump_queries_do_not_grow_with_the_foes(self):
        def queries():
            with CaptureQueriesContext(connection) as context:
                self.assertEqual(self.dump().status_code, 200)
            return len(context.captured_queries)

        # One protection from the start: its kinds load in a query of their own.
        normal = ProtectionType.objects.create(name_en="Normal", letter_en="N")
        Foe.objects.get(name_en="Rat").foeprotection_set.create(protection_type=normal)
        before = queries()
        silver = FoeResistanceOrWeakness.objects.create(name_en="Silver")
        for n in range(3):
            foe = Foe.objects.create(name_en=f"Wolf {n}", type=self.beasts)
            foe.extensions.add(self.core, self.horror)
            foe.resistances.add(silver)
            foe.weaknesses.add(silver)
            foe.foeaction_set.create(name_en="Bite", effect_en="1")
            foe.foefeature_set.create(name_en="Pack", description_en="Hunts.")
            foe.foeprotection_set.create(protection_type=normal, value=n + 1)

        self.assertEqual(queries(), before)

    def test_unknown_world_or_model_returns_not_found(self):
        self.assertEqual(self.dump("atlantis").status_code, 404)
        response = self.client.get(
            reverse("api:dump_api", kwargs={"model": "dragons"}),
            headers={"authorization": "secret"},
        )
        self.assertEqual(response.status_code, 404)


class DumpApiViewRulesExportTests(TestCase):
    """Keys the LaTeX rulebook prints: lineage base values on lineage templates,
    the skill of a knowledge modifier, a weapon's rarity, a recipe's brewing
    roll and the entities' alignment."""

    def setUp(self):
        user = User.objects.create_user(username="dump-user")
        Profile.objects.filter(user=user).update(api_key="secret")
        self.core = Extension.objects.create(
            name_en="Core", identifier="core", is_mandatory=True
        )
        self.logic = logic = Attribute.objects.create(
            name_en="Logic", identifier="logic", kind="per"
        )
        self.mechanics = mechanics = Skill.objects.create(
            name_en="Mechanics",
            kind="p",
            reference_attribute_1=logic,
        )
        self.hacking = Knowledge.objects.create(name_en="Hacking", skill=mechanics)
        self.cooking = Knowledge.objects.create(name_en="Cooking")

    def dump(self, model):
        response = self.client.get(
            reverse("api:dump_api", kwargs={"model": model}),
            headers={"authorization": "secret", "accept-language": "en"},
        )
        self.assertEqual(response.status_code, 200)
        return {obj["name"]: obj for c in response.json() for obj in c["objects"]}

    def template(self, name, category, **kwargs):
        template = Template.objects.create(name_en=name, category=category, **kwargs)
        template.extensions.add(self.core)
        return template

    def test_a_lineage_template_carries_its_lineage_base_values(self):
        lineages = TemplateCategory.objects.create(name_en="Lineage")
        talents = TemplateCategory.objects.create(name_en="Talents")
        lineage = Lineage.objects.create(
            name_en="Android",
            rules_en="Does not breathe.",
            base_max_health=6,
            base_max_stress=10,
            base_base_stress=1,
            base_evasion=2,
            base_max_arcana=0,
            base_energy=5,
            base_languages=1,
            base_contacts=2,
            template_points=15,
            base_sockets_head=3,
        )
        brewed = Lineage.objects.create(name_en="Odd", is_homebrew=True)
        self.template("Android", lineages, cost=0, variant_of=lineage)
        self.template(
            "House spirit",
            lineages,
            variant_of=lineage,
            image="template_images/spirit.png",
            image_copyright="Painter",
        )
        self.template("Odd", lineages, variant_of=brewed)
        self.template("Tough", talents)

        templates = self.dump("templates")

        self.assertEqual(
            templates["Android"]["lineage"],
            {
                "name": "Android",
                "rules": "Does not breathe.",
                "npc_only": False,
                "max_health": 6,
                "max_stress": 10,
                "base_stress": 1,
                "max_arcana": 0,
                "spell_points": 0,
                "actions": 2,
                "minimum_roll": 5,
                "bonus_dice": 0,
                "destiny_dice": 0,
                "rerolls": 0,
                "evasion": 2,
                "protection": 0,
                "languages": 1,
                "contacts": 2,
                "template_points": 15,
                "bio_strain": 0,
                "energy": 5,
                "sockets": {
                    "head": 3,
                    "torso": 4,
                    "left_arm": 2,
                    "right_arm": 2,
                    "left_leg": 2,
                    "right_leg": 2,
                },
            },
        )
        for name in ("Android", "House spirit"):
            self.assertEqual(
                templates[name]["variant_of"], {"id": lineage.pk, "name": "Android"}
            )
        self.assertEqual(
            templates["House spirit"]["lineage"], templates["Android"]["lineage"]
        )
        for name in ("Odd", "Tough"):
            self.assertIsNone(templates[name]["lineage"])
            self.assertIsNone(templates[name]["variant_of"])
        for name, values in (
            (
                "House spirit",
                (f"{settings.MEDIA_URL}template_images/spirit.png", "Painter", None),
            ),
            ("Tough", (None, None, None)),
        ):
            keys = ("image", "image_copyright", "image_copyright_url")
            self.assertEqual(tuple(templates[name][key] for key in keys), values)

        # The lineages come with the templates.
        with CaptureQueriesContext(connection) as queries:
            self.dump("templates")
        self.assertFalse([q for q in queries if 'FROM "rules_lineage"' in q["sql"]])

    def test_a_template_has_the_image_of_the_books_world(self):
        """Image, copyright and link come from one source: that of the world, else
        the template's own. The generic book is the world ``phasesix``."""
        worlds = {}
        for identifier in ("phasesix", "tirakan", "nexus"):
            worlds[identifier] = Extension.objects.create(
                name_en=identifier, identifier=identifier, type="w"
            )
            World.objects.create(
                name_en=identifier,
                brand_name_en=identifier,
                slug=identifier,
                extension=worlds[identifier],
            )
        talents = TemplateCategory.objects.create(name_en="Talents")

        def add(name):
            human = self.template(
                name, talents, image="main.png", image_copyright="Painter"
            )
            human.world_images.create(
                world=worlds["tirakan"],
                image="tirakan.png",
                image_copyright_url="https://example.org",
            )
            human.world_images.create(
                world=worlds["phasesix"], image="phasesix.png", image_copyright="Six"
            )

        def dump(**params):
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(
                    reverse("api:dump_api", kwargs={"model": "templates"}),
                    params,
                    headers={"authorization": "secret", "accept-language": "en"},
                )
            objects = {o["name"]: o for c in response.json() for o in c["objects"]}
            return objects, len(queries)

        add("Human")
        self.template("Plain", talents)
        cases = {
            "phasesix": ("phasesix.png", "Six", None),
            "tirakan": ("tirakan.png", None, "https://example.org"),
            "nexus": ("main.png", "Painter", None),
        }
        keys = ("image", "image_copyright", "image_copyright_url")
        counts = {}
        for world, (image, *rest) in cases.items():
            with self.subTest(world=world):
                params = {} if world == "phasesix" else {"world": world}
                objects, counts[world] = dump(**params)
                self.assertEqual(
                    [objects["Human"][key] for key in keys],
                    [f"{settings.MEDIA_URL}{image}", *rest],
                )
                self.assertEqual([objects["Plain"][key] for key in keys], [None] * 3)
        for number in range(4):
            add(f"Human {number}")
        self.assertEqual(dump(world="tirakan")[1], counts["tirakan"])

    def test_knowledge_modifiers_name_the_knowledges_skill(self):
        talents = TemplateCategory.objects.create(name_en="Talents")
        hacker = self.template("Hacker", talents)
        TemplateModifier.objects.create(
            template=hacker, knowledge=self.hacking, knowledge_modifier=1
        )
        TemplateModifier.objects.create(
            template=hacker, knowledge=self.cooking, knowledge_modifier=2
        )
        implants = BodyModificationType.objects.create(name_en="Implants")
        jack = BodyModification.objects.create(
            name_en="Data jack", description_en="A jack.", type=implants, price=1
        )
        jack.extensions.add(self.core)
        BodyModificationModifier.objects.create(
            body_modification=jack, knowledge=self.hacking, knowledge_modifier=2
        )

        hacker_mods = self.dump("templates")["Hacker"]["modifiers"]
        jack_mods = self.dump("body_modifications")["Data jack"]["modifiers"]

        # "knowledge" stays as it was; a knowledge without a skill has no entry.
        self.assertEqual(hacker_mods["knowledge"], {"Hacking": "+1", "Cooking": "+2"})
        self.assertEqual(hacker_mods["knowledge_skills"], {"Hacking": "Mechanics"})
        self.assertEqual(jack_mods["knowledge"], {"Hacking": "+2"})
        self.assertEqual(jack_mods["knowledge_skills"], {"Hacking": "Mechanics"})

    def test_no_homebrew_in_any_kind(self):
        """Homebrew never reaches the rulebook. Foes, spells, vehicles and
        vehicle machinery are checked in their own tests; weapon modifications
        and spell templates can't be homebrew."""
        talents = TemplateCategory.objects.create(name_en="Talents")
        swords = WeaponType.objects.create(name_en="Swords")
        vests = RiotGearType.objects.create(name_en="Vests")
        tools = ItemType.objects.create(name_en="Tools")
        fears = QuirkCategory.objects.create(name_en="Fears")
        implants = BodyModificationType.objects.create(name_en="Implants")
        category, _ = RecipeCategory.objects.get_or_create(name_en="Potions")
        difficulty = RecipeDifficulty.objects.create(name_en="Simple")
        kinds = {
            "templates": lambda **kw: Template.objects.create(category=talents, **kw),
            "weapons": lambda **kw: Weapon.objects.create(
                type=swords, weight=1, price=1, **kw
            ),
            "riot_gear": lambda **kw: RiotGear.objects.create(
                type=vests, weight=1, price=1, **kw
            ),
            "items": lambda **kw: Item.objects.create(
                type=tools, weight=1, price=1, **kw
            ),
            "quirks": lambda **kw: Quirk.objects.create(category=fears, **kw),
            "body_modifications": lambda **kw: BodyModification.objects.create(
                type=implants, description_en="-", price=1, **kw
            ),
            "recipes": lambda **kw: Recipe.objects.create(
                category=category,
                difficulty=difficulty,
                result_item=Item.objects.create(
                    name_en=f"{kw['name_en']} result", type=tools, weight=1, price=1
                ),
                **kw,
            ),
        }
        for model, create in kinds.items():
            for name, is_homebrew in (("Canon", False), ("Brewed", True)):
                obj = create(name_en=f"{name} {model}", is_homebrew=is_homebrew)
                if hasattr(obj, "extensions"):
                    obj.extensions.add(self.core)

        for model in kinds:
            with self.subTest(model=model):
                self.assertEqual(sorted(self.dump(model)), [f"Canon {model}"])

    def test_an_item_has_what_the_rulebook_prints(self):
        tools = ItemType.objects.create(name_en="Tools")
        deck = Item.objects.create(
            name_en="Cyberdeck",
            type=tools,
            weight=1,
            price=500,
            rarity="u",
            attribute=self.logic,
            skill=self.mechanics,
            knowledge=self.hacking,
            usable_in_combat=True,
            dice_roll_string="2d6+1",
        )
        herb = Item.objects.create(name_en="Moon herb", type=tools, weight=0, price=3)
        herb.brewing_effects.add(
            ItemBrewingEffect.objects.create(name_en="Soothing"),
            ItemBrewingEffect.objects.create(name_en="Bitter"),
        )
        for item in (deck, herb):
            item.extensions.add(self.core)

        items = self.dump("items")

        keys = (
            "rarity",
            "rarity_code",
            "usable_in_combat",
            "attribute",
            "skill",
            "knowledge",
            "knowledge_skill",
            "dice_roll_string",
            "brewing_effects",
        )
        self.assertEqual(
            {key: items["Cyberdeck"][key] for key in keys},
            {
                "rarity": "Uncommon",
                "rarity_code": "u",
                "usable_in_combat": True,
                "attribute": "Logic",
                "skill": "Mechanics",
                "knowledge": "Hacking",
                "knowledge_skill": "Mechanics",
                "dice_roll_string": "2d6+1",
                "brewing_effects": [],
            },
        )
        self.assertEqual(
            {key: items["Moon herb"][key] for key in keys},
            {
                "rarity": "Common",
                "rarity_code": "c",
                "usable_in_combat": False,
                "attribute": None,
                "skill": None,
                "knowledge": None,
                "knowledge_skill": None,
                "dice_roll_string": None,
                "brewing_effects": ["Bitter", "Soothing"],
            },
        )

    def test_a_body_modification_has_wire_piloting_and_its_extensions(self):
        from apps.body_modifications.models import (
            BodyModificationSocketLocation,
            SocketLocation,
        )

        self.core.fa_icon_latex = "core-icon"
        self.core.save()
        cyber = Extension.objects.create(
            name_en="Cyberware", identifier="cyberware", fa_icon_latex="chip-icon"
        )
        implants = BodyModificationType.objects.create(name_en="Implants")
        head = SocketLocation.objects.create(name_en="Head", identifier="head")

        def modification(name, **fields):
            mod = BodyModification.objects.create(
                name_en=name, description_en="-", type=implants, price=1, **fields
            )
            mod.extensions.add(self.core, cyber)
            BodyModificationSocketLocation.objects.create(
                body_modification=mod, socket_location=head
            )
            BodyModificationModifier.objects.create(
                body_modification=mod, knowledge=self.hacking, knowledge_modifier=1
            )
            return mod

        modification("Data jack", allows_wire_piloting=True)
        modification("Night eye")

        mods = self.dump("body_modifications")

        self.assertEqual(
            {name: mod["allows_wire_piloting"] for name, mod in mods.items()},
            {"Data jack": True, "Night eye": False},
        )
        self.assertEqual(
            sorted(mods["Data jack"]["extensions"], key=lambda e: e["identifier"]),
            [
                {"name": "Core", "identifier": "core", "icon": "core-icon"},
                {"name": "Cyberware", "identifier": "cyberware", "icon": "chip-icon"},
            ],
        )

        # The dump's queries don't grow with the body modifications.
        def queries():
            with CaptureQueriesContext(connection) as context:
                self.dump("body_modifications")
            return len(context.captured_queries)

        before = queries()
        for n in range(3):
            modification(f"Implant {n}", allows_wire_piloting=bool(n % 2))
        self.assertEqual(queries(), before)

    def test_a_weapon_has_its_rarity(self):
        swords = WeaponType.objects.create(name_en="Swords")
        for name, rarity in (("Sabre", "r"), ("Club", None)):
            weapon = Weapon.objects.create(
                name_en=name,
                type=swords,
                weight=1,
                price=5,
                **({"rarity": rarity} if rarity else {}),
            )
            weapon.extensions.add(self.core)

        weapons = self.dump("weapons")

        self.assertEqual(
            {name: (w["rarity"], w["rarity_code"]) for name, w in weapons.items()},
            {"Sabre": ("Rare", "r"), "Club": ("Common", "c")},
        )

    def test_a_weapon_exports_its_attack_modes_with_their_rules(self):
        from apps.armory.models import AttackMode

        rifles = WeaponType.objects.create(name_en="Rifles")
        rifle = Weapon.objects.create(
            name_en="Rifle",
            description_en="Long barrel.",
            rules_en="Jams on a critical failure.",
            type=rifles,
            weight=4,
            price=5,
        )
        rifle.extensions.add(self.core)
        rifle.attack_modes.add(
            AttackMode.objects.create(
                name_en="Burst mode", dice_bonus=2, capacity_consumed=3, can_crit=False
            ),
            AttackMode.objects.create(name_en="Single shot", dice_bonus=0),
        )

        dumped = self.dump("weapons")["Rifle"]
        self.assertEqual(
            (dumped["description"], dumped["rules"]),
            ("Long barrel.", "Jams on a critical failure."),
        )
        details = dumped["attack_mode_details"]

        self.assertEqual(
            sorted(details, key=lambda mode: mode["name"]),
            [
                {
                    "name": "Burst mode",
                    "dice_bonus": 2,
                    "capacity_consumed": 3,
                    "can_crit": False,
                },
                {
                    "name": "Single shot",
                    "dice_bonus": 0,
                    "capacity_consumed": 1,
                    "can_crit": True,
                },
            ],
        )

    def test_a_recipe_exports_its_brewing_roll(self):
        from apps.potions.models import Recipe, RecipeCategory, RecipeDifficulty

        self.cooking.name_en = "Alchemy"
        self.cooking.save()
        hard = RecipeDifficulty.objects.create(
            name_en="Hard", minimum_roll_modifier=2, successes_needed=3
        )
        category = RecipeCategory.objects.create(name_en="Poisons")
        for name, knowledge in (("Venom", self.hacking), ("Tonic", None)):
            recipe = Recipe.objects.create(
                name_en=name, category=category, difficulty=hard, knowledge=knowledge
            )
            recipe.extensions.add(self.core)

        recipes = self.dump("recipes")

        self.assertEqual(
            {
                name: (
                    r["knowledge"],
                    r["knowledge_skill"],
                    r["minimum_roll_modifier"],
                    r["successes_needed"],
                )
                for name, r in recipes.items()
                if name in ("Venom", "Tonic")
            },
            # Without a knowledge of its own: the default, Alchemy.
            {"Venom": ("Hacking", "Mechanics", 2, 3), "Tonic": ("Alchemy", None, 2, 3)},
        )

        # The default knowledge is looked up once, not per recipe.
        def queries():
            with CaptureQueriesContext(connection) as context:
                self.dump("recipes")
            return len(context.captured_queries)

        before = queries()
        for n in range(3):
            Recipe.objects.create(
                name_en=f"Tonic {n}", category=category, difficulty=hard
            ).extensions.add(self.core)
        self.assertEqual(queries(), before)

    def test_entities_export_their_alignment(self):
        from apps.pantheon.models import Entity, EntityCategory

        gods = EntityCategory.objects.create(name_en="Gods")
        for name, alignment in (("Algor", "good"), ("Morrak", "evil"), ("Wind", None)):
            entity = Entity.objects.create(
                name_en=name,
                category=gods,
                **({"alignment": alignment} if alignment else {}),
            )
            entity.extensions.add(self.core)

        entities = self.dump("entities")

        self.assertEqual(
            {
                name: (e["alignment"], e["alignment_code"])
                for name, e in entities.items()
            },
            {
                "Algor": ("good", "good"),
                "Morrak": ("evil", "evil"),
                "Wind": ("neutral", "neutral"),
            },
        )
        self.assertTrue(
            Entity.objects.get(name_en="Algor").is_opposed_to(
                Entity.objects.get(name_en="Morrak")
            )
        )
        self.assertFalse(Entity.objects.get(name_en="Wind").is_opposed_to("evil"))


class DumpApiViewVehicleTests(TestCase):
    """VH7: vehicles by type and machinery by mount kind, canon of the world's extensions."""

    def setUp(self):
        from apps.vehicles.models import (
            Vehicle,
            VehicleMachinery,
            VehicleMount,
            VehicleType,
        )

        user = User.objects.create_user(username="dump-user")
        Profile.objects.filter(user=user).update(api_key="secret")
        self.core = Extension.objects.create(
            name_en="Core", identifier="core", is_mandatory=True
        )
        self.sea = Extension.objects.create(
            name_en="Sea", identifier="sea", type="w", fa_icon_latex="anchor"
        )
        self.stars = Extension.objects.create(
            name_en="Stars", identifier="stars", type="w"
        )
        book = Book.objects.create(name_en="Rules")
        for name, extension in (("Sea", self.sea), ("Stars", self.stars)):
            world = World.objects.create(
                name_en=name, slug=name.lower(), extension=extension
            )
            # With a rulebook each, so the generic book keeps their vehicles (RB9).
            WorldBook.objects.create(
                world=world, book=book, book_title_en=name, book_claim_en="Claim"
            )
        self.ships = VehicleType.objects.create(
            name_en="Ships", description_en="On water.", kind="water"
        )
        self.spaceships = VehicleType.objects.create(name_en="Spaceships", kind="space")
        self.gun = VehicleMachinery.objects.create(
            name_en="Deck gun", kind="weapon", size=2, handling_modifier=-1
        )
        self.gun.extensions.add(self.sea)
        self.gun.vehiclemachineryprotection_set.create(
            protection_type=ProtectionType.objects.create(
                name_en="Normal", letter_en="N"
            ),
            value=1,
        )
        VehicleMachinery.objects.create(
            name_en="Jump drive", kind="equipment", size=3
        ).extensions.add(self.stars)
        VehicleMachinery.objects.create(
            name_en="Homebrew gun", kind="weapon", is_homebrew=True
        ).extensions.add(self.sea)
        self.cog = Vehicle.objects.create(
            name_en="Cog",
            type=self.ships,
            handling=-1,
            structure=40,
            price=900,
            seats=12,
        )
        self.cog.extensions.add(self.sea)
        self.cog.vehicleprotection_set.create(
            protection_type=ProtectionType.objects.get(name_en="Normal"), value=3
        )
        self.port_gun = VehicleMount.objects.create(
            vehicle=self.cog,
            name_en="Gun deck",
            kind="weapon",
            size=2,
            position="left",
            default_machinery=self.gun,
            ordering=1,
        )
        VehicleMount.objects.create(vehicle=self.cog, kind="equipment", ordering=2)
        self.cog.vehiclestation_set.create(kind="sensors", count=1)
        self.cog.vehiclestation_set.create(kind="steering", count=2)
        Vehicle.objects.create(name_en="Barge", type=self.ships).extensions.add(
            self.core
        )
        Vehicle.objects.create(name_en="Shuttle", type=self.spaceships).extensions.add(
            self.stars
        )
        Vehicle.objects.create(
            name_en="Homebrew raft", type=self.ships, is_homebrew=True
        ).extensions.add(self.sea)

    def dump(self, model, world=None):
        return self.client.get(
            reverse("api:dump_api", kwargs={"model": model}),
            {"world": world} if world else {},
            headers={"authorization": "secret", "accept-language": "en"},
        )

    def names(self, response):
        self.assertEqual(response.status_code, 200)
        return {
            category["name"]: [obj["name"] for obj in category["objects"]]
            for category in response.json()
        }

    def test_vehicles_by_type_follow_the_world(self):
        for world, expected in (
            ("sea", {"Ships": ["Barge", "Cog"]}),
            ("stars", {"Ships": ["Barge"], "Spaceships": ["Shuttle"]}),
            (None, {"Ships": ["Barge", "Cog"], "Spaceships": ["Shuttle"]}),
        ):
            with self.subTest(world=world):
                self.assertEqual(self.names(self.dump("vehicles", world)), expected)

    def test_a_vehicle_has_its_values_mounts_stations_and_protection(self):
        ships = self.dump("vehicles", "sea").json()[0]
        self.assertEqual(
            (ships["description"], ships["kind"], ships["kind_label"]),
            ("On water.", "water", "Water"),
        )
        cog = ships["objects"][1]
        self.assertEqual(
            cog["extensions"], [{"name": "Sea", "identifier": "sea", "icon": "anchor"}]
        )
        self.assertEqual(
            {
                k: cog[k]
                for k in ("type", "kind", "handling", "structure", "seats", "price")
            },
            {
                "type": "Ships",
                "kind": "water",
                "handling": -1,
                "structure": 40,
                "seats": 12,
                "price": 900,
            },
        )
        self.assertEqual(
            cog["protections"], [{"type": "Normal", "letter": "N", "value": 3}]
        )
        self.assertEqual(
            cog["mounts"][0],
            {
                "id": self.port_gun.pk,
                "name": "Gun deck",
                "kind": "weapon",
                "kind_label": "Weapon",
                "size": 2,
                "size_label": "Medium",
                "position": "left",
                "position_label": "Port",
                "default_machinery": "Deck gun",
            },
        )
        self.assertEqual(
            (cog["mounts"][1]["position"], cog["mounts"][1]["default_machinery"]),
            ("", None),
        )
        self.assertEqual(
            cog["stations"],
            [
                {"kind": "steering", "label": "Steering", "count": 2},
                {"kind": "sensors", "label": "Sensors", "count": 1},
            ],
        )

    def test_machinery_by_mount_kind_follows_the_world(self):
        self.assertEqual(
            self.names(self.dump("vehicle_machinery", "sea")), {"Weapon": ["Deck gun"]}
        )
        self.assertEqual(
            self.names(self.dump("vehicle_machinery")),
            {"Weapon": ["Deck gun"], "Equipment": ["Jump drive"]},
        )
        gun = self.dump("vehicle_machinery", "sea").json()[0]["objects"][0]
        self.assertEqual(
            (
                gun["kind"],
                gun["size"],
                gun["modifiers"]["handling"],
                gun["protections"],
            ),
            ("weapon", 2, -1, [{"type": "Normal", "letter": "N", "value": 1}]),
        )

    def test_dump_queries_do_not_grow_with_the_vehicles(self):
        from apps.vehicles.models import Vehicle

        def queries(model):
            with CaptureQueriesContext(connection) as context:
                self.assertEqual(self.dump(model).status_code, 200)
            return len(context.captured_queries)

        before = queries("vehicles"), queries("vehicle_machinery")
        for n in range(3):
            ship = Vehicle.objects.create(name_en=f"Sloop {n}", type=self.ships)
            ship.extensions.add(self.sea, self.core)
            ship.vehicleprotection_set.create(
                protection_type=ProtectionType.objects.get(name_en="Normal")
            )
            ship.vehiclemount_set.create(kind="weapon", default_machinery=self.gun)
            ship.vehiclestation_set.create(kind="gunnery")
            self.gun.pk = None
            self.gun._state.adding = True
            self.gun.save()
            self.gun.extensions.add(self.sea)
        self.assertEqual((queries("vehicles"), queries("vehicle_machinery")), before)


class UploadRulebooksViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="upload-user", is_staff=True)
        Profile.objects.filter(user=self.user).update(api_key="secret")
        extension = Extension.objects.create(
            name_en="Tirakan", identifier="tirakan", type="w"
        )
        world = World.objects.create(
            name_en="Tirakan", slug="tirakan", extension=extension
        )
        self.world_book = WorldBook.objects.create(
            world=world,
            book=Book.objects.create(name_en="Rules"),
            book_title_en="Tirakan",
            book_claim_en="Claim",
        )

    def upload(self, **data):
        return self.client.post(
            reverse("api:upload_rulebook"),
            {
                "world_identifier": "tirakan",
                "language": "de",
                "file": SimpleUploadedFile(
                    "sheet.pdf", b"%PDF-1.7", content_type="application/pdf"
                ),
                **data,
            },
            headers={"authorization": "secret"},
        )

    def test_stores_the_character_sheet_per_language(self):
        response = self.upload(document="character_sheet")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["field_updated"], "character_sheet_pdf_de")
        self.world_book.refresh_from_db()
        with self.world_book.character_sheet_pdf_de.open("rb") as sheet:
            self.assertEqual(sheet.read(), b"%PDF-1.7")
        self.assertFalse(self.world_book.pdf_online_de)

    def test_rejects_an_unknown_document(self):
        self.assertEqual(self.upload(document="poster").status_code, 400)

    def test_rulebook_upload_still_requires_a_variant(self):
        response = self.upload()

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "Missing field: variant")

    def sections_file(self, pdf=b"%PDF-1.7", raw=None, **data):
        section = {
            "level": 1,
            "path": ["Der Kampf"],
            "title": "Der Kampf",
            "pdf_page": 3,
            "printed_page": "1",
            "text": "Wer zuerst handelt.",
        }
        content = {
            "format": 1,
            "world_identifier": "tirakan",
            "language": "de",
            "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
            "page_count": 9,
            "sections": [
                {**section, **changes} for changes in data.pop("changes", [{}])
            ],
            **data,
        }
        return SimpleUploadedFile(
            "sections.json",
            json.dumps(content).encode() if raw is None else raw,
            content_type="application/json",
        )

    def upload_online(self, sections=None, **data):
        if sections is not None:
            data["sections"] = sections
        with patch(
            "apps.api.views.convert_from_path",
            return_value=[Image.new("RGB", (4, 6))],
        ):
            return self.upload(variant="online", **data)

    def test_an_online_pdf_brings_its_sections(self):
        response = self.upload_online(self.sections_file())

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["sections"], 1)
        stored = self.world_book.sections.get()
        self.assertEqual(
            (stored.language, stored.pdf_sha256, stored.sections[0]["pdf_page"]),
            ("de", hashlib.sha256(b"%PDF-1.7").hexdigest(), 3),
        )

        # The print PDF and the other language leave them alone, the next
        # online PDF without sections deletes them.
        for data, count in (
            ({"variant": "print"}, 1),
            ({"variant": "online", "language": "en"}, 1),
            ({"variant": "online"}, 0),
        ):
            with (
                self.subTest(**data),
                patch(
                    "apps.api.views.convert_from_path",
                    return_value=[Image.new("RGB", (4, 6))],
                ),
            ):
                response = self.upload(**data)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("sections", response.json())
                self.assertEqual(self.world_book.sections.count(), count)

    def test_invalid_sections_store_neither_file(self):
        self.upload_online(self.sections_file())
        self.world_book.refresh_from_db()
        before = self.world_book.pdf_online_de.name
        invalid = {
            "json": {"raw": b"{"},
            "encoding": {"raw": b'"\xff\xfe'},
            "surrogate": {"changes": [{"text": "\ud800"}]},
            "nul": {"changes": [{"text": "a\0b"}]},
            "list": {"raw": b"[]"},
            "format": {"format": 2},
            "world": {"world_identifier": "nexus"},
            "language": {"language": "en"},
            "pdf": {"pdf_sha256": "0" * 64},
            "page count": {"page_count": 0},
            "page 0": {"changes": [{"pdf_page": 0}]},
            "page behind the end": {"changes": [{}, {"pdf_page": 10}]},
            "path": {"changes": [{"path": []}]},
            "text": {"changes": [{"text": None}]},
            "too many": {"changes": [{}] * 5001},
        }
        for name, data in invalid.items():
            with self.subTest(name):
                response = self.upload_online(self.sections_file(**data))
                self.assertEqual(response.status_code, 400)
                self.world_book.refresh_from_db()
                self.assertEqual(self.world_book.pdf_online_de.name, before)
                self.assertEqual(self.world_book.sections.count(), 1)
        for data in (
            {"variant": "print"},
            {"document": "character_sheet"},
            # A form field instead of a file.
            {"variant": "online", "sections": "{}"},
        ):
            with self.subTest(**data):
                response = self.upload(**{"sections": self.sections_file(), **data})
                self.assertEqual(response.status_code, 400)
        self.world_book.refresh_from_db()
        self.assertEqual(self.world_book.pdf_online_de.name, before)
        self.assertEqual(self.world_book.sections.count(), 1)

    def test_uploads_at_the_same_time_keep_each_others_files(self):
        def store_english(*args, **kwargs):
            WorldBook.objects.get(pk=self.world_book.pk).store_online_pdf(
                "en", SimpleUploadedFile("en.pdf", b"en"), "0" * 64, []
            )
            return [Image.new("RGB", (4, 6))]

        def assert_english(count):
            self.world_book.refresh_from_db()
            with self.world_book.pdf_online_en.open("rb") as pdf:
                self.assertEqual(pdf.read(), b"en")
            languages = self.world_book.sections.values_list("language", flat=True)
            self.assertEqual(sorted(languages), ["de", "en"][-count:])

        # Loaded before the English upload, stored after it.
        stale = WorldBook.objects.get(pk=self.world_book.pk)
        store_english()
        stale.store_online_pdf("de", SimpleUploadedFile("de.pdf", b"de"), "0" * 64, [])
        assert_english(2)

        # The English upload arrives while the preview is being made.
        for variant, count in (("print", 2), ("online", 1)):
            with (
                self.subTest(variant=variant),
                patch("apps.api.views.convert_from_path", side_effect=store_english),
            ):
                WorldBook.objects.update(pdf_online_en="")
                self.assertEqual(self.upload(variant=variant).status_code, 200)
                assert_english(count)

    def test_a_failure_while_storing_keeps_pdf_and_sections(self):
        self.upload_online(self.sections_file())
        self.world_book.refresh_from_db()
        before = self.world_book.pdf_online_de.name
        folder = os.path.dirname(self.world_book.pdf_online_de.path)
        files = set(os.listdir(folder))
        with (
            patch.object(
                WorldBookSections.objects.none().__class__,
                "create",
                side_effect=RuntimeError,
            ),
            self.assertRaises(RuntimeError),
        ):
            self.world_book.store_online_pdf(
                "de", SimpleUploadedFile("new.pdf", b"new"), "0" * 64, []
            )
        self.world_book.refresh_from_db()
        self.assertEqual(self.world_book.pdf_online_de.name, before)
        self.assertEqual(self.world_book.sections.count(), 1)
        self.assertEqual(set(os.listdir(folder)), files)

    def test_only_an_active_staff_members_key_may_upload(self):
        for change in ({"is_staff": False}, {"is_active": False}):
            with self.subTest(**change):
                User.objects.filter(pk=self.user.pk).update(
                    **{"is_staff": True, "is_active": True, **change}
                )

                response = self.upload(document="character_sheet")

                self.assertEqual(response.status_code, 403)
                self.world_book.refresh_from_db()
                self.assertFalse(self.world_book.character_sheet_pdf_de)
