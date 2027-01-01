import base64
import json
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.characters.models import Character, Pronoun
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import (
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
    image_bytes,
)
from apps.plots.models import Handout, Plot, PlotElement, PlotElementHandout
from apps.plots.npcs import create_quick_npc, default_lineage, default_pronoun
from apps.plots.uploads import has_random_name
from apps.plots.visibility import campaign_plot_context
from apps.rules.models import Extension, Lineage, Template, TemplateCategory
from apps.worlds.models import Language, LanguageGroup, World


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
        cls.map = Handout.objects.create(
            plot=cls.chapter.plot, name="Vault map", description="Lines."
        )
        cls.letter = Handout.objects.create(
            plot=cls.chapter.plot, name="Secret letter", description="Ink."
        )
        cls.chapter.handouts.add(cls.map, through_defaults={"is_visible": True})
        cls.chapter.handouts.add(cls.letter)
        cls.npc = create_quick_npc(cls.plot, cls.gm, "Mira", element=cls.chapter)

        other = create_campaign("Other", cls.gm)
        other_plot = create_plot("Elsewhere", cls.gm, other)
        other_element = PlotElement.objects.create(plot=other_plot, name="Far")
        cls.foreign_handout = Handout.objects.create(
            plot=other_element.plot, name="Far note", description=""
        )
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
        self.as_user(self.outsider, "read", True, path=self.path(".md"))
        self.as_user(self.outsider, "read", True, path=self.path("/index.md"))

        # Players get no paths to NPC sheets they cannot open.
        self.chapter.plotelementnpc_set.update(is_visible=True)
        register = self.as_user(self.player, "read", path=self.path("/index.md"))
        self.assertIn("* Mira", register)
        self.assertNotIn(f"/characters/{self.npc.slug}.md", register)
        chapter = self.as_user(
            self.player, "read", path=self.element_path(self.chapter)
        )
        self.assertIn("npcs: []", chapter)
        npcs = self.as_user(self.player, "read", path=self.path("/npcs/index.md"))
        self.assertNotIn("/characters/", npcs)

    def test_a_private_world_is_named_only_to_those_who_may_see_it(self):
        world = World.objects.create(
            name_de="Geheimwelt",
            slug="secret",
            extension=self.master.world_extension,
            visibility=World.Visibility.PRIVATE,
        )
        path = f"/plots/{self.master.pk}.md"
        superuser = create_user("root", is_staff=True, is_superuser=True)
        self.tokens = self.tokens | {superuser: AccessToken.issue(superuser)}
        # Staff read every master plot, but not every world.
        for user, plot in ((self.staff, path), (self.gm, self.path(".md"))):
            text = self.as_user(user, "read", path=plot)
            self.assertNotIn("Geheimwelt", text)
            self.assertNotIn("/worlds/secret", text)
        for slug, named in (("secret", "/worlds/secret.md"), (None, "Geheimwelt")):
            World.objects.filter(pk=world.pk).update(slug=slug)
            self.assertIn(named, self.as_user(superuser, "read", path=path))

    def test_a_plots_scope_is_written_range_checked_and_read(self):
        path = f"/plots/{self.master.pk}.md"
        self.as_user(
            self.staff,
            "write",
            path=path,
            fields={
                "complexity": 2,
                "sessions_min": 3,
                "sessions_max": 5,
                "starting_template_points": 15,
            },
        )
        text = self.as_user(self.staff, "read", path=path)
        for line in (
            "complexity: 2",
            "sessions_min: 3",
            "sessions_max: 5",
            "starting_template_points: 15",
        ):
            self.assertIn(line, text)

        # A single count is a range from and to it; null clears.
        self.as_user(
            self.staff,
            "write",
            path=path,
            fields={"sessions_min": 4, "sessions_max": None},
        )
        self.master.refresh_from_db()
        self.assertEqual((self.master.sessions_min, self.master.sessions_max), (4, 4))
        self.as_user(
            self.staff,
            "write",
            path=path,
            fields={"complexity": None, "sessions_min": None, "sessions_max": None},
        )
        self.master.refresh_from_db()
        self.assertIsNone(self.master.complexity)
        self.assertNotIn("complexity:", self.as_user(self.staff, "read", path=path))

        for fields, name in (
            ({"complexity": 4}, "complexity"),
            ({"complexity": 0}, "complexity"),
            ({"complexity": True}, "complexity"),
            ({"sessions_min": 0, "sessions_max": 2}, "sessions_min"),
            ({"sessions_min": 1, "sessions_max": 100}, "sessions_max"),
            ({"sessions_min": 5, "sessions_max": 3}, "sessions_max"),
            ({"sessions_max": 3}, "sessions_min"),
            ({"starting_template_points": -1}, "starting_template_points"),
            ({"starting_template_points": 1001}, "starting_template_points"),
        ):
            with self.subTest(fields=fields):
                error = self.as_user(
                    self.staff, "write", True, path=path, fields=fields
                )
                self.assertIn(name, error)
                # A number field is cleared with null, never "".
                self.assertNotIn('""', error)
        # As the choice check says it, whichever check comes first.
        from django.core.exceptions import ValidationError

        from apps.knowledge.docs import check_choice

        with self.assertRaisesMessage(
            ValidationError, "complexity: must be one of 1, 2, 3, or null"
        ):
            check_choice("complexity", Plot._meta.get_field("complexity"), 4)
        self.master.refresh_from_db()
        self.assertEqual(
            (
                self.master.complexity,
                self.master.sessions_min,
                self.master.sessions_max,
            ),
            (None, None, None),
        )

    def test_further_epochs_are_written_by_the_plots_editors_and_link_their_foes(
        self,
    ):
        Extension.objects.create(name_en="Antiquity", identifier="ancient", type="e")
        retired = Extension.objects.create(
            name_en="Retired", identifier="retired", type="e", is_active=False
        )
        Extension.objects.create(
            name_en="Gone", identifier="gone", type="e", is_active=False
        )
        own = self.plot.epoch_extension.identifier
        path = self.path(".md")
        fields = self.as_user(self.gm, "read", path=path)
        self.assertIn('"epoch_extensions":', fields)

        # The own epoch is left out.
        self.as_user(
            self.gm, "write", path=path, fields={"epoch_extensions": ["ancient", own]}
        )
        self.assertEqual(
            [e.identifier for e in self.plot.epoch_extensions.all()], ["ancient"]
        )
        text = self.as_user(self.gm, "read", path=path, lang="en")
        self.assertIn('epoch_extensions: ["ancient"]', text)
        self.assertIn(f'epoch: "{own}"', text)
        self.assertIn(
            "* [Antiquity](/extensions/ancient/foes/index.md) - `ancient`", text
        )
        # Players do not learn where the plot travels.
        text = self.as_user(self.player, "read", path=path, lang="en")
        self.assertNotIn("epoch_extensions", text)
        self.assertNotIn("## Further epochs", text)

        # Refused without saving anything, the name in the same write neither.
        world = self.plot.world_extension.identifier
        for value, message in (
            (["retired"], "'retired' is no epoch a plot may visit"),
            ([world], f"'{world}' is no epoch a plot may visit"),
            (["nowhere"], "'nowhere' is no epoch"),
            ("ancient", "expected a list of epoch identifiers"),
        ):
            with self.subTest(value=value):
                error = self.as_user(
                    self.gm,
                    "write",
                    True,
                    path=path,
                    fields={"name": "Changed", "epoch_extensions": value},
                )
                self.assertIn(message, error)
        self.as_user(
            self.player, "write", True, path=path, fields={"epoch_extensions": []}
        )
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.name, "Heist")
        self.assertEqual(self.plot.epoch_extensions.count(), 1)

        # A further epoch retired since stays when written back, unlinked for
        # who cannot open its list; a new retired one is still refused.
        self.plot.epoch_extensions.add(retired)
        text = self.as_user(self.gm, "read", path=path, lang="en")
        self.assertIn("* Retired - `retired`", text)
        self.as_user(
            self.gm,
            "write",
            path=path,
            fields={"epoch_extensions": ["ancient", "retired"]},
        )
        self.assertEqual(self.plot.epoch_extensions.count(), 2)
        error = self.as_user(
            self.gm,
            "write",
            True,
            path=path,
            fields={"epoch_extensions": ["ancient", "retired", "gone"]},
        )
        self.assertIn("'gone' is no epoch a plot may visit", error)
        self.assertEqual(self.plot.epoch_extensions.count(), 2)

        self.as_user(self.gm, "write", path=path, fields={"epoch_extensions": []})
        self.assertFalse(self.plot.epoch_extensions.exists())
        self.assertNotIn(
            "## Further epochs", self.as_user(self.gm, "read", path=path, lang="en")
        )
        # A master's by staff.
        master = f"/plots/{self.master.pk}.md"
        self.as_user(
            self.gm, "write", True, path=master, fields={"epoch_extensions": []}
        )
        self.as_user(
            self.staff, "write", path=master, fields={"epoch_extensions": ["ancient"]}
        )
        self.assertEqual(self.master.epoch_extensions.get().identifier, "ancient")

    def test_staff_place_masters_in_their_worlds_play_order(self):
        from apps.plots.chronicle import world_chronicles
        from apps.plots.models import Plot
        from apps.worlds.models import World

        campaign = self.plot.campaign
        second = create_plot("Second heist", self.staff, extensions_from=campaign)
        third = create_plot("Third heist", self.staff, extensions_from=campaign)
        # Another world's order stays as it is.
        foreign = create_plot(
            "Far heist", self.staff, extensions_from=create_campaign("Far", self.gm)
        )
        Plot.objects.filter(pk=foreign.pk).update(play_order=1)

        def place(plot, value):
            self.as_user(
                self.staff,
                "write",
                path=f"/plots/{plot.pk}.md",
                fields={"play_order": value},
            )

        def places():
            return {
                plot.name: Plot.objects.get(pk=plot.pk).play_order
                for plot in (self.master, second, third)
            }

        path = f"/plots/{self.master.pk}.md"
        text = self.as_user(self.staff, "read", path=path)
        self.assertNotIn("\nplay_order:", text)
        self.assertIn('"play_order": "Place of this master plot', text)
        self.assertIn("makes it optional, in free order", text)
        world = World.objects.create(
            is_core=True,
            name_de="Saga",
            brand_name_de="Saga",
            slug="saga-world",
            extension=campaign.world_extension,
        )
        # Without an order nothing is in free order yet.
        masters = self.as_user(self.staff, "read", path="/worlds/saga-world.md").split(
            "## Master plots", 1
        )[1]
        self.assertIn("None of them has a place in a play order yet.", masters)
        self.assertIn("Third heist](/plots/", masters)
        self.assertNotIn("free order (optional)", masters)

        place(self.master, 1)
        self.assertIn("\nplay_order: 1\n", self.as_user(self.staff, "read", path=path))
        # A place past the last one appends the plot, an earlier one inserts it.
        place(second, 5)
        place(third, 1)
        self.assertEqual(
            places(), {"Third heist": 1, "Master heist": 2, "Second heist": 3}
        )
        # The world page follows the order.
        self.assertEqual(
            [plot.name for plot in world_chronicles(world, self.staff)],
            ["Third heist", "Master heist", "Second heist"],
        )
        # Staff read the order on the world document; others don't get the list.
        text = self.as_user(self.staff, "read", path="/worlds/saga-world.md")
        masters = text.split("## Master plots", 1)[1]
        self.assertLess(masters.index("Third heist"), masters.index("Master heist"))
        self.assertLess(masters.index("Master heist"), masters.index("Second heist"))
        self.assertIn("place 1 in the play order", masters)
        self.assertNotIn(
            "## Master plots",
            self.as_user(self.outsider, "read", path="/worlds/saga-world.md"),
        )
        # Null takes the plot out; the others close the gap.
        place(self.master, None)
        self.assertEqual(
            places(), {"Third heist": 1, "Master heist": None, "Second heist": 2}
        )
        self.assertNotIn("\nplay_order:", self.as_user(self.staff, "read", path=path))
        # In a world with an order, a master without a place is in free order.
        masters = self.as_user(self.staff, "read", path="/worlds/saga-world.md").split(
            "## Master plots", 1
        )[1]
        self.assertIn("the ones in free order are optional", masters)
        self.assertIn("Master heist](/plots/", masters)
        self.assertIn(") - free order (optional)", masters)
        self.assertLess(masters.index("Second heist"), masters.index("Master heist"))
        self.assertEqual(Plot.objects.get(pk=foreign.pk).play_order, 1)

        for value in (0, -1, 40000, "1", True, 1.5):
            with self.subTest(value=value):
                error = self.as_user(
                    self.staff, "write", True, path=path, fields={"play_order": value}
                )
                self.assertIn("play_order", error)
        self.assertEqual(
            places(), {"Third heist": 1, "Master heist": None, "Second heist": 2}
        )

    def test_only_staff_place_master_plots(self):
        # A campaign plot has no place, not even for its game master.
        text = self.as_user(self.gm, "read", path=self.path(".md"))
        self.assertNotIn("play_order", text)
        error = self.as_user(
            self.gm, "write", True, path=self.path(".md"), fields={"play_order": 1}
        )
        self.assertIn("unknown field 'play_order'", error)
        # Others may not change a master at all.
        for user in (self.gm, self.outsider):
            with self.subTest(user=user.username):
                self.as_user(
                    user,
                    "write",
                    True,
                    path=f"/plots/{self.master.pk}.md",
                    fields={"play_order": 1},
                )
        self.master.refresh_from_db()
        self.assertIsNone(self.master.play_order)

    def test_generic_world_masters_have_no_place(self):
        from apps.knowledge.prompts import plot_prompt
        from apps.worlds.models import World

        # The desk's menu leaves the generic world out, so does MCP.
        World.objects.create(
            name_de="Generic",
            slug="generic",
            extension=self.master.world_extension,
            is_default=True,
        )
        path = f"/plots/{self.master.pk}.md"
        self.assertNotIn('"play_order"', self.as_user(self.staff, "read", path=path))
        error = self.as_user(
            self.staff, "write", True, path=path, fields={"play_order": 1}
        )
        self.assertIn("unknown field 'play_order'", error)
        self.master.refresh_from_db()
        self.assertIsNone(self.master.play_order)
        self.assertNotIn(
            "play_order for its suggested place", plot_prompt(self.master, self.staff)
        )

    def test_creating_an_element_starts_hidden_and_can_be_reparented(self):
        for path in (self.element_path(self.chapter), self.path("/elements/")):
            self.as_user(self.player, "write", True, path=path, fields={"name": "X"})
        self.chapter.refresh_from_db()
        self.assertEqual(self.chapter.name, "The vault")
        self.assertFalse(PlotElement.objects.filter(name="X").exists())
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
        # The unlinked letter stays on the plot, in no scene.
        self.assertIn(self.letter, self.plot.unassigned_handouts())

        # NPCs linked through the web UI can be written back.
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
        self.assertEqual(set(self.scene.npc.all()), {self.npc, own})

    def test_creating_a_handout_without_an_element_leaves_it_unassigned(self):
        text = self.as_user(
            self.gm,
            "write",
            path=self.path("/handouts/"),
            fields={"name": "Ledger", "description": "Debts."},
        )
        handout = Handout.objects.get(name="Ledger")
        self.assertEqual(text, f"Saved {self.handout_path(handout)}")
        self.assertEqual(handout.plot, self.plot)
        self.assertFalse(handout.plotelement_set.exists())
        # The game master finds it in the plot document and the index.
        concept = self.as_user(self.gm, "read", path=self.path(".md"))
        self.assertIn("## Not in any scene", concept)
        self.assertIn(f"[Ledger]({self.handout_path(handout)})", concept)
        index = self.as_user(self.gm, "read", path=self.path("/index.md"))
        self.assertIn("not in any scene", index)

        # With an element it is linked there, hidden.
        self.as_user(
            self.gm,
            "write",
            path=self.path("/handouts/"),
            fields={
                "name": "Map",
                "description": "Lines.",
                "element": self.element_path(self.chapter),
            },
        )
        link = PlotElementHandout.objects.get(handout__name="Map")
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

    def test_predefined_characters_are_created_listed_and_switched(self):
        pregens_path = self.path("/pregens/index.md")
        # Created in their list or in the NPC list with pregen; no element
        # links them, and the NPC list leaves them out.
        self.as_user(self.gm, "write", path=pregens_path, fields={"name": "Ada"})
        self.as_user(
            self.gm,
            "write",
            path=self.path("/npcs/"),
            fields={"name": "Bo", "pregen": True},
        )
        error = self.as_user(
            self.gm,
            "write",
            True,
            path=self.path("/npcs/"),
            fields={
                "name": "Cy",
                "pregen": True,
                "element": self.element_path(self.scene),
            },
        )
        self.assertIn("no element links a predefined character", error)
        ada, bo = Character.objects.filter(name__in=["Ada", "Bo"]).order_by("name")
        self.assertEqual(list(self.plot.pregens().order_by("name")), [ada, bo])
        self.assertFalse(ada.plotelement_set.exists() or bo.plotelement_set.exists())
        pregens = self.as_user(self.gm, "read", path=pregens_path)
        self.assertIn(f"/characters/{ada.slug}.md", pregens)
        npcs = self.as_user(self.gm, "read", path=self.path("/npcs/index.md"))
        self.assertNotIn("Ada", npcs)
        register = self.as_user(self.gm, "read", path=self.path("/index.md"))
        self.assertIn(
            f"[Ada](/characters/{ada.slug}.md) - Human predefined character", register
        )
        characters = self.as_user(self.gm, "read", path="/characters/index.md")
        self.assertIn("Human predefined character in Saga", characters)

        # A plot NPC becomes one and back through its character document,
        # for who may edit the plot.
        mira = f"/characters/{self.npc.slug}.md"
        self.assertIn('"is_pregen"', self.as_user(self.gm, "read", path=mira))
        self.as_user(self.player, "write", True, path=mira, fields={"is_pregen": True})
        self.as_user(self.gm, "write", path=mira, fields={"is_pregen": True})
        self.npc.refresh_from_db()
        self.assertTrue(self.npc.is_unclaimed_pregen)
        self.assertFalse(self.npc.plotelement_set.exists())
        self.as_user(self.gm, "write", path=mira, fields={"is_pregen": False})
        self.npc.refresh_from_db()
        self.assertTrue(self.npc.is_plot_npc)

        # Player characters and taken predefined characters are refused.
        pc = self.plot.campaign.character_set.get()
        Character.objects.filter(pk=bo.pk).update(
            campaign=self.plot.campaign, plot=None, created_by=self.player
        )
        for character, message in (
            (pc, "this is a player character"),
            (bo, "a player took this predefined character"),
        ):
            with self.subTest(character=character.name):
                error = self.as_user(
                    self.gm,
                    "write",
                    True,
                    path=f"/characters/{character.slug}.md",
                    fields={"is_pregen": True},
                )
                self.assertIn(message, error)

        # Whether players may also create their own: on the plot and the
        # campaign; the campaign lists the free predefined characters.
        self.as_user(
            self.gm,
            "write",
            path=self.path(".md"),
            fields={"custom_characters_allowed": False},
        )
        campaign_path = f"/campaigns/{self.plot.campaign.slug}.md"
        self.as_user(
            self.gm,
            "write",
            path=campaign_path,
            fields={"custom_characters_allowed": False},
        )
        self.plot.refresh_from_db()
        self.plot.campaign.refresh_from_db()
        self.assertFalse(self.plot.custom_characters_allowed)
        self.assertFalse(self.plot.campaign.custom_characters_allowed)
        self.assertIn(
            "Players may not create a character of their own.",
            self.as_user(self.gm, "read", path=pregens_path),
        )
        campaign = self.as_user(self.player, "read", path=campaign_path)
        self.assertIn("custom_characters_allowed: false", campaign)
        self.assertIn("## Predefined characters", campaign)
        self.assertIn("* [Ada](/characters/ada.md)", campaign)
        self.assertNotIn("Bo", campaign.split("## Predefined characters")[1])
        self.as_user(
            self.player,
            "write",
            True,
            path=campaign_path,
            fields={"custom_characters_allowed": True},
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

        # Name matches come before text matches.
        hall = PlotElement.objects.create(
            plot=self.plot, name="Hall", gm_notes="A zebra hide hangs here."
        )
        hide = Handout.objects.create(
            plot=self.chapter.plot, name="Zebra hide", description=""
        )
        self.chapter.handouts.add(hide)
        text = self.as_user(self.gm, "search", query="zebra")
        self.assertLess(
            text.index(self.handout_path(hide)), text.index(self.element_path(hall))
        )

        # Matching is case-insensitive like the database's, so "ß" is not "ss".
        street = PlotElement.objects.create(plot=self.plot, name="Hauptstraße")
        spelled = PlotElement.objects.create(plot=self.plot, name="Nebenstrasse")
        text = self.as_user(self.gm, "search", query="STRASSE")
        self.assertIn(self.element_path(spelled), text)
        self.assertNotIn(self.element_path(street), text)
        text = self.as_user(self.gm, "search", query="straße")
        self.assertIn(self.element_path(street), text)
        self.assertNotIn(self.element_path(spelled), text)

        # Plots without a match get no visibility context built.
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

        before = search()
        for name in ("Third", "Fourth"):
            plot = create_plot(name, self.gm, create_campaign(name, self.gm))
            element = PlotElement.objects.create(plot=plot, name="Scene")
            element.handouts.add(
                Handout.objects.create(plot=element.plot, name="Map", description="")
            )
        self.assertEqual(search(), before)

    # Images.

    def upload_tool(self, user, path, expect_error=False, **arguments):
        data = base64.b64encode(image_bytes()).decode()
        return self.as_user(
            user, "upload_image", expect_error, path=path, data=data, **arguments
        )

    def test_players_see_images_but_never_upload(self):
        for item in (self.plot, self.map, self.letter):
            item.image = "plot_images/old.png"
            item.save()
        for path in (self.path(".md"), self.handout_path(self.map)):
            with self.subTest(path=path):
                text = self.as_user(self.player, "read", path=path)
                self.assertIn('image: "http', text)
                self.assertNotIn("image_slots", text)
                text = self.upload_tool(self.player, path, expect_error=True)
                self.assertEqual(text, "Only the game master may change this plot.")
                response = self.upload(path, token=self.tokens[self.player])
                self.assertEqual(response.status_code, 403)
        hidden = self.handout_path(self.letter)
        self.upload_tool(self.player, hidden, expect_error=True)
        self.assertEqual(
            self.upload(hidden, token=self.tokens[self.player]).status_code, 404
        )
        response = self.upload(self.path(".md"), token=self.tokens[self.outsider])
        self.assertEqual(response.status_code, 403)
        self.plot.refresh_from_db()
        self.map.refresh_from_db()
        self.letter.refresh_from_db()
        for item in (self.plot, self.map, self.letter):
            self.assertEqual(item.image.name, "plot_images/old.png")

    def test_material_of_other_plots_and_master_plots_cannot_be_uploaded_to(self):
        master = f"/plots/{self.master.pk}.md"
        self.as_user(self.gm, "read", True, path=master)
        self.assertIn("is_master: true", self.as_user(self.staff, "read", path=master))
        foreign = self.handout_path(self.foreign_handout)
        self.assertEqual(
            self.upload(foreign, token=self.tokens[self.gm]).status_code, 404
        )
        master = f"/plots/{self.master.pk}.md"
        self.assertEqual(
            self.upload(master, token=self.tokens[self.gm]).status_code, 403
        )
        response = self.upload(master, token=self.tokens[self.staff])
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn(
            "image_slots", self.as_user(self.player, "read", path=self.path(".md"))
        )

    def test_uploaded_images_get_a_random_name(self):
        path = self.handout_path(self.letter)
        names = set()
        self.upload_tool(self.gm, path, filename="secret.png")
        self.letter.refresh_from_db()
        names.add(self.letter.image.name)
        response = self.upload(
            path, token=self.tokens[self.gm], multipart=True, filename="secret.png"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.letter.refresh_from_db()
        names.add(self.letter.image.name)
        self.assertEqual(len(names), 2)
        for name in names:
            self.assertTrue(name.startswith("plot_handout_images/"))
            self.assertTrue(has_random_name(name), name)

    def test_an_unknown_slot_names_the_valid_ones(self):
        for path in (self.path(".md"), self.handout_path(self.letter)):
            with self.subTest(path=path):
                text = self.upload_tool(self.gm, path, True, slot="backdrop")
                self.assertEqual(
                    text, "Unknown image slot 'backdrop'; image_slots: main."
                )
                response = self.upload(
                    path, token=self.tokens[self.gm], slot="additional"
                )
                self.assertEqual(response.status_code, 400)
        self.plot.refresh_from_db()
        self.assertFalse(self.plot.image)


class QuickNpcDetailsTest(KnowledgeTestCase):
    """NPCs created with pronoun, size, weight and languages."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.gm = create_user("gm")
        cls.player = create_user("player")
        cls.tokens = {user: AccessToken.issue(user) for user in (cls.gm, cls.player)}
        cls.plot = create_plot(
            "Heist", cls.gm, create_campaign("Saga", cls.gm, players=[cls.player])
        )
        cls.she = Pronoun.objects.create(
            nominative_en="she",
            dative_en="her",
            possessive_en="her",
            copula_verb_en="is",
        )
        group = LanguageGroup.objects.create(name_en="Common tongues")
        world = cls.plot.world_extension
        cls.common = cls.language("Common", group, world)
        cls.elvish = cls.language("Elvish", group, world)
        cls.foreign = cls.language(
            "Martian",
            group,
            Extension.objects.create(name_de="Mars", identifier="mars", type="w"),
        )

    @classmethod
    def language(cls, name, group, extension):
        language = Language.objects.create(
            name_de=name,
            name_en=name,
            country_name_de=name,
            amount_of_people_speaking=1,
            group=group,
        )
        language.extensions.add(extension)
        return language

    as_user = PlotDocsTest.as_user
    path = PlotDocsTest.path

    def create(self, expect_error=False, **fields):
        return self.as_user(
            self.gm,
            "write",
            expect_error,
            path=self.path("/npcs/"),
            fields={"name": "Bram", **fields},
        )

    def test_creating_an_npc_with_all_details(self):
        self.create(
            pronoun=self.she.pk,
            size=172,
            weight=64,
            languages=[self.elvish.pk, "common", self.elvish.pk],
        )
        npc = Character.objects.get(name="Bram")
        self.assertEqual((npc.pronoun, npc.size, npc.weight), (self.she, 172, 64))
        self.assertEqual(
            set(npc.characterlanguage_set.values_list("language", flat=True)),
            {self.common.pk, self.elvish.pk},
        )
        text = self.as_user(self.gm, "read", path=f"/characters/{npc.slug}.md")
        self.assertIn('pronoun: "she', text)
        self.assertIn("size: 172", text)
        self.assertIn("weight: 64", text)

    def test_an_npc_may_have_an_npc_only_lineage(self):
        lizard = Lineage.objects.create(
            name_de="Lizard Folk", name_en="Lizard Folk", npc_only=True
        )
        lizard.extensions.add(self.plot.world_extension)

        intro = self.as_user(self.gm, "read", path=self.path("/npcs/index.md"))
        self.assertIn(f"{lizard.pk} (Lizard Folk, NPC only)", intro)
        self.create(lineage=lizard.pk)

        self.assertEqual(Character.objects.get(name="Bram").lineage, lizard)

    def test_a_lineage_with_several_variants_needs_a_choice(self):
        category = TemplateCategory.objects.create(name_en="Models")
        lineage = Lineage.objects.create(name_de="Android", name_en="Android")
        lineage.extensions.add(self.plot.world_extension)
        ghost, cook, guard = (
            Template.objects.create(
                name_de=name,
                name_en=name,
                category=category,
                variant_of=lineage,
                npc_only=name == "Guard",
            )
            for name in ("House spirit", "Cook", "Guard")
        )
        stray = Template.objects.create(name_en="Stray", category=category)
        pregens = self.path("/pregens/index.md")
        players = f"{ghost.pk} (House spirit), {cook.pk} (Cook)"
        intro = self.as_user(self.gm, "read", path=self.path("/npcs/index.md"))
        self.assertIn(
            f"{lineage.pk} (Android): {players}, {guard.pk} (Guard, NPC only)", intro
        )
        self.assertIn(
            f"{lineage.pk} (Android): {players}.",
            self.as_user(self.gm, "read", path=pregens),
        )

        self.assertIn(
            "variant: required, as the lineage Android has several",
            self.create(True, lineage=lineage.pk),
        )
        for value in (stray.pk, "Stray", True, 0):
            with self.subTest(value=value):
                text = self.create(True, lineage=lineage.pk, variant=value)
                self.assertIn(f"variant: no choice '{value}'", text)
                self.assertIn(players, text)
        self.assertIn(
            "variant: no choice",
            self.create(True, lineage=lineage.pk, variant=guard.pk, pregen=True),
        )
        self.assertFalse(Character.objects.filter(name="Bram").exists())
        self.create(lineage=lineage.pk, variant="guard")
        self.assertEqual(Character.objects.get(name="Bram").variant, guard)
        self.as_user(
            self.gm,
            "write",
            path=pregens,
            fields={"name": "Ada", "lineage": lineage.pk, "variant": cook.pk},
        )
        self.assertEqual(Character.objects.get(name="Ada").variant, cook)

    def test_invalid_details_create_nothing(self):
        for fields, message in (
            ({"pronoun": 0}, "pronoun: no id 0; use an id from"),
            ({"pronoun": "she"}, "pronoun: expected an integer id"),
            ({"lineage": 0}, "lineage: no id 0; use an id from"),
            ({"size": 0}, "size: must be from 1 to 1000"),
            ({"weight": 10001}, "weight: must be from 1 to 10000"),
            ({"size": "tall"}, "size: expected an integer"),
            ({"languages": "Common"}, "languages: expected a list"),
            ({"languages": [self.foreign.pk]}, f"no language {self.foreign.pk}"),
            ({"languages": ["Klingon"]}, f"choices: {self.common.pk} (Common)"),
            ({"species": "elf"}, "unknown field 'species'"),
        ):
            with self.subTest(fields=fields):
                text = self.create(True, **{"languages": [self.common.pk], **fields})
                self.assertIn(message, text)
        self.as_user(
            self.player,
            "write",
            True,
            path=self.path("/npcs/"),
            fields={"name": "Bram", "languages": [self.common.pk]},
        )
        self.assertFalse(Character.objects.filter(name="Bram").exists())

        # Omitted details keep the defaults.
        self.create()
        npc = Character.objects.get(name="Bram")
        self.assertEqual(npc.pronoun, default_pronoun())
        self.assertEqual(npc.lineage, default_lineage(self.plot))
        self.assertIsNone(npc.size)
        self.assertFalse(npc.characterlanguage_set.exists())
