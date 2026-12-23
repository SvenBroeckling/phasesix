"""The documents of weapons, riot gear, spells, templates, body
modifications and recipes (``kinds/rules_objects.py`` and the type modules)."""

from decimal import Decimal

from apps.armory.models import (
    AttackMode,
    Item,
    ItemType,
    Keyword,
    ProtectionType,
    RiotGear,
    RiotGearType,
    Weapon,
    WeaponModification,
    WeaponModificationType,
    WeaponType,
)
from apps.body_modifications.models import (
    BodyModification,
    BodyModificationType,
    SocketLocation,
)
from apps.knowledge.docs import read_frontmatter
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.test_data import DataTestCase
from apps.knowledge.tests.utils import create_plot, create_user
from apps.magic.models import (
    BaseSpell,
    SpellOrigin,
    SpellShape,
    SpellTemplate,
    SpellTemplateCategory,
    SpellType,
    SpellVariant,
)
from apps.potions.models import (
    Recipe,
    RecipeCategory,
    RecipeDifficulty,
    RecipeIngredientUnit,
)
from apps.rules.models import Attribute, Extension, Template, TemplateCategory
from apps.vehicles.models import Vehicle, VehicleType
from apps.worlds.models import World


class RulesObjectTestCase(DataTestCase):
    """One core object and one homebrew object per type: ``self.user``
    brewed the homebrew for their character ``self.pc`` in ``gm``'s
    campaign."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.core = Extension.objects.create(
            name_de="Kern", identifier="rules-core", type="x", is_mandatory=True
        )
        cls.staff = create_user("staff", is_staff=True)
        cls.staff_token = AccessToken.issue(cls.staff)
        cls.other_player = create_user("other-player")
        cls.other_player_token = AccessToken.issue(cls.other_player)
        cls.campaign.character_set.create(
            name="Second",
            created_by=cls.other_player,
            lineage=cls.pc.lineage,
            pronoun=cls.pc.pronoun,
            currency_map=cls.pc.currency_map,
        )

        cls.quickness = Attribute.objects.create(
            name_de="Schnelligkeit",
            name_en="Quickness",
            identifier="rules-quickness",
            kind="phy",
        )
        cls.swords = WeaponType.objects.create(name_de="Schwerter", name_en="Swords")
        cls.sharp = Keyword.objects.create(
            identifier="rules-sharp", name_de="Scharf", name_en="Sharp"
        )
        cls.slash = AttackMode.objects.create(name_de="Hieb", name_en="Slash")
        cls.thrust = AttackMode.objects.create(name_de="Stich", name_en="Thrust")
        cls.vests = RiotGearType.objects.create(name_de="Westen", name_en="Vests")
        cls.ballistic = ProtectionType.objects.create(
            name_de="Ballistisch", name_en="Ballistic"
        )
        cls.fire_type = SpellType.objects.create(
            name_de="Feuer", name_en="Fire", reference_attribute=cls.quickness
        )
        cls.bolt = SpellVariant.objects.create(name_de="Geschoss", name_en="Bolt")
        cls.druids = SpellOrigin.objects.create(name_de="Druidisch", name_en="Druidic")
        cls.talents = TemplateCategory.objects.create(
            name_de="Talente", name_en="Talents", sort_order=1
        )
        cls.implants = BodyModificationType.objects.create(
            name_de="Implantate", name_en="Implants"
        )
        cls.arm = SocketLocation.objects.create(
            name_de="Arm", name_en="Arm", identifier="rules-arm"
        )
        cls.potions = RecipeCategory.objects.create(name_de="Tränke", name_en="Potions")
        cls.easy = RecipeDifficulty.objects.create(name_de="leicht", name_en="easy")
        cls.piece = RecipeIngredientUnit.objects.create(
            name_de="Stück", name_en="Piece"
        )
        cls.berry = Item.objects.create(
            name_de="Moosbeere",
            name_en="Moss berry",
            type=ItemType.objects.create(name_de="Kräuter", name_en="Herbs"),
            weight=0,
            price=1,
        )
        cls.berry.extensions.add(cls.core)

        def make(model, name, **fields):
            core = model.objects.create(name_de=f"{name} (Kern)", **fields)
            brewed = model.objects.create(
                name_de=f"{name} (Gebraut)",
                is_homebrew=True,
                homebrew_campaign=cls.campaign,
                homebrew_character=cls.pc,
                created_by=cls.user,
                **fields,
            )
            for obj in (core, brewed):
                if hasattr(obj, "extensions"):
                    obj.extensions.add(cls.core)
            return core, brewed

        cls.objects = {
            "weapons": make(Weapon, "Klinge", type=cls.swords, weight=1, price=5),
            "riot-gear": make(RiotGear, "Weste", type=cls.vests, weight=2, price=7),
            "spells": make(
                BaseSpell,
                "Funke",
                rules_de="Brennt.",
                type=cls.fire_type,
                variant=cls.bolt,
                spell_point_cost=2,
            ),
            "templates": make(Template, "Flink", category=cls.talents),
            "recipes": make(Recipe, "Trank", category=cls.potions, difficulty=cls.easy),
            "body-modifications": make(
                BodyModification,
                "Reflexe",
                description_de="Schneller.",
                type=cls.implants,
                price=100,
            ),
        }

    def path(self, segment, which="brewed"):
        core, brewed = self.objects[segment]
        return f"/{segment}/{(brewed if which == 'brewed' else core).pk}.md"

    def write(self, path, fields, token=None, expect_error=False, lang="en"):
        return self.call(
            "write",
            token=token,
            expect_error=expect_error,
            path=path,
            fields=fields,
            lang=lang,
        )

    def read(self, path, token=None, lang="en", expect_error=False):
        text = self.call(
            "read", token=token, path=path, lang=lang, expect_error=expect_error
        )
        return text if expect_error else read_frontmatter(text) | {"text": text}


class RulesObjectPermissionTest(RulesObjectTestCase):
    def test_who_reads_and_changes_each_type(self):
        """Homebrew: its creator, the campaign's game master, staff and
        superusers change it, the group reads it, outsiders get nothing.
        Core content: everyone reads it, only superusers change it."""
        tokens = {
            "creator": None,
            "game master": self.gm_token,
            "staff": self.staff_token,
            "superuser": self.admin_token,
            "other player": self.other_player_token,
            "outsider": self.outsider_token,
        }
        brewed_editors = {"creator", "game master", "staff", "superuser"}
        for segment in self.objects:
            for which, editors in (("brewed", brewed_editors), ("core", {"superuser"})):
                path = self.path(segment, which)
                for who, token in tokens.items():
                    with self.subTest(segment=segment, which=which, who=who):
                        hidden = which == "brewed" and who == "outsider"
                        doc = self.read(path, token=token, expect_error=hidden)
                        if hidden:
                            self.assertIn("No such", doc)
                        else:
                            self.assertEqual(doc["editable"], who in editors)
                            self.assertEqual(doc["is_homebrew"], which == "brewed")
                        self.write(
                            path,
                            {
                                "weapons": {"price": 3},
                                "riot-gear": {"price": 3},
                                "recipes": {"expected_amount": 2},
                            }.get(segment, {"quote_author": who}),
                            token=token,
                            expect_error=who not in editors,
                        )

    def test_a_private_world_is_named_only_to_those_who_may_see_it(self):
        """The ``extensions`` of canon leave out the world for everyone else,
        and nobody else can write the list back without it."""
        secret, public = (
            Extension.objects.create(name_de=name, identifier=name, type="w")
            for name in ("secret-world", "public-world")
        )
        author = create_user("author")
        for extension, visibility in (
            (secret, World.Visibility.PRIVATE),
            (public, World.Visibility.PUBLIC),
        ):
            World.objects.create(
                name_de=extension.identifier,
                slug=extension.identifier,
                extension=extension,
                visibility=visibility,
                created_by=author,
            )
        for segment, (core, _brewed) in self.objects.items():
            core.extensions.add(secret, public)
            path = self.path(segment, "core")
            for who, token, sees in (
                ("outsider", self.outsider_token, False),
                ("game master", self.gm_token, False),
                ("staff", self.staff_token, False),
                ("author", AccessToken.issue(author), True),
                ("superuser", self.admin_token, True),
            ):
                with self.subTest(segment=segment, who=who):
                    doc = self.read(path, token=token)
                    expected = {"rules-core", "public-world"}
                    if sees:
                        expected.add("secret-world")
                    self.assertCountEqual(doc["extensions"], expected)
                    self.assertEqual("secret-world" in doc["text"], sees)
                    self.assertEqual("extensions" in doc["fields"], who == "superuser")

    def test_the_creator_loses_the_homebrew_with_the_character(self):
        path = self.path("templates")
        self.write(path, {"cost": 2})
        self.pc.created_by = self.outsider
        self.pc.save()
        self.write(path, {"cost": 3}, expect_error=True)
        self.write(path, {"cost": 4}, token=self.gm_token)
        template = self.objects["templates"][1]
        template.refresh_from_db()
        self.assertEqual(template.cost, 4)

    def test_hidden_homebrew_is_the_game_masters_alone(self):
        weapon = self.objects["weapons"][1]
        Weapon.objects.filter(pk=weapon.pk).update(
            homebrew_character=None, created_by=self.gm, visible_to_players=False
        )
        path = self.path("weapons")
        self.read(path, expect_error=True)
        self.assertEqual(
            self.read(path, token=self.gm_token)["visible_to_players"], False
        )
        self.write(path, {"visible_to_players": True}, token=self.gm_token)
        self.assertEqual(self.read(path)["editable"], False)


class RulesObjectWriteTest(RulesObjectTestCase):
    def test_values_and_rows_read_back_in_both_languages(self):
        """What a superuser writes in German and English, child rows included,
        reads back in each language."""
        samples = {
            "weapons": (
                {
                    "name": "Säbel",
                    "description": "Krumm.",
                    "rules": "Pariert mit +1.",
                    "type": "Schwerter",
                },
                {"name": "Sabre", "description": "Curved.", "rules": "Parries +1."},
                {
                    "keywords": [{"keyword": "Sharp", "value": 2}],
                    "attack_modes": ["Hieb", "Thrust"],
                    "price": 12.5,
                    "is_hand_to_hand_weapon": True,
                    "rarity": "Rare",
                },
                {
                    "keywords": [{"keyword": "Sharp", "value": 2}],
                    "attack_modes": ["Slash", "Thrust"],
                    "weapon_type": "Swords",
                },
            ),
            "riot-gear": (
                {"name": "Panzerweste", "description": "Schwer.", "rules": "Hält."},
                {"name": "Armored vest", "description": "Heavy.", "rules": "Holds."},
                {
                    "protection": [{"protection_type": "Ballistic", "value": 3}],
                    "modifiers": [{"attribute": "Quickness", "attribute_modifier": -1}],
                    "encumbrance": 2,
                },
                {
                    "protection": [{"protection_type": "Ballistic", "value": 3}],
                    "modifiers": [{"attribute": "Quickness", "attribute_modifier": -1}],
                    "armor_type": "Vests",
                },
            ),
            "spells": (
                {"name": "Flammenpfeil", "rules": "Trifft und brennt."},
                {"name": "Flame arrow", "rules": "Hits and burns."},
                {"origin": "Druidic", "range": 30, "duration_unit": "rounds"},
                {"spell_origin": "Druidic"},
            ),
            "templates": (
                {"name": "Blitzschnell", "rules": "Sehr schnell."},
                {"name": "Lightning fast", "rules": "Very fast."},
                {
                    "cost": 3,
                    "modifiers": [
                        {"attribute": "Schnelligkeit", "attribute_modifier": 1},
                        {"aspect": "max health", "aspect_modifier": 2},
                    ],
                },
                {
                    "modifiers": [
                        {"attribute": "Quickness", "attribute_modifier": 1},
                        {"aspect": "base_max_health", "aspect_modifier": 2},
                    ],
                    "template_category": "Talents",
                },
            ),
            "body-modifications": (
                {"name": "Reflexbooster", "description": "Schneller.", "rules": "+1"},
                {"name": "Reflex booster", "description": "Faster.", "rules": "+1"},
                {
                    "socket_locations": [
                        {"socket_location": "Arm", "socket_amount": 2}
                    ],
                    "rarity": "Rare",
                    "activation": "active",
                    "skill": None,
                },
                {
                    "socket_locations": [
                        {"socket_location": "Arm", "socket_amount": 2}
                    ],
                    "body_modification_type": "Implants",
                },
            ),
        }
        for segment, (german, english, values, expected) in samples.items():
            with self.subTest(segment=segment):
                path = self.path(segment, "core")
                self.write(path, german, token=self.admin_token, lang="de")
                self.write(path, english | values, token=self.admin_token)
                de = self.read(path, token=self.admin_token, lang="de")
                en = self.read(path, token=self.admin_token)
                self.assertEqual(de["title"], german["name"])
                self.assertEqual(en["title"], english["name"])
                self.assertNotIn("untranslated", en)
                for name, value in expected.items():
                    self.assertEqual(en[name], value, name)
                for name in ("description", "rules"):
                    if name in german:
                        self.assertIn(german[name], de["text"])
                        self.assertIn(english[name], en["text"])

        weapon = Weapon.objects.get(pk=self.objects["weapons"][0].pk)
        self.assertEqual(
            (weapon.price, weapon.is_hand_to_hand_weapon, weapon.rarity),
            (Decimal("12.50"), True, "r"),
        )
        self.assertIn(
            "rarity: Rare (r)", self.read(self.path("weapons", "core"))["text"]
        )
        mod = BodyModification.objects.get(pk=self.objects["body-modifications"][0].pk)
        self.assertEqual((mod.rarity, mod.activation), ("r", "a"))

    def test_brewing_knowledge_and_entity_alignment_are_writable(self):
        """RB5: sternlos fills a recipe's knowledge and an entity's alignment."""
        from apps.pantheon.models import Entity, EntityCategory
        from apps.rules.models import Knowledge

        Knowledge.objects.create(name_de="Alchemie", name_en="Alchemy")
        path = self.path("recipes", "core")
        self.write(path, {"knowledge": "Alchemy"}, token=self.admin_token)
        recipe = Recipe.objects.get(pk=self.objects["recipes"][0].pk)
        self.assertEqual(recipe.knowledge.name_en, "Alchemy")
        self.assertIn(
            "brewing roll: Alchemy, minimum roll +0, 1 successes",
            self.read(path, token=self.admin_token)["text"],
        )

        gods = EntityCategory.objects.create(name_de="Götter", name_en="Gods")
        entity = Entity.objects.create(name_de="Algor", category=gods)
        entity.extensions.add(self.core)
        path = f"/entities/{entity.pk}.md"
        self.write(path, {"alignment": "evil"}, token=self.admin_token)
        entity.refresh_from_db()
        self.assertEqual(entity.alignment, "evil")
        self.assertIn(
            "alignment: evil (evil)", self.read(path, token=self.admin_token)["text"]
        )
        self.write(
            path, {"alignment": "chaotic"}, token=self.admin_token, expect_error=True
        )

    def test_lists_replace_and_invalid_values_are_refused(self):
        path = self.path("templates")
        self.write(
            path,
            {"modifiers": [{"attribute": "Quickness", "attribute_modifier": 1}]},
        )
        template = self.objects["templates"][1]
        # The name of an aspect counts in both languages and in any case.
        for name in ("Bonus dice", "bonus dice", "bonuswürfel"):
            row = {"skill": None, "aspect": name, "aspect_modifier": 1}
            self.write(path, {"modifiers": [row]})
            self.assertEqual(
                list(template.templatemodifier_set.values_list("aspect", flat=True)),
                ["base_bonus_dice"],
            )
        self.write(path, {"modifiers": []})
        self.assertFalse(template.templatemodifier_set.exists())

        cases = [
            (path, {"modifiers": {}}, "modifiers: expected a list of objects"),
            (path, {"modifiers": [{"attribute": "Quickness"}]}, "go together"),
            (path, {"modifiers": [{}]}, "modifiers[1]: name an aspect"),
            (
                path,
                {"modifiers": [{"aspect": "luck", "aspect_modifier": 1}]},
                "modifiers[1].aspect: no choice 'luck'",
            ),
            (
                path,
                {"modifiers": [{"attribute": "Quickness", "attribute_modifier": 5000}]},
                "attribute_modifier: must be from -1000 to 1000",
            ),
            (path, {"modifiers": [{"x": 1}]}, "modifiers[1]: unknown field 'x'"),
            (path, {"cost": 5000}, "cost: must be from -1000 to 1000"),
            (path, {"category": "Nope"}, "category: no choice 'Nope'"),
            (
                self.path("weapons"),
                {"keywords": [{"keyword": "Sharp"}, {"keyword": "Scharf"}]},
                "keywords[2].keyword: 'Sharp' is listed twice",
            ),
            (self.path("weapons"), {"attack_modes": "Hieb"}, "expected a list"),
            (self.path("weapons"), {"price": 1000000}, "must be from 0 to 999999.99"),
            (
                self.path("body-modifications"),
                {"socket_locations": []},
                "socket_locations: needs at least 1",
            ),
            (self.path("spells"), {"duration_unit": "eons"}, "no choice 'eons'"),
            (self.path("spells"), {"slug": "x"}, "unknown field 'slug'; writable: "),
        ]
        for doc, fields, message in cases:
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(doc, fields, expect_error=True))
        self.assertFalse(template.templatemodifier_set.exists())

    def test_a_body_modification_may_produce_energy(self):
        # A generator has a negative consumption (rulebook "Energiebedarf").
        path = self.path("body-modifications")
        self.write(path, {"energy_consumption_ma": -4})
        self.assertIn("energy consumption (mA): -4", self.read(path)["text"])
        body_modification = BodyModification.objects.get(
            pk=self.objects["body-modifications"][1].pk
        )
        self.assertEqual(body_modification.energy_consumption_ma, -4)
        self.assertIn("negative means it produces", str(self.read(path)["fields"]))
        message = self.write(path, {"energy_consumption_ma": -1001}, expect_error=True)
        self.assertIn("must be from -1000 to 1000", message)

    def test_images_only_where_the_type_has_one(self):
        for segment, has_image in (
            ("weapons", True),
            ("riot-gear", True),
            ("templates", True),
            ("recipes", False),
        ):
            with self.subTest(segment=segment):
                path = self.path(segment)
                doc = self.read(path)
                # Templates have more, one per world (test_lineage_objects).
                self.assertEqual(
                    doc.get("image_slots", [])[:1], ["main"] if has_image else []
                )
                self.assertIsNone(doc.get("image"))
                response = self.upload(path)
                self.assertEqual(response.status_code, 200 if has_image else 403)
                if has_image:
                    self.assertTrue(self.read(path)["image"])
        # Only who may change it uploads its image (core riot gear: superusers).
        response = self.upload(self.path("riot-gear", "core"))
        self.assertEqual(response.status_code, 403)
        response = self.upload(self.path("riot-gear", "core"), token=self.admin_token)
        self.assertEqual(response.status_code, 200)

    def test_a_duration_of_one_has_its_unit_in_the_singular(self):
        path = self.path("spells")
        spell = self.objects["spells"][1]
        for unit in ("hours", "hour", "Stunde", "Stunden"):
            with self.subTest(unit=unit):
                self.write(path, {"duration": "1", "duration_unit": unit})
                spell.refresh_from_db()
                self.assertEqual(spell.duration_unit, "hours")
        self.write(path, {"duration": "1"}, lang="de")
        self.assertIn("* duration: 1 hour\n", self.read(path)["text"])
        self.assertIn("* duration: 1 Stunde\n", self.read(path, lang="de")["text"])
        self.assertIn("hours (hours)", self.read(path)["fields"]["duration_unit"])


class SpellTemplateDocumentTest(RulesObjectTestCase):
    """Spell templates have no homebrew: superusers write them, everyone reads
    them except those of worlds they may not see."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.form = SpellTemplateCategory.objects.create(name_de="Form", name_en="Shape")
        cls.cone = SpellShape.objects.create(name_de="Kegel", name_en="Cone")
        cls.wide = SpellTemplate.objects.create(name_de="Weit", category=cls.form)
        cls.wide.extensions.add(cls.core)
        cls.wide_path = f"/spell-templates/{cls.wide.pk}.md"
        cls.where = f"/extensions/{cls.core.identifier}/spell-templates/"

    def test_a_superuser_creates_and_writes_all_fields_in_both_languages(self):
        self.assertIn(
            "Write here to create a canon spell template",
            self.call("read", path=self.where, token=self.admin_token),
        )
        path = self.write(
            self.where,
            {
                "name": "Kegelform",
                "rules": "Wirkt als Kegel.",
                "category": "Form",
                "spell_point_cost": 2,
                "quote": "Weg da!",
                "quote_author": "Ada",
                "modifiers": [
                    {"attribute": "Reichweite", "attribute_modifier": -5},
                    {
                        "shape_change": "Kegel",
                        "type_change": "Feuer",
                        "variant_change": self.bolt.pk,
                    },
                ],
            },
            token=self.admin_token,
            lang="de",
        ).removeprefix("Saved ")
        self.assertRegex(path, r"^/spell-templates/\d+\.md$")
        self.write(
            path,
            {"name": "Cone form", "rules": "Works as a cone."},
            token=self.admin_token,
        )
        for lang, title, rules, category, change in (
            (
                "de",
                "Kegelform",
                "Wirkt als Kegel.",
                "Form",
                ("Geschoss", "Feuer", "Kegel"),
            ),
            ("en", "Cone form", "Works as a cone.", "Shape", ("Bolt", "Fire", "Cone")),
        ):
            with self.subTest(lang=lang):
                doc = self.read(path, token=self.admin_token, lang=lang)
                self.assertEqual(
                    (doc["title"], doc["spell_template_category"], doc["extensions"]),
                    (title, category, ["rules-core"]),
                )
                self.assertEqual(
                    doc["modifiers"],
                    [
                        {"attribute": "range", "attribute_modifier": -5},
                        dict(
                            zip(
                                ("variant_change", "type_change", "shape_change"),
                                change,
                                strict=True,
                            )
                        ),
                    ],
                )
                for text in (rules, "spell points: 2", "Weg da!", "Ada"):
                    self.assertIn(text, doc["text"])
                # What it reads can be written back as it is.
                self.write(
                    path,
                    {"modifiers": doc["modifiers"]},
                    token=self.admin_token,
                    lang=lang,
                )
        self.assertIn(
            f"]({path})", self.call("read", path=self.where, token=self.admin_token)
        )

    def test_only_superusers_write_and_nobody_deletes(self):
        for who, token in (
            ("staff", self.staff_token),
            ("game master", self.gm_token),
            ("player", None),
            ("outsider", self.outsider_token),
        ):
            with self.subTest(who=who):
                self.assertFalse(self.read(self.wide_path, token=token)["editable"])
                self.write(
                    self.wide_path,
                    {"spell_point_cost": 3},
                    token=token,
                    expect_error=True,
                )
                self.read(f"{self.where}index.md", token=token, expect_error=True)
                self.write(
                    self.where,
                    {"name": "X", "category": "Form"},
                    token=token,
                    expect_error=True,
                )
        self.call(
            "delete", path=self.wide_path, token=self.admin_token, expect_error=True
        )
        self.assertEqual(SpellTemplate.objects.get().spell_point_cost, 1)

    def test_an_invalid_part_changes_nothing(self):
        self.wide.spelltemplatemodifier_set.create(
            attribute="power", attribute_modifier=1
        )
        for fields, message in (
            ({"modifiers": {}}, "modifiers: expected a list of objects"),
            ({"modifiers": [{}]}, "modifiers[1]: name an attribute"),
            ({"modifiers": [{"attribute": "range"}]}, "go together"),
            ({"modifiers": [{"attribute_modifier": 1}]}, "go together"),
            (
                {"modifiers": [{"attribute": "luck", "attribute_modifier": 1}]},
                "modifiers[1].attribute: no choice 'luck'",
            ),
            (
                {"modifiers": [{"attribute": "range", "attribute_modifier": 5000}]},
                "attribute_modifier: must be from -1000 to 1000",
            ),
            (
                {"modifiers": [{"shape_change": "Cone"}, {"shape_change": "Cube"}]},
                "modifiers[2].shape_change: no choice 'Cube'",
            ),
            ({"spell_point_cost": -1}, "must be from 0 to 1000"),
            ({"category": "Nope"}, "category: no choice 'Nope'"),
            ({"extensions": ["nope"]}, "no extension 'nope'"),
            ({"is_homebrew": True}, "unknown field 'is_homebrew'"),
        ):
            with self.subTest(fields=fields):
                text = self.write(
                    self.wide_path,
                    {"name": "Changed", "rules": "Changed"} | fields,
                    token=self.admin_token,
                    expect_error=True,
                    lang="de",
                )
                self.assertIn(message, text)
        self.wide.refresh_from_db()
        self.assertEqual((self.wide.name_de, self.wide.rules_de), ("Weit", None))
        self.assertEqual(self.wide.spelltemplatemodifier_set.get().attribute, "power")

    def test_a_template_of_a_private_world_is_hidden_from_others(self):
        author = create_user("author")
        secret = Extension.objects.create(
            name_de="Geheim", identifier="secret-world", type="w"
        )
        World.objects.create(
            name_de="Geheim",
            slug="secret-world",
            extension=secret,
            visibility=World.Visibility.PRIVATE,
            created_by=author,
        )
        for who, token, sees in (
            ("outsider", self.outsider_token, False),
            ("game master", self.gm_token, False),
            ("staff", self.staff_token, False),
            ("author", AccessToken.issue(author), True),
            ("superuser", self.admin_token, True),
        ):
            with self.subTest(who=who):
                # With the core it is everyone's, and only the world goes unnamed.
                self.wide.extensions.set([self.core, secret])
                doc = self.read(self.wide_path, token=token)
                self.assertEqual("secret-world" in doc["extensions"], sees)
                self.assertEqual("secret-world" in doc["text"], sees)
                self.wide.extensions.set([secret])
                self.read(self.wide_path, token=token, expect_error=not sees)
                found = self.call("search", query="Weit", token=token, lang="de")
                self.assertEqual(self.wide_path in found, sees)


