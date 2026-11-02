import base64
import json
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.characters.models import Character, Pronoun
from apps.knowledge import docs
from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import (
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
    image_bytes,
)
from apps.plots.models import Handout, Location, PlotElement, PlotElementHandout
from apps.plots.npcs import create_quick_npc, default_lineage, default_pronoun
from apps.plots.visibility import campaign_plot_context
from apps.rules.models import Extension, Lineage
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
            is_core=True,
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

    # Images.

    def upload_tool(self, user, path, expect_error=False, **arguments):
        data = base64.b64encode(image_bytes()).decode()
        return self.as_user(
            user, "upload_image", expect_error, path=path, data=data, **arguments
        )

    def test_the_game_master_uploads_images(self):
        self.plot.image_focal_x = 10
        self.plot.save()
        text = self.upload_tool(
            self.gm,
            self.path(".md"),
            filename="Heist.png",
            copyright="Artist",
            copyright_url="https://example.com/artist",
        )
        self.plot.refresh_from_db()
        self.assertTrue(self.plot.image.name.startswith("plot_images/heist"))
        self.assertEqual(self.plot.image_focal_x, 50)
        self.assertEqual(self.plot.image_copyright, "Artist")
        self.assertEqual(self.plot.image_copyright_url, "https://example.com/artist")
        url = docs.image_url(self.plot.image)
        self.assertEqual(text, f"Saved image: {url} (document {self.path('.md')})")
        plot = self.as_user(self.gm, "read", path=self.path(".md"))
        self.assertIn(f'image: "{url}"', plot)
        self.assertIn('image_slots: ["main"]', plot)

        self.letter.image_focal_y = 10
        self.letter.save()
        response = self.upload(
            self.handout_path(self.letter),
            token=self.tokens[self.gm],
            filename="letter.png",
            copyright="Ignored",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.letter.refresh_from_db()
        self.assertTrue(self.letter.image.name.startswith("plot_handout_images/"))
        self.assertEqual(self.letter.image_focal_y, 50)
        self.assertEqual(
            response.json(),
            {
                "path": f"/llm{self.handout_path(self.letter)}",
                "image": docs.image_url(self.letter.image),
            },
        )

        location = Location.objects.create(name="Vault", description="Cold.")
        self.chapter.locations.add(location)
        path = self.path(f"/locations/{location.pk}.md")
        response = self.upload(
            path, token=self.tokens[self.gm], multipart=True, filename="vault.png"
        )
        self.assertEqual(response.status_code, 200, response.content)
        location.refresh_from_db()
        self.assertTrue(location.image.name.startswith("plot_location_images/vault"))
        text = self.as_user(self.gm, "read", path=path)
        self.assertIn(f'image: "{docs.image_url(location.image)}"', text)
        self.assertIn('image_slots: ["main"]', text)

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

    def test_the_intro_lists_the_new_fields_and_pronoun_ids(self):
        intro = self.as_user(self.gm, "read", path=self.path("/npcs/index.md"))
        for text in ("pronoun (an id:", f"{self.she.pk} (she", "size", "languages"):
            self.assertIn(text, intro)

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

    def test_omitted_details_keep_the_defaults(self):
        self.create()
        npc = Character.objects.get(name="Bram")
        self.assertEqual(npc.pronoun, default_pronoun())
        self.assertEqual(npc.lineage, default_lineage(self.plot))
        self.assertIsNone(npc.size)
        self.assertIsNone(npc.weight)
        self.assertFalse(npc.characterlanguage_set.exists())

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
        self.assertFalse(Character.objects.filter(name="Bram").exists())

    def test_players_may_not_create_npcs_with_details(self):
        self.as_user(
            self.player,
            "write",
            True,
            path=self.path("/npcs/"),
            fields={"name": "Bram", "languages": [self.common.pk]},
        )
        self.assertFalse(Character.objects.filter(name="Bram").exists())
