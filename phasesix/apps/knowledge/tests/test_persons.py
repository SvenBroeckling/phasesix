"""The persons of a world: ``is_person``, the original of a page and the page
that lists them."""

from apps.armory.models import CurrencyMap
from apps.characters.models import Character, Pronoun
from apps.knowledge.docs import read_frontmatter
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import KnowledgeTestCase, create_user
from apps.rules.models import Extension, Lineage
from apps.worlds.models import WikiPage, World

PERSONS = "/worlds/welt/persons/index.md"
THYRIA = "/worlds/welt/wiki/thyria.md"


class PersonsTest(KnowledgeTestCase):
    """``owner`` made the world, ``self.user`` only reads it."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner = create_user("owner")
        cls.owner_token = AccessToken.issue(cls.owner)
        cls.epoch, cls.other_epoch = (
            Extension.objects.create(name_de=name, identifier=name, type="e")
            for name in ("alt", "neu")
        )
        cls.world = World.objects.create(
            name_de="Welt",
            brand_name_de="Welt",
            slug="welt",
            created_by=cls.owner,
            visibility=World.Visibility.PUBLIC,
            extension=Extension.objects.create(
                name_de="Welt",
                identifier="welt",
                type="w",
                currency_map=CurrencyMap.objects.create(name="Taler"),
                fixed_epoch=cls.epoch,
            ),
        )
        cls.page = WikiPage.objects.create(
            name_de="Thyria", slug="thyria", text_de="Lehrmeisterin.", world=cls.world
        )
        cls.lineage = Lineage.objects.create(name_de="Mensch", base_max_health=6)
        cls.lineage.extensions.add(cls.world.extension)
        cls.pronoun = Pronoun.objects.create(nominative_de="sie", dative_de="ihr")

    def write(self, path, token=None, expect_error=False, **fields):
        return self.call(
            "write", token or self.owner_token, expect_error, path=path, fields=fields
        )

    def head(self, path, token=None):
        return read_frontmatter(self.call("read", token, path=path))

    def create(self, token=None, expect_error=False, **fields):
        fields = {
            "page": THYRIA,
            "lineage": self.lineage.pk,
            "pronoun": self.pronoun.pk,
        } | fields
        return self.write(PERSONS, token, expect_error, **fields)

    def test_an_original_is_created_for_a_page_and_told_from_its_copy(self):
        self.assertIn("may not", self.create(self.token, True))
        self.create(size=170)

        self.page.refresh_from_db()
        original = self.page.character
        self.assertTrue(original.is_original and self.page.is_person)
        self.assertEqual((original.name, original.size), ("Thyria", 170))
        self.assertEqual(
            set(original.extensions.all()), {self.world.extension, self.epoch}
        )
        path = f"/characters/{original.slug}.md"
        self.assertEqual(self.head(THYRIA)["character"], path)
        self.assertIn(path, self.call("read", path=PERSONS))
        head = self.head(path)
        self.assertEqual((head["is_original"], head["wiki_page"]), (True, THYRIA))
        self.assertFalse(head["editable"])

        # Only who may edit the copy learns whom it copies.
        copy = original.clone(created_by=self.owner)
        copy_path = f"/characters/{copy.slug}.md"
        head = self.head(copy_path, self.owner_token)
        self.assertEqual(
            (head["is_original"], head["wiki_page"], head["original"]),
            (False, THYRIA, path),
        )
        self.assertNotIn(THYRIA, self.call("read", path=copy_path))
        # One original per page, and it stays.
        self.assertIn("already", self.create(expect_error=True))
        for value in (copy_path, None):
            self.write(THYRIA, expect_error=True, character=value)
        self.write(THYRIA, character=path)

    def test_a_wrong_choice_creates_nothing(self):
        for fields in (
            {"page": "/worlds/welt/wiki/nobody.md"},
            {"lineage": 0},
            {"lineage": None},
            {"epoch": self.other_epoch.pk},
            {"extensions": [self.epoch.pk]},
            {"campaign": 1},
        ):
            with self.subTest(fields=fields):
                self.create(expect_error=True, **fields)
        self.assertFalse(Character.objects.exists())

    def test_a_page_with_a_name_too_long_for_a_character_needs_one(self):
        name = "Thyria " * 14
        WikiPage.objects.filter(pk=self.page.pk).update(name_de=name, name_en=name)
        self.assertIn("name: required", self.create(expect_error=True))
        self.create(name="Thyria")
        self.assertEqual(Character.objects.get().name, "Thyria")

    def test_pages_are_marked_as_persons_and_the_world_names_their_list(self):
        self.write(THYRIA, self.token, True, is_person=True)
        self.write("/worlds/welt.md", self.token, True, persons_page=THYRIA)
        self.assertNotIn(THYRIA, self.call("read", path=PERSONS))

        self.write(THYRIA, is_person=True)
        self.write("/worlds/welt.md", persons_page=THYRIA)

        self.assertIn(THYRIA, self.call("read", path=PERSONS))
        self.assertTrue(self.head(THYRIA)["is_person"])
        self.assertEqual(self.head("/worlds/welt.md")["persons_page"], THYRIA)
        self.write("/worlds/welt.md", persons_page=None)
        self.world.refresh_from_db()
        self.assertIsNone(self.world.persons_page)

    def test_staff_set_the_persons_page_of_a_core_world_but_not_its_texts(self):
        World.objects.filter(pk=self.world.pk).update(is_core=True)
        self.owner.is_staff = True
        self.owner.save()
        self.write("/worlds/welt.md", persons_page=THYRIA)
        self.write("/worlds/welt.md", expect_error=True, name="Neu")
        self.world.refresh_from_db()
        self.assertEqual(
            (self.world.persons_page, self.world.name), (self.page, "Welt")
        )