class WeaponModificationDocumentTest(RulesObjectTestCase):
    """Weapon modifications have no homebrew either and follow the same rules
    as spell templates."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.sights = WeaponModificationType.objects.create(
            name_de="Visiere", name_en="Sights", unique_equip=True
        )
        cls.bows = WeaponType.objects.create(name_de="Bögen", name_en="Bows")
        cls.precise = Keyword.objects.create(
            identifier="rules-precise", name_de="Präzise", name_en="Precise"
        )
        cls.scope = WeaponModification.objects.create(
            name_de="Fernrohr", rules_de="Sieht weit.", type=cls.sights, price=5
        )
        cls.scope.extensions.add(cls.core)
        cls.scope.available_for_weapon_types.add(cls.bows)
        cls.scope.weaponmodificationkeyword_set.create(keyword=cls.precise, value=1)
        cls.scope_path = f"/weapon-modifications/{cls.scope.pk}.md"
        cls.where = f"/extensions/{cls.core.identifier}/weapon-modifications/"
        cls.sample = {
            "name": "Kimme",
            "description": "Aus Messing.",
            "rules": "Hilft beim Zielen.",
            "type": "Visiere",
            "price": 12.5,
            "available_for_weapon_types": ["Bögen", "Schwerter"],
            "keywords": [
                {"keyword": "Präzise", "value": 2},
                {"keyword": "Scharf", "value": -1},
            ],
        }

    def test_a_superuser_creates_and_writes_all_fields_in_both_languages(self):
        listed = self.call("read", path=self.where, token=self.admin_token)
        self.assertIn("Write here to create a canon weapon modification", listed)
        self.assertIn("available_for_weapon_types: Bows, Swords", listed)
        path = self.write(
            self.where, self.sample, token=self.admin_token, lang="de"
        ).removeprefix("Saved ")
        self.assertRegex(path, r"^/weapon-modifications/\d+\.md$")
        english = {
            "name": "Iron sight",
            "description": "Made of brass.",
            "rules": "Helps with aiming.",
        }
        self.write(path, english, token=self.admin_token)
        for lang, texts, kind, types, keywords in (
            (
                "de",
                self.sample,
                "Visiere",
                ["Bögen", "Schwerter"],
                ("Präzise", "Scharf"),
            ),
            ("en", english, "Sights", ["Bows", "Swords"], ("Precise", "Sharp")),
        ):
            with self.subTest(lang=lang):
                doc = self.read(path, token=self.admin_token, lang=lang)
                self.assertEqual(
                    (doc["title"], doc["weapon_modification_type"], doc["extensions"]),
                    (texts["name"], kind, ["rules-core"]),
                )
                self.assertCountEqual(doc["available_for_weapon_types"], types)
                self.assertEqual(
                    doc["keywords"],
                    [
                        {"keyword": keywords[0], "value": 2},
                        {"keyword": keywords[1], "value": -1},
                    ],
                )
                for text in (texts["description"], texts["rules"], "price: 12.50"):
                    self.assertIn(text, doc["text"])
                self.assertNotIn("image_slots", doc)
                # What it reads can be written back as it is.
                back = ("keywords", "available_for_weapon_types", "extensions")
                self.write(
                    path,
                    {name: doc[name] for name in back},
                    token=self.admin_token,
                    lang=lang,
                )
        listed = self.call("read", path=self.where, token=self.admin_token)
        self.assertIn(f"]({path})", listed)

    def test_only_superusers_write_and_nobody_deletes(self):
        for who, token in (
            ("staff", self.staff_token),
            ("game master", self.gm_token),
            ("player", None),
            ("outsider", self.outsider_token),
        ):
            with self.subTest(who=who):
                self.assertFalse(self.read(self.scope_path, token=token)["editable"])
                self.write(
                    self.scope_path, {"price": 3}, token=token, expect_error=True
                )
                self.read(f"{self.where}index.md", token=token, expect_error=True)
                self.write(self.where, self.sample, token=token, expect_error=True)
        self.call(
            "delete", path=self.scope_path, token=self.admin_token, expect_error=True
        )
        self.assertEqual(WeaponModification.objects.get().price, 5)

    def test_an_invalid_part_changes_nothing(self):
        for fields, message in (
            ({"keywords": {}}, "keywords: expected a list of objects"),
            ({"keywords": [{"value": 1}]}, "keywords[1].keyword: required"),
            ({"keywords": [{"keyword": "Nope"}]}, "keyword: no choice 'Nope'"),
            (
                {"keywords": [{"keyword": "Sharp"}, {"keyword": "Scharf"}]},
                "is listed twice",
            ),
            (
                {"keywords": [{"keyword": "Sharp", "value": 5000}]},
                "value: must be from -1000 to 1000",
            ),
            ({"available_for_weapon_types": []}, "needs at least one weapon type"),
            ({"available_for_weapon_types": "Bows"}, "expected a list of names"),
            ({"available_for_weapon_types": ["Bows", "Nope"]}, "no choice 'Nope'"),
            ({"price": 10000}, "price: must be from 0 to 9999.99"),
            ({"price": None}, "price: expected a number"),
            ({"type": "Nope"}, "type: no choice 'Nope'"),
            ({"name": "x" * 41}, "40"),
            ({"extensions": ["nope"]}, "no extension 'nope'"),
            ({"rarity": "c"}, "unknown field 'rarity'"),
        ):
            with self.subTest(fields=fields):
                text = self.write(
                    self.scope_path,
                    {"name": "Changed", "keywords": [], "rules": "Changed"} | fields,
                    token=self.admin_token,
                    expect_error=True,
                    lang="de",
                )
                self.assertIn(message, text)
        for name in ("type", "price", "available_for_weapon_types"):
            with self.subTest(missing=name):
                fields = {k: v for k, v in self.sample.items() if k != name}
                text = self.write(
                    self.where, fields, token=self.admin_token, expect_error=True
                )
                self.assertIn(f"{name}: required", text)
        scope = WeaponModification.objects.get()
        self.assertEqual((scope.name_de, scope.rules_de), ("Fernrohr", "Sieht weit."))
        self.assertEqual(scope.weaponmodificationkeyword_set.get().value, 1)
        self.assertEqual(scope.available_for_weapon_types.get(), self.bows)

    def test_a_modification_of_a_private_world_is_hidden_from_others(self):
        author = create_user("author")
        secret = Extension.objects.create(
            name_de="Geheim", identifier="secret-world", type="w"
        )
        World.objects.create(
            name_de="Geheim",
            slug="secret-world",
            extension=secret,
            visibility=World.Visibility.PRIVATE,
            created_by=author,
        )
        for who, token, sees in (
            ("outsider", self.outsider_token, False),
            ("game master", self.gm_token, False),
            ("staff", self.staff_token, False),
            ("author", AccessToken.issue(author), True),
            ("superuser", self.admin_token, True),
        ):
            with self.subTest(who=who):
                self.scope.extensions.set([self.core, secret])
                doc = self.read(self.scope_path, token=token)
                self.assertEqual("secret-world" in doc["extensions"], sees)
                self.assertEqual("secret-world" in doc["text"], sees)
                self.scope.extensions.set([secret])
                self.read(self.scope_path, token=token, expect_error=not sees)
                for query in ("Fernrohr", "Sieht weit"):
                    found = self.call("search", query=query, token=token, lang="de")
                    self.assertEqual(self.scope_path in found, sees)


class RulesObjectLinkTest(RulesObjectTestCase):
    def test_available_lists_and_rows_link_the_documents(self):
        core_weapon = self.objects["weapons"][0]
        available = self.call(
            "read", path=f"/characters/{self.pc.slug}/weapons/available.md"
        )
        self.assertIn(f"](/weapons/{core_weapon.pk}.md)", available)
        row = self.call(
            "write",
            path=f"/characters/{self.pc.slug}/weapons/",
            fields={"id": core_weapon.pk},
        ).removeprefix("Saved ")
        self.assertEqual(
            read_frontmatter(self.call("read", path=row))["catalog"],
            f"/weapons/{core_weapon.pk}.md",
        )

    def test_search_finds_readable_objects_by_name_and_text(self):
        for segment, (_core, brewed) in self.objects.items():
            with self.subTest(segment=segment):
                text = self.call("search", query="Gebraut", lang="de")
                self.assertIn(f"/{segment}/{brewed.pk}.md", text)
                hidden = self.call(
                    "search", query="Gebraut", token=self.outsider_token, lang="de"
                )
                self.assertNotIn(f"/{segment}/{brewed.pk}.md", hidden)
        self.assertIn(
            f"/spells/{self.objects['spells'][0].pk}.md",
            self.call("search", query="Brennt", lang="de"),
        )
        core, brewed = self.objects["weapons"]
        for weapon in (core, brewed):
            weapon.rules_de = "Zerteilt Spinnweben."
            weapon.save()
        text = self.call("search", query="Spinnweben", lang="de")
        self.assertIn(f"/weapons/{core.pk}.md", text)
        self.assertIn(f"/weapons/{brewed.pk}.md", text)
        hidden = self.call(
            "search", query="Spinnweben", token=self.outsider_token, lang="de"
        )
        self.assertIn(f"/weapons/{core.pk}.md", hidden)
        self.assertNotIn(f"/weapons/{brewed.pk}.md", hidden)


class RulesObjectCreateTestCase(RulesObjectTestCase):
    """A sample per type to create through the lists, and a master plot."""

    #: Per type: what a new one is created with (German), its English name,
    #: and what its document then lists (in English).
    SAMPLES = {
        "items": (
            {
                "name": "Fackel",
                "description": "Brennt hell.",
                "rules": "Leuchtet 10 m weit.",
                "type": "Werkzeuge",
            },
            "Torch",
            {"item_type": "Tools"},
        ),
        "weapons": (
            {
                "name": "Säbel",
                "description": "Krumm.",
                "rules": "Pariert mit +1.",
                "type": "Schwerter",
                "is_hand_to_hand_weapon": True,
                "keywords": [{"keyword": "Scharf", "value": 2}],
            },
            "Sabre",
            {
                "keywords": [{"keyword": "Sharp", "value": 2}],
                # Not named: those of a hand-to-hand weapon, as on the site.
                "attack_modes": ["Hand to Hand"],
                "weapon_type": "Swords",
            },
        ),
        "riot-gear": (
            {
                "name": "Lederweste",
                "rules": "Knarzt beim Schleichen.",
                "type": "Westen",
                "protection": [{"protection_type": "Ballistisch", "value": 2}],
            },
            "Leather vest",
            {
                "protection": [{"protection_type": "Ballistic", "value": 2}],
                "armor_type": "Vests",
            },
        ),
        "spells": (
            {
                "name": "Glut",
                "rules": "Wärmt.",
                "type": "Feuer",
                "variant": "Geschoss",
                "spell_point_cost": 1,
                "origin": "Druidisch",
            },
            "Ember",
            {"spell_origin": "Druidic"},
        ),
        "templates": (
            {
                "name": "Leichtfuß",
                "category": "Talente",
                "modifiers": [{"attribute": "Schnelligkeit", "attribute_modifier": 1}],
            },
            "Light foot",
            {
                "modifiers": [{"attribute": "Quickness", "attribute_modifier": 1}],
                "template_category": "Talents",
            },
        ),
        "recipes": (
            {
                "name": "Heiltrank",
                "description": "Heilt kleine Wunden.",
                "category": "Tränke",
                "difficulty": "leicht",
                "expected_amount": 3,
                "ingredients": [
                    {"ingredient": "Moosbeere", "quantity": 2, "unit": "Stück"}
                ],
            },
            "Healing potion",
            {
                "recipe_category": "Potions",
                "ingredients": [
                    {"ingredient": "Moss berry", "quantity": 2, "unit": "Piece"}
                ],
            },
        ),
        "body-modifications": (
            {
                "name": "Nachtsicht",
                "description": "Sieht im Dunkeln.",
                "type": "Implantate",
                "socket_locations": [{"socket_location": "Arm"}],
            },
            "Night vision",
            {
                "socket_locations": [{"socket_location": "Arm", "socket_amount": 1}],
                "body_modification_type": "Implants",
            },
        ),
        "vehicles": (
            {
                "name": "Stadtauto",
                "description": "Klein und wendig.",
                "type": "Autos",
                "speed": 3,
                "structure": 12,
                "drive": "electric",
                "protection": [{"protection_type": "Ballistisch", "value": 2}],
                "mounts": [{"kind": "weapon", "name_de": "Dach", "name_en": "Roof"}],
            },
            "City car",
            {
                "vehicle_type": "Cars",
                "protection": [{"protection_type": "Ballistic", "value": 2}],
                "mounts": [
                    {"name_de": "Dach", "name_en": "Roof", "kind": "weapon", "size": 2}
                ],
                "stations": [],
            },
        ),
    }

    #: Types the sheet offers only with an extension (BM1's required_extension).
    GATED = {"body-modifications": "bodymod", "vehicles": "vehicles"}

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for name_de, name_en in (
            ("Nahkampf", "Hand to Hand"),
            ("Wurf", "Throwing"),
            ("Salve", "Burst mode"),
            ("Einzelschuss", "Single shot"),
        ):
            AttackMode.objects.create(name_de=name_de, name_en=name_en)
        cls.extra = Extension.objects.create(
            name_de="Extra", identifier="rules-extra", type="x"
        )
        cls.campaign.extensions.add(cls.extra)
        cls.pc.extensions.add(cls.core)
        cls.master = create_plot("Master", cls.staff, extensions_from=cls.campaign)
        ItemType.objects.create(name_de="Werkzeuge", name_en="Tools")
        VehicleType.objects.create(name_de="Autos", name_en="Cars")

    def created(self, segment, path):
        model = {
            "items": Item,
            "weapons": Weapon,
            "riot-gear": RiotGear,
            "spells": BaseSpell,
            "templates": Template,
            "body-modifications": BodyModification,
            "recipes": Recipe,
            "vehicles": Vehicle,
        }[segment]
        self.assertRegex(path, rf"^Saved /{segment}/\d+\.md$")
        return model.objects.get(pk=path.split("/")[-1].removesuffix(".md"))

    def create_and_translate(self, segment, where, token):
        """Create the sample of ``segment`` in the list ``where`` in German,
        name it in English, check both read back, return the object."""
        german, english, expected = self.SAMPLES[segment]
        obj = self.created(segment, self.write(where, german, token=token, lang="de"))
        path = f"/{segment}/{obj.pk}.md"
        self.write(path, {"name": english}, token=token)
        de = self.read(path, token=token, lang="de")
        self.assertEqual(de["title"], german["name"])
        if "rules" in german:
            self.assertIn(german["rules"], de["text"])
        en = self.read(path, token=token)
        self.assertEqual(en["title"], english)
        for name, value in expected.items():
            self.assertEqual(en[name], value, name)
        return obj


class RulesObjectHomebrewListTest(RulesObjectCreateTestCase):
    """The homebrew lists of every type: a campaign's (its game master), a
    character's (whoever may edit it) and a master plot's lore (its editors,
    staff); body modifications have no plot lore."""

    def test_the_game_master_creates_campaign_homebrew(self):
        campaign = self.read(f"/campaigns/{self.campaign.slug}.md")
        for segment in self.SAMPLES:
            key = segment.replace("-", "_")
            where = f"/campaigns/{self.campaign.slug}/{segment}/"
            with self.subTest(segment=segment):
                self.assertEqual(campaign[key], f"{where}index.md")
                self.assertIn(
                    "Write here", self.call("read", path=where, token=self.gm_token)
                )
                self.assertNotIn("Write here", self.call("read", path=where))
                german = self.SAMPLES[segment][0]
                self.write(where, german, expect_error=True, lang="de")
                obj = self.create_and_translate(segment, where, self.gm_token)
                self.assertEqual(
                    (obj.is_homebrew, obj.homebrew_campaign, obj.homebrew_character),
                    (True, self.campaign, None),
                )
                self.assertEqual(
                    (obj.created_by, obj.visible_to_players), (self.gm, False)
                )
                if hasattr(obj, "extensions"):
                    self.assertEqual(
                        set(obj.extensions.all()), set(self.campaign.extensions.all())
                    )
                listed = self.call("read", path=where, token=self.gm_token, lang="en")
                self.assertIn(
                    f"](/{segment}/{obj.pk}.md) - hidden from players", listed
                )

    def test_whoever_may_edit_a_character_creates_its_homebrew(self):
        character = self.read(f"/characters/{self.pc.slug}.md")
        relation = {"riot-gear": "armor"}
        for segment in self.SAMPLES:
            where = f"/characters/{self.pc.slug}/homebrew-{segment}/"
            with self.subTest(segment=segment):
                if segment in self.GATED:
                    # The sheet offers these only with their extension.
                    self.pc.extensions.add(
                        Extension.objects.create(
                            name_de=self.GATED[segment],
                            identifier=self.GATED[segment],
                            type="x",
                        )
                    )
                self.assertEqual(
                    character[f"homebrew_{segment.replace('-', '_')}"],
                    f"{where}index.md",
                )
                sheet_list = (
                    f"/characters/{self.pc.slug}/{relation.get(segment, segment)}/"
                )
                self.assertIn(
                    f"create it in {where}index.md", self.call("read", path=sheet_list)
                )
                german = self.SAMPLES[segment][0]
                self.write(where, german, token=self.outsider_token, expect_error=True)
                obj = self.create_and_translate(segment, where, None)
                # Also the campaign's, so the sheet offers it; brewed for a
                # player character, so the group sees it. Not added to it.
                self.assertEqual(
                    (obj.homebrew_character, obj.homebrew_campaign, obj.created_by),
                    (self.pc, self.campaign, self.user),
                )
                self.assertTrue(obj.visible_to_players)
                if hasattr(obj, "extensions"):
                    # The character's: core, plus bodymod for body modifications.
                    self.assertEqual(
                        set(obj.extensions.all()), set(self.pc.extensions.all())
                    )
                available = self.call(
                    "read", path=f"{sheet_list}available.md", lang="en"
                )
                self.assertIn(f"](/{segment}/{obj.pk}.md)", available)
                self.assertNotIn(
                    f"/{segment}/{obj.pk}.md", self.call("read", path=sheet_list)
                )

    def test_a_master_plots_editors_create_its_lore(self):
        master = self.read(f"/plots/{self.master.pk}.md", token=self.staff_token)
        for segment in self.SAMPLES:
            where = f"/plots/{self.master.pk}/{segment}/"
            with self.subTest(segment=segment):
                german = self.SAMPLES[segment][0]
                if segment == "body-modifications":
                    # No plot lore of them, as on the site.
                    self.assertNotIn("lore_body_modifications", master)
                    self.write(where, german, token=self.staff_token, expect_error=True)
                    continue
                self.assertEqual(
                    master[f"lore_{segment.replace('-', '_')}"], f"{where}index.md"
                )
                self.write(where, german, token=self.gm_token, expect_error=True)
                # A campaign plot has no lore: its game master is sent to the
                # campaign's list.
                text = self.write(
                    f"/plots/{self.plot.pk}/{segment}/",
                    german,
                    token=self.gm_token,
                    expect_error=True,
                    lang="de",
                )
                self.assertIn(
                    f"/campaigns/{self.campaign.slug}/{segment}/index.md", text
                )
                obj = self.create_and_translate(segment, where, self.staff_token)
                self.assertTrue(obj.is_lore)
                self.assertEqual(obj.homebrew_plot, self.master)
                if hasattr(obj, "extensions"):
                    self.assertEqual(
                        set(obj.extensions.all()),
                        {self.campaign.world_extension, self.campaign.epoch_extension},
                    )

    def test_a_new_one_needs_its_required_fields(self):
        where = f"/campaigns/{self.campaign.slug}/{{}}/"
        cases = {
            "weapons": ({"name": "X"}, "type: required; use a name or id of: "),
            "riot-gear": ({"name": "X"}, "type: required"),
            "spells": (
                {"name": "X", "rules": "Y", "type": "Fire"},
                "variant: required",
            ),
            "templates": ({"name": "X"}, "category: required"),
            "body-modifications": (
                {"name": "X", "description": "Y", "type": "Implants"},
                "socket_locations: required",
            ),
        }
        for segment, (fields, message) in cases.items():
            with self.subTest(segment=segment):
                text = self.write(
                    where.format(segment),
                    fields,
                    token=self.gm_token,
                    expect_error=True,
                )
                self.assertIn(message, text)

    def test_a_type_registers_its_lists_once(self):
        from apps.knowledge.docs import HOMEBREW_LISTS
        from apps.knowledge.kinds.armory_objects import WEAPON
        from apps.knowledge.kinds.rules_objects import homebrew_list_patterns

        registered = list(HOMEBREW_LISTS)
        self.assertEqual(len(homebrew_list_patterns(WEAPON)), 3)
        self.assertEqual(HOMEBREW_LISTS, registered)
        self.assertCountEqual(
            [entry.segment for entry in registered],
            [
                "items",
                "weapons",
                "riot-gear",
                "spells",
                "templates",
                "body-modifications",
                "recipes",
                "vehicles",
            ],
        )


class RulesObjectCanonTest(RulesObjectCreateTestCase):
    """Superusers create canon of every type in the core and in other
    extensions (``/extensions/<identifier>/<type>/index.md``) and set the
    extensions of canon; for everyone else those lists do not exist."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.genre = Extension.objects.create(
            name_de="Genre", identifier="rules-genre", type="x"
        )

    def test_a_superuser_creates_canon_in_the_core_and_in_an_extension(self):
        for segment in self.SAMPLES:
            for extension in (self.core, self.genre):
                where = f"/extensions/{extension.identifier}/{segment}/"
                with self.subTest(segment=segment, extension=extension.identifier):
                    self.assertIn(
                        "Write here to create a canon",
                        self.call("read", path=where, token=self.admin_token),
                    )
                    obj = self.create_and_translate(segment, where, self.admin_token)
                    self.assertEqual(
                        (obj.is_homebrew, obj.created_by, obj.homebrew_campaign),
                        (False, self.admin, None),
                    )
                    if hasattr(obj, "extensions"):
                        self.assertEqual(set(obj.extensions.all()), {extension})
                    listed = self.call("read", path=where, token=self.admin_token)
                    self.assertIn(f"](/{segment}/{obj.pk}.md)", listed)
                    # Core content for everyone to read, changed by superusers.
                    doc = self.read(f"/{segment}/{obj.pk}.md")
                    self.assertEqual(
                        (doc["is_homebrew"], doc["editable"]), (False, False)
                    )

        weapon = Weapon.objects.get(name_en="Sabre", extensions=self.genre)
        self.assertEqual(
            list(weapon.attack_modes.values_list("name_en", flat=True)),
            ["Hand to Hand"],
        )
        where = f"/extensions/{self.genre.identifier}/templates/"
        self.write(
            where,
            {"name": "Zweifach", "category": "Talente", "extensions": ["rules-core"]},
            token=self.admin_token,
        )
        self.assertEqual(
            set(Template.objects.get(name_de="Zweifach").extensions.all()),
            {self.genre, self.core},
        )

    def test_the_canon_lists_do_not_exist_for_anyone_else(self):
        index = "/extensions/index.md"
        self.assertIn(
            "rules objects of an extension",
            self.call("read", path=index, token=self.admin_token),
        )
        for who, token in (
            ("staff", self.staff_token),
            ("game master", self.gm_token),
            ("player", None),
        ):
            with self.subTest(who=who):
                self.assertNotIn(
                    "rules objects of an extension",
                    self.call("read", path=index, token=token),
                )
                for segment in self.SAMPLES:
                    where = f"/extensions/{self.core.identifier}/{segment}/"
                    self.read(f"{where}index.md", token=token, expect_error=True)
                    self.write(
                        where, self.SAMPLES[segment][0], token=token, expect_error=True
                    )
        self.assertEqual(
            self.client.get(
                f"/llm/extensions/{self.core.identifier}/weapons/index.md"
            ).status_code,
            401,
        )
        self.assertFalse(Weapon.objects.filter(name_de="Säbel").exists())

    def test_a_superuser_sets_the_extensions_of_canon(self):
        path = self.path("weapons", "core")
        self.assertIn("extensions", self.read(path, token=self.admin_token)["fields"])
        self.write(
            path, {"extensions": ["rules-genre", "rules-core"]}, token=self.admin_token
        )
        doc = self.read(path)
        self.assertEqual(doc["extensions"], ["rules-core", "rules-genre"])
        cases = [
            (path, self.staff_token, "You may not edit this weapon."),
            # Staff change homebrew, but not where it belongs.
            (self.path("weapons"), self.staff_token, "only a superuser sets the"),
            (self.path("weapons"), self.admin_token, "homebrew takes its extensions"),
            (path, self.admin_token, "no extension 'nope'"),
        ]
        for doc_path, token, message in cases:
            with self.subTest(message=message):
                fields = {"extensions": ["nope" if "nope" in message else "rules-core"]}
                text = self.write(doc_path, fields, token=token, expect_error=True)
                self.assertIn(message, text)
        self.assertNotIn(
            "extensions",
            self.read(self.path("weapons"), token=self.admin_token)["fields"],
        )

    def test_a_template_has_no_requirements(self):
        """Template prerequisites are abolished: the field is gone from the
        document and a write naming it is refused."""
        path = self.path("templates")
        self.assertNotIn("requirements", self.read(path)["fields"])
        text = self.write(
            path,
            {"requirements": [{"required_template": self.objects["templates"][0].pk}]},
            token=self.staff_token,
            expect_error=True,
        )
        self.assertIn("unknown field 'requirements'", text)


