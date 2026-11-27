"""The documents of weapons, riot gear, spells, templates and body
modifications (``kinds/rules_objects.py`` and the type modules)."""

from decimal import Decimal

from apps.armory.models import (
    AttackMode,
    Keyword,
    ProtectionType,
    RiotGear,
    RiotGearType,
    Weapon,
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
from apps.knowledge.tests.utils import create_user
from apps.magic.models import BaseSpell, SpellOrigin, SpellType, SpellVariant
from apps.rules.models import Attribute, Extension, Template, TemplateCategory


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
                            {"price": 3}
                            if segment in ("weapons", "riot-gear")
                            else {"quote_author": who},
                            token=token,
                            expect_error=who not in editors,
                        )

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
        basics = Template.objects.create(name_de="Grundlagen", category=self.talents)
        samples = {
            "weapons": (
                {"name": "Säbel", "description": "Krumm.", "type": "Schwerter"},
                {"name": "Sabre", "description": "Curved."},
                {
                    "keywords": [{"keyword": "Sharp", "value": 2}],
                    "attack_modes": ["Hieb", "Thrust"],
                    "price": 12.5,
                    "is_hand_to_hand_weapon": True,
                },
                {
                    "keywords": [{"keyword": "Sharp", "value": 2}],
                    "attack_modes": ["Slash", "Thrust"],
                    "weapon_type": "Swords",
                },
            ),
            "riot-gear": (
                {"name": "Panzerweste", "description": "Schwer."},
                {"name": "Armored vest", "description": "Heavy."},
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
                    "requirements": [{"required_template": basics.pk}],
                },
                {
                    "modifiers": [
                        {"attribute": "Quickness", "attribute_modifier": 1},
                        {"aspect": "base_max_health", "aspect_modifier": 2},
                    ],
                    "requirements": [{"required_template": "Grundlagen"}],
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
                    "activation": "a",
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

        weapon = Weapon.objects.get(pk=self.objects["weapons"][0].pk)
        self.assertEqual(
            (weapon.price, weapon.is_hand_to_hand_weapon), (Decimal("12.50"), True)
        )
        mod = BodyModification.objects.get(pk=self.objects["body-modifications"][0].pk)
        self.assertEqual((mod.rarity, mod.activation), ("r", "a"))

    def test_lists_replace_and_invalid_values_are_refused(self):
        path = self.path("templates")
        self.write(
            path,
            {"modifiers": [{"attribute": "Quickness", "attribute_modifier": 1}]},
        )
        self.write(
            path,
            {"modifiers": [{"skill": None, "aspect": "actions", "aspect_modifier": 1}]},
        )
        template = self.objects["templates"][1]
        self.assertEqual(
            list(template.templatemodifier_set.values_list("aspect", flat=True)),
            ["base_actions"],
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

    def test_images_only_where_the_type_has_one(self):
        for segment, has_image in (("weapons", True), ("templates", False)):
            with self.subTest(segment=segment):
                path = self.path(segment)
                doc = self.read(path)
                self.assertEqual(
                    doc.get("image_slots"), ["main"] if has_image else None
                )
                response = self.upload(path)
                self.assertEqual(response.status_code, 200 if has_image else 403)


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
