from apps.characters.models import Pronoun
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.test_data import DataTestCase
from apps.knowledge.tests.utils import create_user
from apps.rules.models import Extension, Template, TemplateCategory


def template(name, category, extension, cost=1, **kwargs):
    obj = Template.objects.create(
        name_de=name, name_en=name, category=category, cost=cost, **kwargs
    )
    if extension is not None:
        obj.extensions.add(extension)
    return obj


class TemplatesRelationTest(DataTestCase):
    """``self.pc`` uses the ``Ashes`` world; one template per scoping case."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.pc.extensions.add(cls.campaign.world_extension)
        cls.pc.reputation = 3
        cls.pc.save()
        cls.category = TemplateCategory.objects.create(
            name_de="Combat", name_en="Combat"
        )
        cls.creation_only = TemplateCategory.objects.create(
            name_de="Origin", name_en="Origin", allow_for_reputation=False
        )
        cls.world = cls.campaign.world_extension
        cls.brawler = template("Brawler", cls.category, cls.world, cost=2)
        cls.sniper = template("Sniper", cls.category, cls.world, cost=2)
        cls.foreign = template(
            "Foreign",
            cls.category,
            Extension.objects.create(name_de="Elsewhere", identifier="elsewhere"),
        )
        cls.origin = template("Noble", cls.creation_only, cls.world)
        cls.homebrew = template(
            "Table rule",
            cls.category,
            None,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
        )
        cls.other_homebrew = template(
            "Their rule",
            cls.category,
            None,
            is_homebrew=True,
            homebrew_campaign=cls.other_campaign,
        )
        cls.base = f"/characters/{cls.pc.slug}/templates"

    def test_available_lists_the_sheet_scope(self):
        text = self.call("read", path=f"{self.base}/available.md")
        self.assertIn(f"* Brawler - id {self.brawler.pk}; Combat, cost 2", text)
        self.assertIn(f"Table rule - id {self.homebrew.pk}", text)
        self.assertIn("Reputation available: 3", text)
        for name in ("Foreign", "Noble", "Their rule"):
            self.assertNotIn(name, text)

    def test_add_read_and_remove_a_template(self):
        path = self.call(
            "write", path=f"{self.base}/index.md", fields={"id": self.brawler.pk}
        )
        row = self.pc.charactertemplate_set.get()
        self.assertEqual(path, f"Saved {self.base}/{row.pk}.md")
        path = path.removeprefix("Saved ")
        self.assertEqual(row.template, self.brawler)
        self.assertEqual(self.pc.reputation_available, 1)

        listing = self.call("read", path=f"{self.base}/index.md")
        self.assertIn(f"* [Brawler]({self.base}/{row.pk}.md) - Combat, cost 2", listing)
        doc = self.call("read", path=path)
        self.assertIn('type: "character-template"', doc)
        self.assertIn(f"catalog_id: {self.brawler.pk}", doc)
        self.assertNotIn("Brawler", self.call("read", path=f"{self.base}/available.md"))

        self.call("delete", path=path)
        self.assertFalse(self.pc.charactertemplate_set.exists())
        self.assertEqual(self.pc.reputation_available, 3)

    def test_add_refuses_out_of_scope_owned_and_unaffordable_ids(self):
        index_path = f"{self.base}/index.md"
        for obj in (self.foreign, self.origin, self.other_homebrew):
            text = self.call(
                "write", expect_error=True, path=index_path, fields={"id": obj.pk}
            )
            self.assertIn(f"use an id from {self.base}/available.md", text)
        self.call("write", path=index_path, fields={"id": self.brawler.pk})
        text = self.call(
            "write", expect_error=True, path=index_path, fields={"id": self.brawler.pk}
        )
        self.assertIn("already has this template", text)
        text = self.call(
            "write", expect_error=True, path=index_path, fields={"id": self.sniper.pk}
        )
        self.assertIn("Not enough reputation: Sniper costs 2", text)
        text = self.call(
            "write", expect_error=True, path=index_path, fields={"cost": 0}
        )
        self.assertIn("unknown field 'cost'; writable: id", text)
        self.assertEqual(self.pc.charactertemplate_set.count(), 1)

    def test_rows_have_no_writable_fields(self):
        row = self.pc.charactertemplate_set.create(template=self.brawler)
        text = self.call(
            "write",
            expect_error=True,
            path=f"{self.base}/{row.pk}.md",
            fields={"template": self.sniper.pk},
        )
        self.assertIn("delete this document to remove it", text)

    def test_non_editor_may_read_but_not_change(self):
        row = self.pc.charactertemplate_set.create(template=self.brawler)
        token = self.outsider_token
        listing = self.call("read", token=token, path=f"{self.base}/index.md")
        self.assertIn("Brawler", listing)
        self.assertNotIn("to add a template", listing)
        self.assertIn(
            "editable: false",
            self.call("read", token=token, path=f"{self.base}/{row.pk}.md"),
        )
        self.call(
            "write",
            token=token,
            expect_error=True,
            path=f"{self.base}/index.md",
            fields={"id": self.sniper.pk},
        )
        self.call(
            "delete", token=token, expect_error=True, path=f"{self.base}/{row.pk}.md"
        )
        self.assertEqual(list(self.pc.charactertemplate_set.all()), [row])

    def test_game_master_may_add_to_a_player_character(self):
        self.call(
            "write",
            token=self.gm_token,
            path=f"{self.base}/index.md",
            fields={"id": self.homebrew.pk},
        )
        self.assertTrue(self.pc.charactertemplate_set.filter(template=self.homebrew))

    def test_rows_of_another_character_are_not_found(self):
        other = self.other_pc.charactertemplate_set.create(template=self.brawler)
        self.call("read", expect_error=True, path=f"{self.base}/{other.pk}.md")
        self.call("delete", expect_error=True, path=f"{self.base}/{other.pk}.md")
        self.assertTrue(self.other_pc.charactertemplate_set.exists())


class CharacterDocRelationsTest(DataTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.she = Pronoun.objects.create(
            nominative_de="she",
            dative_de="her",
            possessive_de="her",
            copula_verb_de="is",
        )
        cls.stranger = create_user("stranger")
        cls.stranger_token = AccessToken.issue(cls.stranger)

    def test_frontmatter_links_relations_and_shows_pronoun(self):
        text = self.call("read", path=f"/characters/{self.pc.slug}")
        self.assertIn(
            f'templates: "/characters/{self.pc.slug}/templates/index.md"', text
        )
        self.assertIn('pronoun: "they/them"', text)
        self.assertIn(f"{self.she.pk} (she/her)", text)
        self.assertIn("Change the templates through their lists", text)

    def test_pronoun_is_writable_by_id(self):
        path = f"/characters/{self.pc.slug}"
        self.call("write", path=path, fields={"pronoun": self.she.pk})
        self.pc.refresh_from_db()
        self.assertEqual(self.pc.pronoun, self.she)

        text = self.call(
            "write", expect_error=True, path=path, fields={"pronoun": "she"}
        )
        self.assertIn("pronoun: expected an integer id", text)
        text = self.call("write", expect_error=True, path=path, fields={"pronoun": 0})
        self.assertIn(f"{self.she.pk} (she/her)", text)

    def test_lineage_stays_read_only(self):
        text = self.call(
            "write",
            expect_error=True,
            path=f"/characters/{self.pc.slug}",
            fields={"lineage": self.pc.lineage.pk},
        )
        self.assertIn("unknown field 'lineage'", text)

    def test_non_editor_may_not_change_the_pronoun(self):
        self.call(
            "write",
            token=self.stranger_token,
            expect_error=True,
            path=f"/characters/{self.pc.slug}",
            fields={"pronoun": self.she.pk},
        )
        self.pc.refresh_from_db()
        self.assertNotEqual(self.pc.pronoun, self.she)