class VehicleDocumentsTest(RulesObjectCreateTestCase):
    """Vehicle types and machinery as canon of the extension vehicles, a vehicle's
    ranges, mounts that keep what characters installed, its image slot and search."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.vehicles = Extension.objects.create(
            name_de="Fahrzeuge", identifier="vehicles", type="x"
        )

    def canon(self, segment):
        return f"/extensions/{self.vehicles.identifier}/{segment}/"

    def test_a_superuser_creates_vehicle_types_and_machinery(self):
        from apps.vehicles.models import VehicleMachinery

        text = self.write(
            self.canon("vehicle-types"),
            {"name": "Drohnen", "kind": "drone"},
            token=self.admin_token,
            lang="de",
        )
        drones = VehicleType.objects.get(name_de="Drohnen")
        self.assertEqual(text, f"Saved /vehicle-types/{drones.pk}.md")
        self.assertEqual(
            (drones.kind, set(drones.extensions.all())), ("drone", {self.vehicles})
        )
        self.write(
            self.canon("vehicle-machinery"),
            {"name": "Sprungantrieb", "kind": "equipment", "size": 3},
            token=self.admin_token,
            lang="de",
        )
        drive = VehicleMachinery.objects.get(name_de="Sprungantrieb")
        doc = self.read(f"/vehicle-machinery/{drive.pk}.md", lang="de")
        self.assertEqual(doc["extensions"], ["vehicles"])
        self.assertIn("Groß", doc["text"])
        self.assertIn(
            "size: must be one of 1, 2, or 3",
            self.write(
                f"/vehicle-machinery/{drive.pk}.md",
                {"size": 4},
                token=self.admin_token,
                expect_error=True,
            ),
        )

    def test_a_vehicles_values_stay_in_the_rules_ranges(self):
        for field, value in (("handling", 4), ("speed", 0), ("size", 6)):
            with self.subTest(field=field):
                self.assertIn(
                    f"{field}: must be from",
                    self.write(
                        self.canon("vehicles"),
                        {"name": "Zu viel", "type": "Autos", field: value},
                        token=self.admin_token,
                        expect_error=True,
                    ),
                )
        self.assertFalse(Vehicle.objects.exists())

    def test_rewriting_the_mounts_keeps_what_characters_installed(self):
        from apps.characters.models import CharacterVehicle
        from apps.vehicles.models import VehicleMachinery, VehicleMount

        car = Vehicle.objects.create(
            name_de="Lieferwagen", type=VehicleType.objects.get(name_de="Autos")
        )
        car.extensions.add(self.vehicles)
        first, second = (
            VehicleMount.objects.create(vehicle=car, kind="weapon", ordering=n)
            for n in (1, 2)
        )
        gun = VehicleMachinery.objects.create(name_de="MG", kind="weapon", size=1)
        owned = CharacterVehicle.objects.create(character=self.pc, vehicle=car)
        owned.install(second, gun)
        path = f"/vehicles/{car.pk}.md"

        self.write(
            path,
            {
                "mounts": [
                    {"kind": "weapon", "size": 3},
                    {"kind": "weapon", "name_de": "Dach"},
                    {"kind": "equipment"},
                ]
            },
            token=self.admin_token,
        )
        mounts = list(car.vehiclemount_set.all())
        self.assertEqual([m.pk for m in mounts[:2]], [first.pk, second.pk])
        self.assertEqual(
            [(m.kind, m.size, m.name_de) for m in mounts],
            [("weapon", 3, ""), ("weapon", 2, "Dach"), ("equipment", 2, "")],
        )
        self.assertEqual(owned.charactervehiclemachinery_set.get().mount, second)
        # A mount left out takes its installed machinery with it.
        self.write(path, {"mounts": [{"kind": "weapon"}]}, token=self.admin_token)
        self.assertEqual(list(car.vehiclemount_set.all()), [first])
        self.assertFalse(owned.charactervehiclemachinery_set.exists())

    def test_mounts_take_an_optional_position(self):
        from apps.vehicles.models import VehicleMount

        car = Vehicle.objects.create(
            name_de="Kutter", type=VehicleType.objects.get(name_de="Autos")
        )
        car.extensions.add(self.vehicles)
        first = VehicleMount.objects.create(vehicle=car, kind="weapon", ordering=1)
        path = f"/vehicles/{car.pk}.md"
        self.write(
            path,
            {
                "mounts": [
                    {"kind": "weapon", "position": "left"},
                    {"kind": "weapon", "position": "Rear (stern)"},
                    {"kind": "equipment", "position": None},
                    {"kind": "equipment", "position": ""},
                    {"kind": "armor"},
                ]
            },
            token=self.admin_token,
        )
        mounts = list(car.vehiclemount_set.all())
        self.assertEqual(mounts[0].pk, first.pk)
        self.assertEqual([m.position for m in mounts], ["left", "rear", "", "", ""])
        self.assertIn('"position": "left"', str(self.read(path)))
        self.assertIn(
            "no choice 'aft'",
            self.write(
                path,
                {"mounts": [{"kind": "weapon", "position": "aft"}]},
                token=self.admin_token,
                expect_error=True,
            ),
        )
        self.assertEqual(car.vehiclemount_set.count(), 5)

    def test_mounts_name_a_default_and_machinery_its_modifiers(self):
        from apps.vehicles.models import VehicleMachinery

        car = Vehicle.objects.create(
            name_de="Schützenpanzer", type=VehicleType.objects.get(name_de="Autos")
        )
        car.extensions.add(self.vehicles)
        gun = VehicleMachinery.objects.create(
            name_de="Turmkanone", kind="weapon", size=3
        )
        sensors = VehicleMachinery.objects.create(
            name_de="Sensorpaket", kind="equipment", size=1
        )
        path = f"/vehicles/{car.pk}.md"
        self.assertIn(
            "does not fit a",
            self.write(
                path,
                {
                    "mounts": [
                        {"kind": "weapon", "size": 2, "default_machinery": gun.pk}
                    ]
                },
                token=self.admin_token,
                expect_error=True,
            ),
        )
        self.write(
            path,
            {
                "mounts": [
                    {"kind": "weapon", "size": 3, "default_machinery": "Turmkanone"}
                ]
            },
            token=self.admin_token,
        )
        self.assertEqual(car.vehiclemount_set.get().default_machinery, gun)
        self.assertIn('"default_machinery": "Turmkanone"', str(self.read(path)))

        machinery = f"/vehicle-machinery/{sensors.pk}.md"
        self.write(
            machinery,
            {
                "sensors_modifier": 2,
                "protection": [{"protection_type": "Ballistic", "value": -1}],
            },
            token=self.admin_token,
        )
        sensors.refresh_from_db()
        self.assertEqual(sensors.sensors_modifier, 2)
        self.assertEqual(
            list(
                sensors.vehiclemachineryprotection_set.values_list("value", flat=True)
            ),
            [-1],
        )
        self.assertIn("sensors modifier: +2", self.read(machinery, lang="en")["text"])
        self.assertIn(
            "sensors_modifier: must be from -20 to 20",
            self.write(
                machinery,
                {"sensors_modifier": 21},
                token=self.admin_token,
                expect_error=True,
            ),
        )

    def test_a_vehicle_has_an_image_slot_and_search_finds_it(self):
        car = Vehicle.objects.create(
            name_de="Raumjäger",
            name_en="Space fighter",
            type=VehicleType.objects.get(name_de="Autos"),
        )
        car.extensions.add(self.core)
        doc = self.read(f"/vehicles/{car.pk}.md", token=self.admin_token)
        self.assertEqual(doc["image_slots"], ["main"])
        self.assertIn(
            f"/vehicles/{car.pk}.md", self.call("search", query="Raumjäger", lang="de")
        )
