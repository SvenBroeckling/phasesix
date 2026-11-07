from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.plots.chronicle import Chronicle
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
        scene.npc.add(cls.innkeeper, cls.guard, stranger)
        chapter.npc.add(cls.innkeeper)
        holding.npc.add(hidden)
        cls.handout = Handout.objects.create(name="Speisekarte", description="Brot.")
        scene.handouts.add(cls.handout)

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

    def test_npcs_are_shown_on_the_library_page_only(self):
        response = self.client.get(
            reverse("plots:library_plot", kwargs={"pk": self.master.pk})
        )
        self.assertTrue(response.context["gm_view"])
        self.assertContains(response, "Wirtin Hella")
        # The private note waits, collapsed, in the spoiler of the NPC card.
        self.assertRegex(
            response.content.decode(),
            r'(?s)<details class="chronicle-spoiler[^"]*"[^>]*>(?:(?!</details>).)*'
            r"HELLA-GEHEIMNIS",
        )
        self.assertNotContains(response, "<details open")

        response = self.client.get(
            reverse(
                "world:chronicle",
                kwargs={"world_slug": self.world.slug, "pk": self.master.pk},
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context.get("gm_view"))
        self.assertContains(response, "Speisekarte")
        for text in ("Wirtin Hella", "HELLA-GEHEIMNIS"):
            self.assertNotContains(response, text)
