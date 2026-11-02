from django.urls import clear_url_caches

from apps.armory.models import CurrencyMapUnit, Item, ItemType
from apps.characters.character_objects import ItemObject
from apps.characters.models import CharacterAttribute, CharacterItem, Contact, Pronoun
from apps.knowledge import paths
from apps.knowledge.kinds.character_relations import (
    RELATIONS,
    Relation,
    SheetObjectRelation,
    relation_patterns,
)
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.test_data import DataTestCase
from apps.knowledge.tests.utils import create_user
from apps.rules.models import Attribute, Extension, Template, TemplateCategory
from apps.worlds.models import World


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

    def test_npc_only_templates_are_for_plot_npcs(self):
        lizard = template("Scales", self.category, self.world, cost=0, npc_only=True)
        text = self.call("read", path=f"{self.base}/available.md")
        self.assertNotIn("Scales", text)
        text = self.call(
            "write",
            expect_error=True,
            path=f"{self.base}/index.md",
            fields={"id": lizard.pk},
        )
        self.assertIn(f"use an id from {self.base}/available.md", text)

        npc_base = f"/characters/{self.npc.slug}/templates"
        text = self.call("read", token=self.gm_token, path=f"{npc_base}/available.md")
        self.assertIn(f"Scales - id {lizard.pk}", text)
        self.call(
            "write",
            token=self.gm_token,
            path=f"{npc_base}/index.md",
            fields={"id": lizard.pk},
        )
        self.assertTrue(self.npc.charactertemplate_set.filter(template=lizard).exists())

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
        self.assertRegex(
            text, r"Change the [a-z, -]*\btemplates\b[a-z, -]* through their lists"
        )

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


# Framework hooks, on relations that exist only in these tests.


class FreeContacts(Relation):
    """Rows without a catalog."""

    name = "test-contacts"
    title = "Contacts"
    singular = "contact"
    model = Contact
    create_fields = {"name": "The name.", "description": "Who they are."}
    fields = create_fields

    def row_title(self, row):
        return row.name


class FixedAttributes(Relation):
    """Fixed rows with a dynamic field hint."""

    name = "test-attributes"
    title = "Attributes"
    singular = "attribute"
    model = CharacterAttribute
    catalog_field = "attribute"
    addable = False

    def field_hints(self, row):
        return {"modifier": f"The modifier of {row.attribute}."}


class RawAttributes(FixedAttributes):
    """An ``update`` that writes whatever it gets, like a careless FK override."""

    name = "test-raw-attributes"

    def update(self, character, row, fields):
        for name, value in fields.items():
            setattr(row, name, value)
        row.save()


class QuantityItemObject(ItemObject):
    """The sheet's item modal, reading a quantity and a container from POST."""

    def add(self, pk):
        container = self.request.POST.get("container")
        self.character.characteritem_set.create(
            item=Item.objects.get(id=pk),
            quantity=int(self.request.POST.get("quantity", 1)),
            in_container=self.character.characteritem_set.get(pk=container)
            if container
            else None,
        )


class BuyableItems(SheetObjectRelation):
    name = "test-items"
    title = "Items"
    singular = "item"
    model = CharacterItem
    catalog_field = "item"
    character_object = QuantityItemObject
    buyable = True
    add_refused = "The quantity of {obj} must be a whole number."
    create_fields = {"quantity": "How many.", "container": "A container row id."}


