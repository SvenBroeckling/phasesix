import json
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.characters.models import Character
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import (
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
)
from apps.plots.models import Handout, PlotElement, PlotElementHandout
from apps.plots.npcs import create_quick_npc
from apps.plots.visibility import campaign_plot_context
from apps.worlds.models import World


class PlotDocsTest(KnowledgeTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.gm = create_user("gm")
        cls.player = create_user("player")
        cls.outsider = create_user("outsider")
        cls.staff = create_user("staff", is_staff=True)
        cls.tokens = {
            user: AccessToken.issue(user)
            for user in (cls.gm, cls.player, cls.outsider, cls.staff)
        }
        campaign = create_campaign("Saga", cls.gm, players=[cls.player])
        cls.plot = create_plot("Heist", cls.gm, campaign)
        cls.plot.gm_description = "The fence betrays them."
        cls.plot.save()
        cls.chapter = PlotElement.objects.create(
            plot=cls.plot,
            name="The vault",
            player_summary="A locked vault.",
            gm_notes="The guard is a traitor.",
            is_visible=True,
        )
        cls.scene = PlotElement.objects.create(
            plot=cls.plot, parent=cls.chapter, name="Ambush", gm_notes="Wolves."
        )
        cls.map = Handout.objects.create(name="Vault map", description="Lines.")
        cls.letter = Handout.objects.create(name="Secret letter", description="Ink.")
        cls.chapter.handouts.add(cls.map, through_defaults={"is_visible": True})
        cls.chapter.handouts.add(cls.letter)
        cls.npc = create_quick_npc(cls.plot, cls.gm, "Mira", element=cls.chapter)

        other = create_campaign("Other", cls.gm)
        other_plot = create_plot("Elsewhere", cls.gm, other)
        other_element = PlotElement.objects.create(plot=other_plot, name="Far")
        cls.foreign_handout = Handout.objects.create(name="Far note", description="")
        other_element.handouts.add(cls.foreign_handout)
        cls.foreign_npc = create_quick_npc(other_plot, cls.gm, "Stranger")

        cls.master = create_plot("Master heist", cls.staff, extensions_from=campaign)

    def as_user(self, user, tool, expect_error=False, **arguments):
        return self.call(tool, self.tokens[user], expect_error, **arguments)

    def path(self, tail=""):
        return f"/plots/{self.plot.pk}{tail}"

    def element_path(self, element):
        return self.path(f"/elements/{element.pk}.md")

    def handout_path(self, handout):
        return self.path(f"/handouts/{handout.pk}.md")

    def test_game_master_sees_gm_notes_and_hidden_items(self):
        plot = self.as_user(self.gm, "read", path=self.path(".md"))
        self.assertIn("The fence betrays them.", plot)
        self.assertIn("Ambush", plot)
        chapter = self.as_user(self.gm, "read", path=self.element_path(self.chapter))
        self.assertIn("The guard is a traitor.", chapter)
        self.assertIn(self.handout_path(self.letter), chapter)
        register = self.as_user(self.gm, "read", path=self.path("/index.md"))
        for name in ("Ambush", "Secret letter", "Vault map", "Mira"):
            self.assertIn(name, register)
        self.as_user(self.gm, "read", path=self.element_path(self.scene))
        self.as_user(self.gm, "read", path=self.handout_path(self.letter))

    def test_player_view_hides_gm_notes_and_hidden_items(self):
        plot = self.as_user(self.player, "read", path=self.path(".md"))
        self.assertNotIn("The fence betrays them.", plot)
        self.assertNotIn("Ambush", plot)
        chapter = self.as_user(
            self.player, "read", path=self.element_path(self.chapter)
        )
        self.assertIn("A locked vault.", chapter)
        self.assertNotIn("traitor", chapter)
        self.assertIn(self.handout_path(self.map), chapter)
        self.assertNotIn(self.handout_path(self.letter), chapter)
        self.assertIn("editable: false", chapter)
        register = self.as_user(self.player, "read", path=self.path("/index.md"))
        self.assertIn("Vault map", register)
        for name in ("Ambush", "Secret letter", "Mira"):
            self.assertNotIn(name, register)
        self.as_user(self.player, "read", True, path=self.element_path(self.scene))
        self.as_user(self.player, "read", True, path=self.handout_path(self.letter))

    def test_the_player_register_has_no_create_hints(self):
        register = self.as_user(self.player, "read", path=self.path("/index.md"))
        self.assertNotIn("create", register.casefold())
        register = self.as_user(self.gm, "read", path=self.path("/index.md"))
        self.assertIn("create new", register.casefold())

    def test_the_world_is_linked_only_when_the_reader_may_read_it(self):
        world = World.objects.create(
            name_de="Sagawelt",
            brand_name_de="Sagawelt",
            slug="sagawelt",
            created_by=self.staff,
            is_active=False,
            extension=self.plot.world_extension,
        )
        self.assertIn(
            'world: "Sagawelt"', self.as_user(self.gm, "read", path=self.path(".md"))
        )
        world.is_active = True
        world.save()
        self.assertIn(
            'world: "/worlds/sagawelt.md"',
            self.as_user(self.gm, "read", path=self.path(".md")),
        )

    def test_outsiders_cannot_read_the_plot(self):
        self.as_user(self.outsider, "read", True, path=self.path(".md"))
        self.as_user(self.outsider, "read", True, path=self.path("/index.md"))

    def test_master_plots_are_staff_only(self):
        master = f"/plots/{self.master.pk}.md"
        self.as_user(self.gm, "read", True, path=master)
        text = self.as_user(self.staff, "read", path=master)
        self.assertIn("is_master: true", text)

    def test_players_cannot_write(self):
        self.as_user(
            self.player,
            "write",
            True,
            path=self.element_path(self.chapter),
            fields={"name": "Mine"},
        )
        self.as_user(
            self.player,
            "write",
            True,
            path=self.path("/elements/"),
            fields={"name": "X"},
        )
        self.chapter.refresh_from_db()
        self.assertEqual(self.chapter.name, "The vault")

    def test_creating_an_element_starts_hidden_and_can_be_reparented(self):
        text = self.as_user(
            self.gm,
            "write",
            path=self.path("/elements/"),
            fields={"name": "Escape", "parent": self.element_path(self.chapter)},
        )
        element = PlotElement.objects.get(plot=self.plot, name="Escape")
        self.assertEqual(text, f"Saved {self.element_path(element)}")
        self.assertFalse(element.is_visible)
        self.assertEqual(element.parent, self.chapter)
        self.assertEqual(element.ordering, 1)

        self.as_user(
            self.gm,
            "write",
            path=self.element_path(element),
            fields={"parent": None, "gm_notes": "Run."},
        )
        element.refresh_from_db()
        self.assertIsNone(element.parent)
        self.assertEqual(element.gm_notes, "Run.")

        self.as_user(
            self.gm,
            "write",
            True,
            path=self.element_path(self.chapter),
            fields={"parent": self.element_path(self.scene)},
        )
        self.as_user(
            self.gm,
            "write",
            True,
            path=self.element_path(element),
            fields={"is_visible": True},
        )
        self.as_user(
            self.gm, "write", True, path=self.path("/elements/"), fields={"name": ""}
        )

    def test_link_lists_have_set_semantics_and_new_links_are_hidden(self):
        self.as_user(
            self.gm,
            "write",
            path=self.element_path(self.scene),
            fields={
                "handouts": [self.handout_path(self.map)],
                "npcs": [f"/characters/{self.npc.slug}.md"],
                "foes": [],
            },
        )
        link = PlotElementHandout.objects.get(plotelement=self.scene, handout=self.map)
        self.assertFalse(link.is_visible)
        self.assertFalse(self.scene.plotelementnpc_set.get().is_visible)

        self.as_user(
            self.gm,
            "write",
            path=self.element_path(self.chapter),
            fields={"handouts": [self.handout_path(self.map)]},
        )
        kept = PlotElementHandout.objects.get(plotelement=self.chapter)
        self.assertEqual(kept.handout, self.map)
        self.assertTrue(kept.is_visible)
        # The unlinked letter is kept in the plot's holding element.
        self.assertTrue(self.letter.plotelement_set.filter(plot=self.plot).exists())

    def test_npcs_linked_through_the_web_ui_can_be_written_back(self):
        own = Character.objects.create(
            name="GM's own",
            created_by=self.gm,
            lineage=self.npc.lineage,
            pronoun=self.npc.pronoun,
            currency_map=self.npc.currency_map,
        )
        self.scene.npc.add(own)
        element = self.as_user(self.gm, "read", path=self.element_path(self.scene))
        npcs = element.split("npcs: ", 1)[1].split("\n", 1)[0]
        self.assertIn(f"/characters/{own.slug}.md", npcs)
        self.as_user(
            self.gm,
            "write",
            path=self.element_path(self.scene),
            fields={"npcs": json.loads(npcs)},
        )
        self.assertEqual(list(self.scene.npc.all()), [own])

    def test_players_get_no_paths_to_npc_sheets_they_cannot_open(self):
        self.chapter.plotelementnpc_set.update(is_visible=True)
        register = self.as_user(self.player, "read", path=self.path("/index.md"))
        self.assertIn("* Mira", register)
        self.assertNotIn(f"/characters/{self.npc.slug}.md", register)
        chapter = self.as_user(
            self.player, "read", path=self.element_path(self.chapter)
        )
        self.assertIn("npcs: []", chapter)
        self.assertIn("* Mira", chapter)
        npcs = self.as_user(self.player, "read", path=self.path("/npcs/index.md"))
        self.assertIn("* Mira", npcs)
        self.assertNotIn("/characters/", npcs)
        self.assertIn(
            f"/characters/{self.npc.slug}.md",
            self.as_user(self.gm, "read", path=self.path("/index.md")),
        )

    def test_foreign_handouts_and_npcs_are_rejected(self):
        for field, value in (
            ("handouts", self.handout_path(self.foreign_handout)),
            ("npcs", f"/characters/{self.foreign_npc.slug}.md"),
            ("locations", "nonsense"),
        ):
            with self.subTest(field):
                text = self.as_user(
                    self.gm,
                    "write",
                    True,
                    path=self.element_path(self.scene),
                    fields={"name": "Changed", field: [value]},
                )
                self.assertIn("scope", text)
        self.scene.refresh_from_db()
        self.assertEqual(self.scene.name, "Ambush")
        self.assertFalse(self.scene.handouts.exists())
        self.assertFalse(self.scene.npc.exists())

    def test_creating_a_handout_links_it_hidden_to_the_register_element(self):
        text = self.as_user(
            self.gm,
            "write",
            path=self.path("/handouts/"),
            fields={"name": "Ledger", "description": "Debts."},
        )
        handout = Handout.objects.get(name="Ledger")
        self.assertEqual(text, f"Saved {self.handout_path(handout)}")
        link = PlotElementHandout.objects.get(handout=handout)
        self.assertEqual(link.plotelement, self.chapter)
        self.assertFalse(link.is_visible)

    def test_creating_a_quick_npc(self):
        text = self.as_user(
            self.gm,
            "write",
            path=self.path("/npcs/"),
            fields={
                "name": "Bram",
                "role": "Ally",
                "element": self.element_path(self.scene),
            },
        )
        npc = Character.objects.get(name="Bram")
        self.assertEqual(text, f"Saved /characters/{npc.slug}.md")
        self.assertEqual(npc.plot, self.plot)
        self.assertFalse(self.scene.plotelementnpc_set.get(character=npc).is_visible)
        npcs = self.as_user(self.gm, "read", path=self.path("/npcs/index.md"))
        self.assertIn("Bram", npcs)
        self.as_user(
            self.gm, "write", True, path=self.path("/npcs/"), fields={"name": "Mira"}
        )

    def test_only_leaf_elements_can_be_deleted(self):
        self.as_user(self.gm, "delete", True, path=self.element_path(self.chapter))
        self.as_user(self.player, "delete", True, path=self.element_path(self.scene))
        self.as_user(self.gm, "delete", path=self.element_path(self.scene))
        self.assertFalse(PlotElement.objects.filter(pk=self.scene.pk).exists())
        self.assertTrue(PlotElement.objects.filter(pk=self.chapter.pk).exists())

    def test_deleting_a_handout(self):
        self.as_user(self.player, "delete", True, path=self.handout_path(self.letter))
        self.as_user(self.gm, "delete", path=self.handout_path(self.letter))
        self.assertFalse(Handout.objects.filter(pk=self.letter.pk).exists())

    def test_search_returns_name_matches_before_text_matches(self):
        hall = PlotElement.objects.create(
            plot=self.plot, name="Hall", gm_notes="A zebra hide hangs here."
        )
        hide = Handout.objects.create(name="Zebra hide", description="")
        self.chapter.handouts.add(hide)
        text = self.as_user(self.gm, "search", query="zebra")
        self.assertLess(
            text.index(self.handout_path(hide)), text.index(self.element_path(hall))
        )

    def test_search_matches_like_the_database(self):
        street = PlotElement.objects.create(plot=self.plot, name="Hauptstraße")
        spelled = PlotElement.objects.create(plot=self.plot, name="Nebenstrasse")
        text = self.as_user(self.gm, "search", query="STRASSE")
        self.assertIn(self.element_path(spelled), text)
        self.assertNotIn(self.element_path(street), text)
        text = self.as_user(self.gm, "search", query="straße")
        self.assertIn(self.element_path(street), text)
        self.assertNotIn(self.element_path(spelled), text)

    def test_a_gm_notes_match_finds_nothing_for_players(self):
        # The plot passes the database prefilter through the GM notes alone.
        text = self.as_user(self.player, "search", query="traitor")
        self.assertNotIn("/plots/", text)
        self.assertIn(
            self.element_path(self.chapter),
            self.as_user(self.gm, "search", query="traitor"),
        )

    def test_search_builds_no_context_for_plots_without_a_match(self):
        def search():
            with (
                mock.patch(
                    "apps.knowledge.kinds.plots.campaign_plot_context",
                    wraps=campaign_plot_context,
                ) as built,
                CaptureQueriesContext(connection) as queries,
            ):
                text = self.as_user(self.gm, "search", query="traitor")
            self.assertIn(self.element_path(self.chapter), text)
            self.assertEqual(
                [call.args[0] for call in built.call_args_list], [self.plot]
            )
            return len(queries)

        search()  # The first request also notes the token's use.
        before = search()
        for name in ("Third", "Fourth"):
            plot = create_plot(name, self.gm, create_campaign(name, self.gm))
            element = PlotElement.objects.create(plot=plot, name="Scene")
            element.handouts.add(Handout.objects.create(name="Map", description=""))
        self.assertEqual(search(), before)

    def test_search_respects_permissions(self):
        for query, path in (
            ("traitor", self.element_path(self.chapter)),
            ("Ambush", self.element_path(self.scene)),
            ("Secret letter", self.handout_path(self.letter)),
            ("fence", self.path(".md")),
        ):
            with self.subTest(query):
                self.assertIn(path, self.as_user(self.gm, "search", query=query))
                self.assertNotIn(path, self.as_user(self.player, "search", query=query))
        self.assertIn(
            self.handout_path(self.map),
            self.as_user(self.player, "search", query="vault map"),
        )
        self.assertNotIn(
            self.path(".md"), self.as_user(self.outsider, "search", query="Heist")
        )
        master = f"/plots/{self.master.pk}.md"
        self.assertNotIn(master, self.as_user(self.gm, "search", query="Master"))
        self.assertIn(master, self.as_user(self.staff, "search", query="Master"))
