from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import translation

from apps.plots.chronicle import Chronicle, chronicle_context, opening_paragraph
from apps.plots.models import HOLDING_ELEMENT_NAME, Handout, Plot
from apps.rules.models import Extension
from apps.worlds.models import World


class ChronicleNpcTests(TestCase):
    """The NPCs of a master plot, shown on its library page only."""

    @classmethod
    def setUpTestData(cls):
        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Lineage

        staff = User.objects.create_user("npc-staff", is_staff=True)
        extension = Extension.objects.create(
            name_de="NSC-Welt", identifier="npc-world", type="w"
        )
        epoch = Extension.objects.create(
            name_de="NSC-Zeit", identifier="npc-epoch", type="e"
        )
        cls.world = World.objects.create(
            is_core=True,
            name_de="NSC-Welt",
            brand_name_de="NSC",
            slug="nsc-welt",
            extension=extension,
            brand_logo="brand_logos/npc.png",
        )
        cls.master = Plot.objects.create(
            name="Das Gasthaus",
            player_abstract="",
            gm_description="",
            world_extension=extension,
            epoch_extension=epoch,
            created_by=staff,
        )
        other_plot = Plot.objects.create(
            name="Anderer Plot",
            player_abstract="",
            gm_description="",
            world_extension=extension,
            epoch_extension=epoch,
            created_by=staff,
        )
        chapter = cls.master.plotelement_set.create(name="Ankunft")
        scene = cls.master.plotelement_set.create(name="Der Wirt", parent=chapter)
        holding = cls.master.plotelement_set.create(
            name=HOLDING_ELEMENT_NAME, ordering=1
        )
        character = {
            "pronoun": Pronoun.objects.create(nominative_de="they", dative_de="them"),
            "lineage": Lineage.objects.create(name_de="Human"),
            "currency_map": CurrencyMap.objects.create(name="NPC coins"),
        }
        cls.innkeeper = Character.objects.create(
            name="Wirtin Hella",
            description="Freundlich und laut.",
            plot=cls.master,
            **character,
        )
        cls.innkeeper.characternote_set.create(subject="Ruf", text="Kennt jeden.")
        cls.innkeeper.characternote_set.create(
            subject="Für die Spielleitung", text="HELLA-GEHEIMNIS", is_private=True
        )
        cls.guard = Character.objects.create(
            name="Wache Bort", plot=cls.master, **character
        )
        hidden = Character.objects.create(
            name="VERSTECKTER-NSC", plot=cls.master, **character
        )
        stranger = Character.objects.create(
            name="FREMDER-NSC", plot=other_plot, **character
        )
        # Predefined characters: for everyone, never among the NPCs, even
        # while a part still links one.
        cls.pregen = Character.objects.create(
            name="Söldnerin Ada", plot=cls.master, is_pregen=True, **character
        )
        cls.pregen.characternote_set.create(text="Sucht ihren Bruder.")
        cls.pregen.characternote_set.create(text="ADA-GEHEIMNIS", is_private=True)
        Character.objects.create(
            name="FREMDE-VORGABE", plot=other_plot, is_pregen=True, **character
        )
        scene.npc.add(cls.innkeeper, cls.guard, stranger, cls.pregen)
        chapter.npc.add(cls.innkeeper)
        holding.npc.add(hidden)
        cls.handout = Handout.objects.create(name="Speisekarte", description="Brot.")
        scene.handouts.add(cls.handout)
        # Foes: a rules foe, the plot's own homebrew foe, another owner's
        # homebrew foe and one only the holding element holds.
        from apps.rules.models import Foe, FoeType

        foe_type = FoeType.objects.create(name_en="Beast")
        cls.wolf = Foe.objects.create(name_en="Wolf", type=foe_type)
        cls.own_foe = Foe.objects.create(
            name_en="Kellerratte",
            type=foe_type,
            is_homebrew=True,
            homebrew_plot=cls.master,
        )
        foreign = Foe.objects.create(
            name_en="FREMDER-GEGNER",
            type=foe_type,
            is_homebrew=True,
            homebrew_plot=other_plot,
        )
        held = Foe.objects.create(name_en="VERSTECKTER-GEGNER", type=foe_type)
        scene.foes.add(cls.wolf, cls.own_foe, foreign)
        holding.foes.add(held)

    def test_npcs_are_the_plots_own_linked_ones_with_notes_split(self):
        # The elements, the NPCs and their notes, without a query per NPC.
        with self.assertNumQueries(3):
            npcs = Chronicle(self.master).npcs

        # Left out: the NPC only the GM-only holding element holds, and the
        # NPC of another plot.
        self.assertEqual(npcs, [self.guard, self.innkeeper])
        innkeeper = npcs[1]
        self.assertEqual([n.text for n in innkeeper.public_notes], ["Kennt jeden."])
        self.assertEqual([n.text for n in innkeeper.gm_notes], ["HELLA-GEHEIMNIS"])

    def test_pregens_are_the_plots_free_ones_with_notes_split(self):
        # The predefined characters and their notes, in two queries.
        with self.assertNumQueries(2):
            pregens = Chronicle(self.master).pregens

        self.assertEqual(pregens, [self.pregen])
        self.assertEqual(
            (
                [n.text for n in pregens[0].public_notes],
                [n.text for n in pregens[0].gm_notes],
            ),
            (["Sucht ihren Bruder."], ["ADA-GEHEIMNIS"]),
        )

    def test_only_a_long_opening_gets_a_drop_cap(self):
        long_text = "Der Wirt [[hella|Hella]] *kennt* jeden Gast. " * 5
        for abstract, drop_cap in (
            ("Ein Mann ist tot.\n\nEin langer zweiter Absatz. " + long_text, False),
            (long_text + "\n\nKurz.", True),
            ("# Überschrift\n\n" + long_text, False),
            ("", False),
        ):
            with self.subTest(abstract=abstract[:20]):
                plot = Plot(player_abstract=abstract)
                self.assertEqual(Chronicle(plot).opening_drop_cap, drop_cap)
        # Wiki links count by their label, markup characters not at all.
        self.assertEqual(opening_paragraph("[[hella|Hella]] *lacht*."), "Hella lacht.")

    def test_the_foes_are_the_rules_ones_and_the_plots_own(self):
        # Never another owner's homebrew foe, nor one only the holding
        # element holds; sorted by name.
        with translation.override("en"):
            self.assertEqual(Chronicle(self.master).foes, [self.own_foe, self.wolf])

    def test_every_visitor_may_open_the_spoilers_on_both_pages(self):
        # One rule for the world's chronicle page and the library page
        # (``chronicle_context``): the GM content, NPCs included, is there for
        # anonymous visitors, players and staff alike, behind spoilers.
        from django.contrib.auth.models import AnonymousUser

        player = User.objects.create_user("npc-player")
        staff = User.objects.get(username="npc-staff")
        for user in (AnonymousUser(), player, staff):
            with self.subTest(user=user):
                context = chronicle_context(self.master, user, self.world)
                self.assertTrue(context["gm_view"])
                self.assertEqual(context["may_edit_plot"], user.is_staff)
                self.assertIn(
                    "HELLA-GEHEIMNIS",
                    [
                        note.text
                        for npc in context["chronicle"].npcs
                        for note in npc.gm_notes
                    ],
                )

    def test_a_pregen_links_its_sheet_for_who_may_open_it(self):
        # A published master's predefined characters are open to everyone who
        # sees the master; a private master's only to its editors.
        from django.contrib.auth.models import AnonymousUser

        player = User.objects.create_user("pregen-player")
        staff = User.objects.get(username="npc-staff")
        url = self.pregen.get_absolute_url()
        for is_homebrew, user, sheet_url in (
            (False, AnonymousUser(), url),
            (False, player, url),
            (True, player, None),
            (True, staff, url),
        ):
            with self.subTest(is_homebrew=is_homebrew, user=user):
                Plot.objects.filter(pk=self.master.pk).update(is_homebrew=is_homebrew)
                master = Plot.objects.get(pk=self.master.pk)
                context = chronicle_context(master, user, self.world)
                self.assertEqual(
                    [pregen.sheet_url for pregen in context["chronicle"].pregens],
                    [sheet_url],
                )