class RelationHooksTest(DataTestCase):
    relations = (FreeContacts, FixedAttributes, RawAttributes, BuyableItems)

    @classmethod
    def setUpClass(cls):
        cls.added = relation_patterns(*cls.relations)
        paths.urlpatterns.extend(cls.added)
        clear_url_caches()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        for pattern in cls.added:
            paths.urlpatterns.remove(pattern)
        del RELATIONS[-len(cls.relations) :]
        clear_url_caches()

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.world = cls.campaign.world_extension
        cls.world.is_active = True
        cls.world.save()
        cls.pc.extensions.add(cls.world)
        cls.strength = Attribute.objects.create(
            name_de="Strength", name_en="Strength", identifier="strength", kind="p"
        )
        cls.pc_strength = cls.pc.characterattribute_set.create(attribute=cls.strength)
        gear = ItemType.objects.create(name_de="Gear", name_en="Gear")
        cls.rope = Item.objects.create(
            name_de="Rope", name_en="Rope", type=gear, weight=1, price=4
        )
        cls.rope.extensions.add(cls.world)
        cls.foreign_item = Item.objects.create(
            name_de="Foreign", name_en="Foreign", type=gear, weight=1, price=1
        )
        cls.foreign_item.extensions.add(
            Extension.objects.create(
                name_de="Elsewhere", identifier="elsewhere", is_active=True
            )
        )
        coin = CurrencyMapUnit.objects.create(
            currency_map=cls.pc.currency_map, name_de="Coin", value=1, is_common=True
        )
        cls.purse = cls.pc.charactercurrency_set.create(
            currency_map_unit=coin, quantity=10
        )

    def base(self, relation):
        return f"/characters/{self.pc.slug}/{relation}"

    def test_rows_without_catalog_are_created_from_fields(self):
        index_path = f"{self.base('test-contacts')}/index.md"
        listing = self.call("read", path=index_path)
        self.assertIn("Write `name`: The name.; `description`: Who they are.", listing)
        self.assertNotIn("`id`", listing)
        self.call(
            "read", expect_error=True, path=f"{self.base('test-contacts')}/available.md"
        )

        path = self.call(
            "write", path=index_path, fields={"name": "Mara", "description": "Smuggler"}
        ).removeprefix("Saved ")
        contact = self.pc.contact_set.get()
        self.assertEqual((contact.name, contact.description), ("Mara", "Smuggler"))
        doc = self.call("read", path=path)
        self.assertIn("# Mara", doc)
        self.assertNotIn("catalog_id", doc)

        text = self.call("write", expect_error=True, path=index_path, fields={"id": 1})
        self.assertIn("unknown field 'id'; writable: name, description", text)
        self.call("write", expect_error=True, path=index_path, fields={"name": ""})
        self.call("delete", path=path)
        self.assertFalse(self.pc.contact_set.exists())

    def test_fixed_rows_take_values_but_are_not_added_or_removed(self):
        base = self.base("test-attributes")
        row_path = f"{base}/{self.pc_strength.pk}.md"
        self.assertIn(
            "cannot be added or removed", self.call("read", path=f"{base}/index.md")
        )
        self.assertIn(
            '"modifier": "The modifier of Strength."', self.call("read", path=row_path)
        )
        self.call("read", expect_error=True, path=f"{base}/available.md")

        self.call("write", path=row_path, fields={"modifier": 2})
        self.pc_strength.refresh_from_db()
        self.assertEqual(self.pc_strength.modifier, 2)
        text = self.call("write", expect_error=True, path=row_path, fields={"value": 3})
        self.assertIn("unknown field 'value'; writable: modifier", text)
        text = self.call(
            "write",
            expect_error=True,
            path=f"{base}/index.md",
            fields={"id": self.strength.pk},
        )
        self.assertIn("cannot be added", text)
        self.assertIn(
            "cannot be removed", self.call("delete", expect_error=True, path=row_path)
        )
        self.assertTrue(
            CharacterAttribute.objects.filter(pk=self.pc_strength.pk).exists()
        )

    def test_row_fields_are_whitelisted_before_an_overridden_update(self):
        path = f"{self.base('test-raw-attributes')}/{self.pc_strength.pk}.md"
        text = self.call(
            "write",
            expect_error=True,
            path=path,
            fields={"modifier": 1, "character_id": self.other_pc.pk},
        )
        self.assertIn("unknown field 'character_id'; writable: modifier", text)
        self.pc_strength.refresh_from_db()
        self.assertEqual(
            (self.pc_strength.character, self.pc_strength.modifier), (self.pc, 0)
        )
        self.call("write", path=path, fields={"modifier": 1})
        self.pc_strength.refresh_from_db()
        self.assertEqual(self.pc_strength.modifier, 1)

    def test_create_fields_reach_the_sheet_add(self):
        index_path = f"{self.base('test-items')}/index.md"
        self.call("write", path=index_path, fields={"id": self.rope.pk, "quantity": 3})
        bag = self.pc.characteritem_set.get()
        self.assertEqual(bag.quantity, 3)
        self.call(
            "write",
            path=index_path,
            fields={"id": self.rope.pk, "container": bag.pk},
        )
        self.assertEqual(self.pc.characteritem_set.get(in_container=bag).quantity, 1)

        text = self.call(
            "write",
            expect_error=True,
            path=index_path,
            fields={"id": self.rope.pk, "quantity": "x"},
        )
        self.assertIn("The quantity of Rope must be a whole number.", text)
        text = self.call(
            "write",
            expect_error=True,
            path=index_path,
            fields={"id": self.rope.pk, "container": 0},
        )
        self.assertIn("names something that does not exist; `quantity`", text)
        self.assertEqual(self.pc.characteritem_set.count(), 2)
        self.purse.refresh_from_db()
        self.assertEqual(self.purse.quantity, 10)

    def test_buy_charges_the_price_and_refuses_without_money(self):
        index_path = f"{self.base('test-items')}/index.md"
        self.assertIn("`buy`: true pays the price", self.call("read", path=index_path))
        self.assertIn(
            "Money available: 10 Coin.",
            self.call("read", path=f"{self.base('test-items')}/available.md"),
        )
        self.call("write", path=index_path, fields={"id": self.rope.pk, "buy": True})
        self.purse.refresh_from_db()
        self.assertEqual(self.purse.quantity, 6)

        self.purse.quantity = 3
        self.purse.save()
        text = self.call(
            "write",
            expect_error=True,
            path=index_path,
            fields={"id": self.rope.pk, "buy": True},
        )
        self.assertIn(
            "Not enough money to buy Rope (price 4.00). Money available: 3 Coin.", text
        )
        text = self.call(
            "write",
            expect_error=True,
            path=index_path,
            fields={"id": self.rope.pk, "buy": "yes"},
        )
        self.assertIn("buy: expected true or false", text)
        self.assertEqual(self.pc.characteritem_set.count(), 1)
        self.purse.refresh_from_db()
        self.assertEqual(self.purse.quantity, 3)

    def test_character_without_extensions_is_scoped_to_its_campaign_world(self):
        category = TemplateCategory.objects.create(name_de="Combat", name_en="Combat")
        template("Brawler", category, self.world)
        template(
            "Foreign",
            category,
            Extension.objects.get(identifier="elsewhere"),
        )
        self.pc.extensions.clear()
        available = f"{self.base('templates')}/available.md"
        self.assertIn("Foreign", self.call("read", path=available))
        World.objects.create(
            name_de="Ashes",
            brand_name_de="Ashes",
            slug="ashes",
            extension=self.world,
        )
        text = self.call("read", path=available)
        self.assertIn("Brawler", text)
        self.assertNotIn("Foreign", text)

    def test_non_editor_may_not_use_the_hooks(self):
        token = self.outsider_token
        for path, fields in (
            (f"{self.base('test-contacts')}/index.md", {"name": "Spy"}),
            (
                f"{self.base('test-attributes')}/{self.pc_strength.pk}.md",
                {"modifier": 5},
            ),
            (f"{self.base('test-items')}/index.md", {"id": self.rope.pk, "buy": True}),
        ):
            self.call("write", token=token, expect_error=True, path=path, fields=fields)
        self.assertFalse(self.pc.contact_set.exists())
        self.assertFalse(self.pc.characteritem_set.exists())
        self.pc_strength.refresh_from_db()
        self.assertEqual(self.pc_strength.modifier, 0)
