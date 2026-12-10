from apps.characters.models import CharacterFoe, Contact
from apps.knowledge.tests.test_character_traits import CharacterTestCase
from apps.rules.models import Foe, FoeType, Template, TemplateCategory


class ContactsTest(CharacterTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        occupation = TemplateCategory.objects.create(
            name_de="Beruf", name_en="Occupation"
        )
        cls.smith = Template.objects.create(
            name_de="Schmied", name_en="Smith", category=occupation
        )
        cls.smith.extensions.add(cls.world)
        cls.pilot = Template.objects.create(
            name_de="Pilot", name_en="Pilot", category=occupation
        )
        cls.pilot.extensions.add(cls.elsewhere)
        cls.brawler = Template.objects.create(
            name_de="Schläger",
            category=TemplateCategory.objects.create(name_de="Kampf"),
        )
        cls.brawler.extensions.add(cls.world)

    def test_create_update_and_delete(self):
        index = self.path("contacts")
        listing = self.call("read", path=index, lang="en")
        self.assertIn(f"Smith (id {self.smith.pk})", listing)
        self.assertNotIn("Pilot", listing)
        for fields, message in (
            ({"description": "Nameless."}, "name"),
            ({"name": "A", "occupation": self.pilot.pk}, "no id"),
            ({"name": "A", "occupation": self.brawler.pk}, "no id"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(index, fields, expect_error=True))
        self.assertFalse(self.pc.contact_set.exists())

        path = self.write(
            index,
            {
                "name": "Hilda",
                "occupation": self.smith.pk,
                "description": "Old friend.",
            },
        )
        contact = self.pc.contact_set.get()
        self.assertEqual(path, self.path("contacts", f"{contact.pk}.md"))
        self.assertEqual(contact.occupation, self.smith)
        self.assertIn("Old friend.", self.call("read", path=path))

        self.write(path, {"occupation": None, "description": "Rival."})
        contact.refresh_from_db()
        self.assertIsNone(contact.occupation)
        self.assertEqual((contact.name, contact.description), ("Hilda", "Rival."))

        self.call("delete", path=path)
        self.assertFalse(Contact.objects.filter(pk=contact.pk).exists())

    def test_contacts_fill_only_the_open_slots(self):
        index = self.path("contacts")
        self.write(index, {"name": "A"})
        self.write(index, {"name": "B"})
        text = self.write(index, {"name": "C"}, expect_error=True)
        self.assertIn("already has 2 of 2 contacts", text)
        self.assertNotIn("no contact limit", self.call("read", path=index))

    def test_an_npc_takes_any_number_of_contacts(self):
        for row in self.attributes.values():
            self.npc.characterattribute_set.create(attribute=row.attribute)
        self.npc.extensions.add(self.world)
        self.assertEqual(self.npc.max_contacts, 2)
        index = f"/characters/{self.npc.slug}/contacts/index.md"
        self.assertIn(
            "An NPC has no contact limit",
            self.call("read", token=self.gm_token, path=index),
        )
        for name in ("A", "B", "C", "D"):
            self.write(index, {"name": name}, token=self.gm_token)
        self.assertEqual(
            sorted(self.npc.contact_set.values_list("name", flat=True)),
            ["A", "B", "C", "D"],
        )


class FoesTest(CharacterTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        beast = FoeType.objects.create(name_de="Bestie", name_en="Beast")
        cls.wolf = Foe.objects.create(
            name_de="Wolf", name_en="Wolf", slug="wolf", type=beast, health=7
        )
        cls.wolf.extensions.add(cls.world)
        cls.yeti = Foe.objects.create(name_de="Yeti", slug="yeti", type=beast)
        cls.yeti.extensions.add(cls.elsewhere)
        cls.hound = Foe.objects.create(
            name_de="Aschehund",
            slug="ash-hound",
            type=beast,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
        )

    def test_add_change_and_remove_a_companion(self):
        available = self.call("read", path=self.path("foes", "available.md"))
        self.assertIn(f"* Wolf - id {self.wolf.pk}; health 7", available)
        self.assertIn(f"Aschehund - id {self.hound.pk}", available)
        self.assertNotIn("Yeti", available)
        index = self.path("foes")
        self.assertIn(
            "use an id from",
            self.write(index, {"id": self.yeti.pk}, expect_error=True),
        )
        path = self.write(index, {"id": self.wolf.pk})
        row = self.pc.characterfoe_set.get()
        self.assertEqual((row.health, row.max_health), (7, 7))

        self.write(path, {"name": "Fang", "max_health": 9, "is_familiar": True})
        row.refresh_from_db()
        self.assertEqual((row.name, row.max_health, row.is_familiar), ("Fang", 9, True))
        self.assertEqual(row.health, 7)
        self.write(path, {"max_health": 4})
        row.refresh_from_db()
        self.assertEqual((row.health, row.max_health), (4, 4))
        doc = self.call("read", path=path)
        self.assertIn("# Fang", doc)
        self.assertIn('foe: "/foes/wolf.md"', doc)
        for fields, message in (
            ({"max_health": 0}, "max_health: must be from 1 to 1000"),
            ({"health": 3}, "unknown field 'health'"),
            ({"name": "x" * 31}, "name"),
        ):
            with self.subTest(fields=fields):
                self.assertIn(message, self.write(path, fields, expect_error=True))

        # A write to a row loaded before a spend keeps the spend.
        from apps.armory.models import ProtectionType
        from apps.knowledge.kinds.character_companions import FoesRelation

        fur = ProtectionType.objects.create(name_de="Fell")
        self.wolf.foeprotection_set.create(protection_type=fur, value=2)
        stale = CharacterFoe.objects.get(pk=row.pk)
        CharacterFoe.objects.get(pk=row.pk).spend_protection(fur)
        FoesRelation().update(self.pc, stale, {"max_health": 3})
        row.refresh_from_db()
        self.assertEqual(row.protection_used, {str(fur.pk): 1})
        self.assertEqual((row.health, row.max_health), (3, 3))

        # A lowered maximum takes the health in the database: two wounds
        # after the row was loaded stay.
        row.max_health = row.health = 9
        row.save()
        stale = CharacterFoe.objects.get(pk=row.pk)
        for _wound in range(2):
            CharacterFoe.objects.get(pk=row.pk).modify_health("wound")
        FoesRelation().update(self.pc, stale, {"max_health": 8})
        row.refresh_from_db()
        self.assertEqual((row.health, row.max_health), (7, 8))
        self.assertEqual(stale.health, 7)

        self.call("delete", path=path)
        self.assertFalse(CharacterFoe.objects.filter(pk=row.pk).exists())
