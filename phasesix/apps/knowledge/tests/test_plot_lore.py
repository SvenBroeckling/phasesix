"""Plot lore: a master plot's own foes and items at /plots/<id>/{foes,items}/."""

import json

from apps.armory.models import Item, ItemType
from apps.homebrew.models import make_lore
from apps.knowledge.models import AccessToken
from apps.knowledge.prompts import PROMPTS, plot_prompt
from apps.knowledge.tests.utils import (
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
)
from apps.plots.models import PlotElement, PlotElementFoe
from apps.rules.models import Extension, Foe, FoeType


class PlotLoreTestCase(KnowledgeTestCase):
    """``staff`` made the master ``master``; ``curator`` is another staff member.

    ``gm`` runs ``campaign`` (player ``player``) with the campaign plot ``plot``.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.gm = create_user("gm")
        cls.player = create_user("player")
        cls.staff = create_user("staff", is_staff=True)
        cls.curator = create_user("curator", is_staff=True)
        cls.tokens = {
            user: AccessToken.issue(user)
            for user in (cls.gm, cls.player, cls.staff, cls.curator)
        }
        cls.campaign = create_campaign("Saga", cls.gm, players=[cls.player])
        cls.plot = create_plot("Heist", cls.gm, campaign=cls.campaign)
        cls.master = create_plot(
            "Master heist", cls.staff, extensions_from=cls.campaign
        )
        cls.extra = Extension.objects.create(
            name_de="Extra", identifier="extra", type="x"
        )
        cls.master.extensions.add(cls.extra)
        cls.other_master = create_plot(
            "Other master", cls.staff, extensions_from=cls.campaign
        )
        cls.chapter = PlotElement.objects.create(plot=cls.master, name="The vault")

        cls.beast = FoeType.objects.create(name_de="Bestie", name_en="Beast")
        cls.tools = ItemType.objects.create(name_de="Werkzeuge", name_en="Tools")
        cls.wolf = Foe.objects.create(name_de="Wolf", slug="wolf", type=cls.beast)
        cls.wolf.extensions.add(cls.campaign.world_extension)
        cls.ghost = make_lore(
            Foe.objects.create(
                name_de="Tresorgeist", slug="vault-ghost", type=cls.beast
            ),
            cls.master,
        )
        cls.other_ghost = make_lore(
            Foe.objects.create(name_de="Fremdgeist", slug="far-ghost", type=cls.beast),
            cls.other_master,
        )
        cls.hound = Foe.objects.create(
            name_de="Aschehund",
            slug="ash-hound",
            type=cls.beast,
            is_homebrew=True,
            homebrew_campaign=cls.campaign,
            created_by=cls.gm,
        )
        cls.key = make_lore(
            Item.objects.create(
                name_de="Tresorschlüssel",
                name_en="Vault key",
                type=cls.tools,
                weight=1,
                price=1,
                created_by=cls.staff,
            ),
            cls.master,
        )

    def as_user(self, user, tool, expect_error=False, **arguments):
        return self.call(tool, self.tokens[user], expect_error, **arguments)

    def write(self, user, path, fields, expect_error=False, lang="en"):
        return self.as_user(
            user, "write", expect_error, path=path, fields=fields, lang=lang
        ).removeprefix("Saved ")

    def master_path(self, tail):
        return f"/plots/{self.master.pk}{tail}"


class PlotFoesTest(PlotLoreTestCase):
    def test_the_masters_editors_read_its_lore_foes(self):
        foes = self.master_path("/foes/")
        for user in (self.staff, self.curator):
            text = self.as_user(user, "read", path=foes, lang="en")
            self.assertIn("* [Tresorgeist](/foes/vault-ghost.md)", text)
            self.assertIn("Write here to create one", text)
            self.assertNotIn("far-ghost", text)
            self.assertNotIn("wolf", text)
        self.as_user(self.gm, "read", True, path=foes)

    def test_a_campaign_plot_has_no_lore_but_points_at_the_campaign(self):
        text = self.as_user(self.gm, "read", True, path=f"/plots/{self.plot.pk}/foes/")
        self.assertIn("Only a master plot has plot lore.", text)
        self.assertIn(f"/campaigns/{self.campaign.slug}/foes/index.md", text)
        text = self.write(
            self.gm,
            f"/plots/{self.plot.pk}/items/",
            {"name": "Key", "type": "Tools"},
            expect_error=True,
        )
        self.assertIn(f"/campaigns/{self.campaign.slug}/items/index.md", text)
        self.assertFalse(Item.objects.filter(name_en="Key").exists())

    def test_an_editor_creates_a_lore_foe_linked_to_an_element(self):
        element = f"/plots/{self.master.pk}/elements/{self.chapter.pk}.md"
        path = self.write(
            self.curator,
            self.master_path("/foes/"),
            {"name": "Vault warden", "type": "Beast", "element": element},
        )
        foe = Foe.objects.get(name_en="Vault warden")
        self.assertEqual(path, f"/foes/{foe.slug}.md")
        self.assertTrue(foe.is_lore)
        self.assertEqual(foe.homebrew_plot, self.master)
        self.assertIsNone(foe.homebrew_campaign)
        self.assertEqual(foe.name_de, "Vault warden")
        self.assertEqual(foe.created_by, self.curator)
        self.assertEqual(
            set(foe.extensions.all()),
            {
                self.campaign.world_extension,
                self.campaign.epoch_extension,
                self.extra,
            },
        )
        link = PlotElementFoe.objects.get(plotelement=self.chapter, foe=foe)
        self.assertFalse(link.is_visible)
        self.assertEqual(link.count, 1)

        # With a count; a count needs an element, and staff set no extensions.
        foes = self.master_path("/foes/")
        for fields, message in (
            ({"count": 3}, "count: needs an element"),
            ({"count": 100, "element": element}, "count: must be from 1 to 99"),
            ({"extensions": ["extra"]}, "only a superuser sets"),
        ):
            with self.subTest(fields=fields):
                text = self.write(
                    self.curator, foes, {"name": "X", "type": "Beast", **fields}, True
                )
                self.assertIn(message, text)
        self.assertFalse(Foe.objects.filter(name_en="X").exists())
        self.write(
            self.curator,
            foes,
            {"name": "Guard", "type": "Beast", "element": element, "count": 4},
        )
        guard = Foe.objects.get(name_en="Guard")
        self.assertEqual(
            PlotElementFoe.objects.get(plotelement=self.chapter, foe=guard).count, 4
        )

    def test_creating_needs_an_editor_and_a_type(self):
        foes = self.master_path("/foes/")
        self.write(self.gm, foes, {"name": "Nope", "type": "Beast"}, True)
        text = self.write(self.staff, foes, {"name": "Nope"}, True)
        self.assertIn("type: required", text)
        self.assertFalse(Foe.objects.filter(name_en="Nope").exists())

    def test_the_masters_editors_read_and_write_a_lore_foe(self):
        Foe.objects.filter(pk=self.ghost.pk).update(
            motives_and_tactics_en="Guards the vault."
        )
        text = self.as_user(self.curator, "read", path="/foes/vault-ghost.md")
        self.assertIn("editable: true", text)
        self.assertIn("## Motives and tactics\n\nGuards the vault.", text)
        self.assertIn(f'plot: "/plots/{self.master.pk}.md"', text)
        self.write(self.curator, "/foes/vault-ghost.md", {"health": 12})
        self.ghost.refresh_from_db()
        self.assertEqual(self.ghost.health, 12)
        self.write(
            self.curator,
            "/foes/vault-ghost/actions/",
            {"name": "Wail", "effect": "Fear"},
        )
        self.assertTrue(self.ghost.foeaction_set.filter(name_en="Wail").exists())

    def test_lore_foes_stay_hidden_from_campaigns(self):
        for user in (self.gm, self.player):
            self.as_user(user, "read", True, path="/foes/vault-ghost.md")
            self.assertNotIn(
                "vault-ghost", self.as_user(user, "search", query="Tresorgeist")
            )
        self.assertIn(
            "vault-ghost", self.as_user(self.curator, "search", query="Tresorgeist")
        )
        text = self.as_user(
            self.gm, "read", path=f"/campaigns/{self.campaign.slug}/foes/"
        )
        self.assertNotIn("vault-ghost", text)

    def test_a_masters_elements_link_world_foes_and_its_own_lore(self):
        element = self.master_path(f"/elements/{self.chapter.pk}.md")
        self.write(
            self.staff,
            element,
            {"foes": ["/foes/wolf.md", "/foes/vault-ghost.md"]},
        )
        self.assertEqual(
            set(self.chapter.foes.all()),
            {self.wolf, self.ghost},
        )
        for foreign in ("/foes/far-ghost.md", "/foes/ash-hound.md"):
            text = self.write(self.staff, element, {"foes": [foreign]}, True)
            self.assertIn("is not in this plot's or campaign's scope", text)
        self.assertEqual(set(self.chapter.foes.all()), {self.wolf, self.ghost})

        # New links follow in the written order, kept ones keep their place,
        # in the element's frontmatter and its foe counts alike.
        for slug in ("crow", "bear"):
            Foe.objects.create(name_de=slug, slug=slug, type=self.beast).extensions.add(
                self.campaign.world_extension
            )
        self.write(self.staff, element, {"foes": []})
        written = ["/foes/crow.md", "/foes/vault-ghost.md", "/foes/wolf.md"]
        self.write(self.staff, element, {"foes": written})
        self.write(self.staff, element, {"foes": ["/foes/bear.md", *written[::-1]]})

        def frontmatter(field):
            text = self.as_user(self.staff, "read", path=element, lang="en")
            return json.loads(text.split(f"\n{field}: ", 1)[1].split("\n", 1)[0])

        self.assertEqual(frontmatter("foes"), [*written, "/foes/bear.md"])
        self.assertEqual(list(frontmatter("foe_counts")), [*written, "/foes/bear.md"])
        with self.subTest("a path written twice is linked once"):
            self.write(self.staff, element, {"foes": []})
            twice = ["/foes/wolf.md", "/foes/crow.md", "/foes/wolf.md"]
            self.write(self.staff, element, {"foes": twice})
            self.assertEqual(frontmatter("foes"), ["/foes/wolf.md", "/foes/crow.md"])
            self.assertEqual(
                PlotElementFoe.objects.filter(plotelement=self.chapter).count(), 2
            )

    def test_a_scene_counts_its_foes(self):
        element = self.master_path(f"/elements/{self.chapter.pk}.md")
        self.wolf.role, self.wolf.tier = "minion", 1
        self.wolf.save()
        self.write(
            self.staff,
            element,
            {"foes": ["/foes/wolf.md"], "foe_counts": {"/foes/wolf.md": 6}},
        )
        text = self.as_user(self.staff, "read", path=element, lang="en")
        self.assertIn('foe_counts: {"/foes/wolf.md": 6}', text)
        self.assertIn("* [Wolf](/foes/wolf.md) - 6x, minion, tier 1", text)
        self.assertIn('"foe_counts":', text)

        # Linking more keeps the count, and counts change on their own.
        self.write(
            self.staff,
            element,
            {"foes": ["/foes/wolf.md", "/foes/vault-ghost.md"]},
        )
        self.write(self.staff, element, {"foe_counts": {"vault-ghost": 2}})
        self.assertEqual(
            dict(
                PlotElementFoe.objects.filter(plotelement=self.chapter).values_list(
                    "foe__slug", "count"
                )
            ),
            {"wolf": 6, "vault-ghost": 2},
        )
        for counts, message in (
            ({"/foes/far-ghost.md": 2}, "is not linked to this element"),
            ({"/foes/wolf.md": 0}, "must be from 1 to 99"),
            ({"/foes/wolf.md": "6"}, "expected an integer"),
            (["/foes/wolf.md"], "foe_counts: expected an object"),
        ):
            with self.subTest(counts=counts):
                text = self.write(self.staff, element, {"foe_counts": counts}, True)
                self.assertIn(message, text)
        self.assertEqual(
            PlotElementFoe.objects.get(plotelement=self.chapter, foe=self.wolf).count,
            6,
        )
        # The register lists each foe once, with role and tier.
        register = self.as_user(self.staff, "read", path=self.master_path("/index.md"))
        self.assertIn("* [Wolf](/foes/wolf.md) - minion, tier 1", register)


class PlotItemsTest(PlotLoreTestCase):
    def test_the_masters_editors_read_its_lore_items(self):
        items = self.master_path("/items/")
        text = self.as_user(self.curator, "read", path=items, lang="en")
        self.assertIn(f"* [Vault key](/items/{self.key.pk}.md) - Tools", text)
        self.assertIn("create a homebrew item as plot lore", text)
        self.as_user(self.gm, "read", True, path=items)

    def test_an_editor_creates_a_lore_item_in_both_languages(self):
        path = self.write(
            self.staff,
            self.master_path("/items/"),
            {"name": "Siegel", "type": "Werkzeuge", "price": 0},
            lang="de",
        )
        item = Item.objects.get(name_de="Siegel")
        self.assertEqual(path, f"/items/{item.pk}.md")
        self.assertTrue(item.is_lore)
        self.assertEqual(item.homebrew_plot, self.master)
        self.assertIsNone(item.homebrew_campaign)
        self.assertIsNone(item.homebrew_character)
        self.assertIn(self.extra, item.extensions.all())
        self.write(self.curator, path, {"name": "Seal"}, lang="en")
        item.refresh_from_db()
        self.assertEqual((item.name_de, item.name_en), ("Siegel", "Seal"))

    def test_a_lore_item_names_its_plot_and_stays_hidden_from_campaigns(self):
        path = f"/items/{self.key.pk}.md"
        text = self.as_user(self.curator, "read", path=path, lang="en")
        self.assertIn("editable: true", text)
        self.assertIn(f'plot: "/plots/{self.master.pk}.md"', text)
        self.assertIn(self.master.get_editor_url(), text)
        self.assertNotIn("campaign:", text)
        self.as_user(self.gm, "read", True, path=path)
        self.assertNotIn(path, self.as_user(self.gm, "search", query="Vault key"))
        text = self.as_user(
            self.gm, "read", path=f"/campaigns/{self.campaign.slug}/items/"
        )
        self.assertNotIn(path, text)


class PlotLoreLinksTest(PlotLoreTestCase):
    def test_a_masters_index_and_concept_point_at_its_lore(self):
        text = self.as_user(self.staff, "read", path=self.master_path("/index.md"))
        self.assertIn(f"[Plot foes]({self.master_path('/foes/index.md')})", text)
        self.assertIn(f"[Plot items]({self.master_path('/items/index.md')})", text)
        lore = text.split("## Plot lore")[1]
        self.assertIn("[Tresorgeist](/foes/vault-ghost.md) - foe", lore)
        self.assertIn(f"(/items/{self.key.pk}.md) - item, ", lore)
        self.assertNotIn("far-ghost", text)
        concept = self.as_user(self.staff, "read", path=self.master_path(".md"))
        self.assertIn(f'lore_foes: "{self.master_path("/foes/index.md")}"', concept)
        self.assertIn(f'lore_items: "{self.master_path("/items/index.md")}"', concept)


class PlotLorePromptTest(PlotLoreTestCase):
    def test_the_prompt_says_where_foes_and_items_are_created(self):
        text = plot_prompt(self.master, self.staff)
        self.assertIn("This is a master plot", text)
        self.assertIn(self.master_path("/foes/index.md"), text)
        self.assertIn(self.master_path("/items/index.md"), text)
        self.assertNotIn("campaign's homebrew in /campaigns/", text)
        self.assertIn("play_order for its suggested place", text)
        self.assertIn("null: optional, in free order", text)
        self.assertIn("only a hint for game masters", text)
        self.assertIn("complexity and sessions_min/sessions_max", text)

        text = plot_prompt(self.plot, self.gm)
        self.assertIn(
            f"campaign's homebrew in /campaigns/{self.campaign.slug}/foes/index.md",
            text,
        )
        self.assertIn(f"/campaigns/{self.campaign.slug}/items/index.md", text)
        self.assertNotIn("This is a master plot", text)
        self.assertNotIn("play_order for its suggested place", text)
        self.assertNotIn("campaign's homebrew in", plot_prompt(self.plot, self.player))

    def test_the_plot_prompt_notes_describe_both_places(self):
        notes = PROMPTS["plot"].notes
        self.assertIn("/campaigns/<slug>/foes/", notes)
        self.assertIn("/plots/<id>/foes/", notes)
        self.assertIn("A master's play_order is its suggested place", notes)
        self.assertIn("only a hint", notes)
        self.assertIn("A master without a place (null) is optional", notes)
        self.assertIn("/plots/<id>/items/", notes)
