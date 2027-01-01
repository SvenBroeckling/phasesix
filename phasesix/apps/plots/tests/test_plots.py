import re
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import Resolver404, resolve, reverse
from django.utils import translation
from django.utils.translation import gettext

from apps.plots.models import Handout, Location, Plot, PlotElement
from apps.plots.openai import PlotOpenAIService


def active_picker_tab(response):
    """Which tab a picker sidebar opens on: "choose" or "create" (None without tabs)."""
    match = re.search(
        r'class="nav-link active"\s+id="picker-[\w-]+-(choose|create)-tab"',
        response.content.decode(),
    )
    return match and match.group(1)


class PlotElementVisibilityTests(SimpleTestCase):
    def test_parts_and_links_default_to_hidden(self):
        from apps.plots.models import PLOT_ELEMENT_LINKS

        self.assertFalse(PlotElement._meta.get_field("is_visible").default)
        for relation, through in PLOT_ELEMENT_LINKS.values():
            with self.subTest(relation=relation):
                self.assertFalse(through._meta.get_field("is_visible").default)
                self.assertIs(
                    PlotElement._meta.get_field(relation).remote_field.through,
                    through,
                )

    def test_the_section_flags_are_gone(self):
        names = {field.name for field in PlotElement._meta.get_fields()}
        for name in (
            "player_summary_visibility",
            "gm_notes_visibility",
            "npc_visibility",
            "handouts_visibility",
            "foes_visibility",
            "locations_visibility",
        ):
            self.assertNotIn(name, names)

    def test_visibility_control_urls_resolve(self):
        self.assertEqual(
            reverse(
                "plots:plot_element_visibility", kwargs={"pk": 1, "action": "toggle"}
            ),
            "/plots/plot_element/1/visibility/toggle",
        )
        self.assertEqual(
            reverse(
                "plots:plot_element_link_visibility",
                kwargs={"pk": 1, "kind": "npc", "object_pk": 2},
            ),
            "/plots/plot_element/1/link/npc/2/visibility",
        )
        self.assertEqual(
            reverse(
                "plots:remove_plot_element_link",
                kwargs={"pk": 1, "kind": "foe", "object_pk": 2},
            ),
            "/plots/plot_element/1/link/foe/2/remove",
        )

    def test_dedicated_plot_editor_routes_are_unavailable(self):
        with self.assertRaises(Resolver404):
            resolve("/plots/")
        with self.assertRaises(Resolver404):
            resolve("/plots/1/editor")


# Create your tests here.


class PlotFormLabelTests(SimpleTestCase):
    """Labels are translated when a form is shown, not frozen when it is imported."""

    def test_form_labels_follow_the_active_language(self):
        from apps.plots.forms import MasterPlotForm, PlotFromDescriptionForm

        def labels():
            form = PlotFromDescriptionForm()
            return (
                str(form.fields["description"].label),
                str(form.fields["language"].label),
                [str(label) for _value, label in form.fields["language"].choices],
            )

        with translation.override("en"):
            self.assertEqual(
                labels(), ("Plot description", "Language", ["English", "German"])
            )
        with translation.override("de"):
            self.assertEqual(
                labels(),
                ("Abenteuerbeschreibung", "Sprache", ["Englisch", "Deutsch"]),
            )
        with translation.override("en"):
            master = MasterPlotForm(has_table=True)
            self.assertEqual(
                str(master.fields["with_table"].label), "Also master the table"
            )


class PlotContentTests(TestCase):
    """``Plot.content_for`` lists what the viewer may see, once per object."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Foe, FoeType, Lineage

        cls.game_master = User.objects.create_user("content-gm")
        cls.player = User.objects.create_user("content-player")
        cls.visitor = User.objects.create_user("content-visitor")
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        cls.campaign = Campaign.objects.create(
            name="Content campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")
        lineage = Lineage.objects.create(name_de="Human")
        cls.pc = Character.objects.create(
            name="Player character",
            slug="content-player-character",
            pronoun=pronoun,
            lineage=lineage,
            currency_map=currency,
            created_by=cls.player,
            campaign=cls.campaign,
        )
        cls.plot = Plot.objects.create(
            name="Plot",
            epoch_extension=epoch,
            world_extension=world,
            created_by=cls.game_master,
            campaign=cls.campaign,
        )
        cls.npc = Character.objects.create(
            name="Innkeeper",
            slug="content-innkeeper",
            pronoun=pronoun,
            lineage=lineage,
            currency_map=currency,
            created_by=cls.game_master,
            plot=cls.plot,
        )
        cls.foe = Foe.objects.create(
            name_en="Wolf",
            name_de="Wolf",
            type=FoeType.objects.create(name_en="Beasts"),
        )
        cls.location = Location.objects.create(
            plot=cls.plot, name="Cellar", description="Damp"
        )
        cls.handout = Handout.objects.create(
            plot=cls.plot, name="Letter", description="Sealed"
        )

        cls.act_one = PlotElement.objects.create(plot=cls.plot, name="Act one")
        shown = {"is_visible": True}
        cls.act_one.npc.add(cls.npc, through_defaults=shown)
        cls.act_one.foes.add(cls.foe, through_defaults=shown)
        cls.act_one.locations.add(cls.location)
        cls.act_one.handouts.add(cls.handout, through_defaults=shown)
        cls.act_two = PlotElement.objects.create(
            plot=cls.plot, parent=cls.act_one, name="Act two"
        )
        cls.act_two.npc.add(cls.npc)
        cls.act_two.handouts.add(cls.handout)

    def content(self, user):
        return self.plot.content_for(self.campaign, user)

    def test_content_for_lists_what_each_viewer_may_see(self):
        from django.contrib.auth.models import AnonymousUser
        from django.db.models import OuterRef

        from apps.campaigns.models import Campaign
        from apps.plots.models import PLOT_ELEMENT_LINKS
        from apps.plots.visibility import (
            PlotContent,
            campaign_plot_context,
            players_see_campaign_plot,
        )

        content = self.content(self.game_master)

        self.assertEqual(content.npcs, [self.npc])
        self.assertEqual(
            content.npcs[0].element_ids, sorted([self.act_one.id, self.act_two.id])
        )
        self.assertTrue(content.npcs[0].is_visible)
        self.assertEqual(content.foes, [self.foe])
        self.assertTrue(content.foes[0].is_visible)
        self.assertEqual(content.locations, [self.location])
        self.assertFalse(content.locations[0].is_visible)
        self.assertEqual(content.handouts, [self.handout])
        self.assertEqual(content.pcs, [self.pc])

        # Players and outsiders see the visible links only.
        for user in (self.player, AnonymousUser(), self.visitor):
            with self.subTest(user=user):
                content = self.content(user)

                self.assertEqual(content.npcs, [self.npc])
                self.assertEqual(content.npcs[0].element_ids, [self.act_one.id])
                self.assertEqual(content.foes, [self.foe])
                self.assertEqual(content.locations, [])
                self.assertEqual(content.handouts[0].element_ids, [self.act_one.id])
                self.assertEqual(content.pcs, [self.pc])
        # The player preview sees what players see.
        content = PlotContent(
            self.plot, self.campaign, self.game_master, as_player=True
        )
        self.assertEqual(content.locations, [])
        self.assertEqual(content.npcs[0].element_ids, [self.act_one.id])
        # The queryset follows the link visibility.
        self.assertEqual(
            list(self.content(AnonymousUser()).queryset("foes")), [self.foe]
        )
        self.assertFalse(self.content(self.player).queryset("locations").exists())
        self.assertEqual(
            list(self.content(self.game_master).queryset("locations")),
            [self.location],
        )

        # Content players can see comes before GM-only content.
        hidden = Location.objects.create(plot=self.plot, name="Attic", description="-")
        self.act_two.locations.add(hidden)
        shared = Location.objects.create(plot=self.plot, name="Square", description="-")
        PlotElement.objects.create(plot=self.plot, name="Act three").locations.add(
            shared, through_defaults={"is_visible": True}
        )
        self.assertEqual(
            self.content(self.game_master).locations, [shared, hidden, self.location]
        )

        # One visible link makes an object visible.
        self.act_two.locations.add(self.location, through_defaults={"is_visible": True})
        locations = self.content(self.player).locations
        self.assertCountEqual(locations, [shared, self.location])
        [cellar] = [location for location in locations if location == self.location]
        self.assertEqual(cellar.element_ids, [self.act_two.id])
        [cellar] = [
            location
            for location in self.content(self.game_master).locations
            if location == self.location
        ]
        self.assertTrue(cellar.is_visible)

        self.act_one.plotelementfoe_set.update(is_visible=False)
        self.assertFalse(self.content(self.player).queryset("foes").exists())

        # Players see the campaign plot when its spine shows them a part.
        def show(model, **lookups):
            return lambda: model.objects.filter(**lookups).update(is_visible=True)

        changes = {
            "nothing": lambda: None,
            "the nested part": show(PlotElement, pk=self.act_two.pk),
        }
        for kind, (_relation, through) in PLOT_ELEMENT_LINKS.items():
            changes[f"{kind} links"] = show(through, plotelement__plot=self.plot)

        for shown, change in changes.items():
            with self.subTest(shown=shown):
                PlotElement.objects.filter(plot=self.plot).update(is_visible=False)
                for _relation, through in PLOT_ELEMENT_LINKS.values():
                    through.objects.filter(plotelement__plot=self.plot).update(
                        is_visible=False
                    )
                change()

                context = campaign_plot_context(
                    self.plot, self.campaign, AnonymousUser()
                )
                sees = (
                    Campaign.objects.filter(pk=self.campaign.pk)
                    .filter(players_see_campaign_plot(OuterRef("pk")))
                    .exists()
                )

                self.assertEqual(sees, bool(context["chapters"]))
                self.assertEqual(sees, shown != "nothing")

    def test_campaign_without_plot_lists_only_player_characters(self):
        from apps.plots.visibility import PlotContent

        content = PlotContent(None, self.campaign, self.game_master)

        self.assertEqual(content.pcs, [self.pc])
        self.assertEqual(content.npcs, [])
        self.assertFalse(content.queryset("handouts").exists())


class PlotNpcCampaignTests(TestCase):
    """NPCs of a campaign plot belong to the campaign and its game master manages them."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("npc-gm", is_staff=True)
        cls.other_staff = User.objects.create_user("npc-staff", is_staff=True)
        cls.author = User.objects.create_user("npc-author", is_staff=True)
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        cls.campaign = Campaign.objects.create(
            name="NPC campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        plot_fields = {
            "player_abstract": "",
            "gm_description": "",
            "epoch_extension": epoch,
            "world_extension": world,
        }
        cls.plot = Plot.objects.create(
            name="Campaign plot",
            created_by=cls.author,
            campaign=cls.campaign,
            **plot_fields,
        )
        cls.template = Plot.objects.create(
            name="Template", created_by=cls.author, **plot_fields
        )
        cls.element = PlotElement.objects.create(plot=cls.plot, name="Scene")
        cls.template_element = PlotElement.objects.create(
            plot=cls.template, name="Template scene"
        )
        cls.character_fields = {
            "pronoun": Pronoun.objects.create(nominative_de="they", dative_de="them"),
            "lineage": Lineage.objects.create(name_de="Human"),
            "currency_map": currency,
        }
        cls.Character = Character

    def character(self, name, created_by, **fields):
        return self.Character.objects.create(
            name=name, created_by=created_by, **self.character_fields, **fields
        )

    def post(self, user, url_name, **kwargs):
        self.client.force_login(user)
        return self.client.post(reverse(url_name, kwargs=kwargs))

    def test_cloning_an_npc_into_a_plot(self):
        # Cloning into a foreign campaign plot is denied.
        own = self.character("Staff hero", self.other_staff)
        response = self.post(
            self.other_staff,
            "plots:add_plot_npc",
            pk=self.element.pk,
            character_pk=own.pk,
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.element.npc.exists())

        # The clone belongs to the campaign.
        own = self.character("Own hero", self.game_master)
        response = self.post(
            self.game_master,
            "plots:add_plot_npc",
            pk=self.element.pk,
            character_pk=own.pk,
        )
        self.assertEqual(response.status_code, 200)
        clone = self.element.npc.get()
        self.assertNotEqual(clone.pk, own.pk)
        self.assertEqual(clone.npc_campaign, self.campaign)
        self.assertIn(clone, self.Character.objects.npcs_of(self.campaign))

        # Cloning into a template keeps the NPC campaign free.
        own = self.character("Author hero", self.author)
        self.post(
            self.author,
            "plots:add_plot_npc",
            pk=self.template_element.pk,
            character_pk=own.pk,
        )
        self.assertIsNone(self.template_element.npc.get().npc_campaign)

    def test_the_game_master_manages_the_plot_npcs_of_any_author(self):
        # Assigning and removing in a foreign campaign plot is denied.
        foreign = self.character("Foreign npc", self.other_staff, plot=self.plot)
        response = self.post(
            self.other_staff,
            "plots:assign_plot_npc",
            pk=self.element.pk,
            character_pk=foreign.pk,
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.element.npc.exists())
        self.element.npc.add(foreign)
        response = self.post(
            self.other_staff,
            "plots:delete_plot_npc",
            plot_element_pk=self.element.pk,
            pk=foreign.pk,
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.element.npc.filter(pk=foreign.pk).exists())

        # The game master assigns, edits and removes a plot NPC of another author.
        npc = self.character("Template npc", self.author, plot=self.plot)
        other = PlotElement.objects.create(plot=self.plot, name="Other scene")
        response = self.post(
            self.game_master, "plots:assign_plot_npc", pk=other.pk, character_pk=npc.pk
        )
        self.assertEqual(response.status_code, 200)
        npc.refresh_from_db()
        self.assertIn(npc, other.npc.all())
        self.assertEqual(npc.npc_campaign, self.campaign)
        editor = reverse(
            "plots:update_plot_npc", kwargs={"plot_element_pk": other.pk, "pk": npc.pk}
        )
        self.assertEqual(self.client.get(editor).status_code, 200)
        self.client.force_login(self.other_staff)
        self.assertEqual(self.client.get(editor).status_code, 403)
        response = self.post(
            self.game_master,
            "plots:delete_plot_npc",
            plot_element_pk=other.pk,
            pk=npc.pk,
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(other.npc.exists())

        # Staff manage the own NPCs of a master ...
        npc = self.character("Master npc", self.author, plot=self.template)
        self.template_element.npc.add(npc)
        response = self.post(
            self.other_staff,
            "plots:delete_plot_npc",
            plot_element_pk=self.template_element.pk,
            pk=npc.pk,
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.template_element.npc.exists())

        # ... but removing a foreign NPC from a template still needs its author.
        npc = self.character("Linked npc", self.author)
        self.template_element.npc.add(npc)

        response = self.post(
            self.other_staff,
            "plots:delete_plot_npc",
            plot_element_pk=self.template_element.pk,
            pk=npc.pk,
        )

        self.assertEqual(response.status_code, 403)


@override_settings(OPENAI_API_KEY="test-key")
class PlotOpenAIServiceTests(SimpleTestCase):
    def test_json_requests_use_the_responses_api_text_format(self):
        service = PlotOpenAIService(plot=None)

        with patch("phasesix.ai.OpenAI") as openai:
            openai.return_value.responses.create.return_value = SimpleNamespace(
                output_text='{"elements": []}'
            )
            data = service._openai_json("Return JSON")

        create = openai.return_value.responses.create
        self.assertEqual(create.call_count, 1)
        self.assertEqual(
            create.call_args.kwargs["text"], {"format": {"type": "json_object"}}
        )
        self.assertEqual(create.call_args.kwargs["model"], settings.OPENAI_PLOT_MODEL)
        self.assertEqual(data, {"elements": []})


class PlotMasterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("master-gm", is_staff=True)
        cls.author = User.objects.create_user("master-author")
        cls.other = User.objects.create_user("master-other")
        cls.staff = User.objects.create_user("master-staff", is_staff=True)
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="master-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="master-world", type="w"
        )
        cls.plot_extension = Extension.objects.create(
            name_de="Plot extension", identifier="master-plot-x", type="x"
        )
        cls.campaign_extension = Extension.objects.create(
            name_de="Campaign extension", identifier="master-campaign-x", type="x"
        )
        cls.campaign = cls.create_campaign("Source campaign")
        cls.campaign.extensions.add(cls.campaign_extension)
        cls.other_campaign = cls.create_campaign("Other campaign")

        cls.plot = Plot.objects.create(
            name="Source plot",
            player_abstract="Abstract",
            gm_description="Secret story",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.game_master,
            campaign=cls.campaign,
        )
        cls.plot.extensions.add(cls.plot_extension)
        cls.root = PlotElement.objects.create(
            plot=cls.plot, name="Act one", is_visible=True
        )
        cls.child = PlotElement.objects.create(
            plot=cls.plot, parent=cls.root, name="Scene"
        )
        cls.handout = Handout.objects.create(
            plot=cls.plot, name="Letter", description="Dear GM"
        )
        cls.root.handouts.add(cls.handout)
        cls.child.handouts.add(cls.handout, through_defaults={"is_visible": True})
        cls.location = Location.objects.create(
            plot=cls.plot, name="Inn", description="Cosy"
        )
        cls.child.locations.add(cls.location)

        pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")
        lineage = Lineage.objects.create(name_de="Human")
        character_fields = {
            "pronoun": pronoun,
            "lineage": lineage,
            "currency_map": cls.currency,
        }
        cls.player_character = Character.objects.create(
            name="Hero",
            created_by=cls.other,
            campaign=cls.campaign,
            **character_fields,
        )
        cls.npc = Character.objects.create(
            name="Guide",
            created_by=cls.author,
            plot=cls.plot,
            may_appear_on_start_page=True,
            **character_fields,
        )
        cls.editor_npc = Character.objects.create(
            name="Innkeeper",
            created_by=cls.game_master,
            plot=cls.plot,
            **character_fields,
        )
        cls.child.npc.add(cls.npc, through_defaults={"is_visible": True})
        cls.child.npc.add(cls.editor_npc)

    @classmethod
    def create_campaign(cls, name):
        from apps.campaigns.models import Campaign

        return Campaign.objects.create(
            name=name,
            created_by=cls.game_master,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )

    def test_for_campaign_matches_world_and_epoch(self):
        from django.contrib.auth.models import AnonymousUser

        from apps.characters.models import Character
        from apps.plots.models import PLOT_ELEMENT_LINKS
        from apps.rules.models import Extension

        master = self.plot.make_master(self.game_master, name="Master")
        foreign = self.plot.make_master(self.game_master, reset_visibility=False)
        foreign.world_extension = Extension.objects.create(
            name_de="Elsewhere", identifier="master-elsewhere", type="w"
        )
        foreign.save()

        self.assertEqual(
            list(Plot.objects.templates().for_campaign(self.other_campaign)), [master]
        )

        # A master is a published template owned by the user.
        self.assertEqual(master.name, "Master")
        self.assertIsNone(master.campaign)
        self.assertIsNone(master.cloned_from)
        self.assertFalse(master.is_homebrew)
        self.assertEqual(master.homebrew_campaign, self.campaign)
        self.assertEqual(master.created_by, self.game_master)
        self.assertEqual(master.gm_description, "Secret story")
        self.assertCountEqual(
            master.extensions.all(), [self.plot_extension, self.campaign_extension]
        )
        master.refresh_from_db()
        self.assertFalse(master.image)

        # It copies elements, handouts, locations and NPCs.
        root = master.plotelement_set.get(parent__isnull=True)
        child = root.children.get()
        self.assertEqual((root.name, child.name), ("Act one", "Scene"))
        handout = child.handouts.get()
        self.assertNotEqual(handout, self.handout)
        self.assertEqual(root.handouts.get(), handout)
        self.assertNotEqual(child.locations.get(), self.location)
        npcs = child.npc.order_by("name")
        self.assertEqual([npc.name for npc in npcs], ["Guide", "Innkeeper"])
        for npc in npcs:
            self.assertEqual(npc.plot, master)
            self.assertIsNone(npc.npc_campaign)
            self.assertEqual(npc.created_by, self.game_master)
            self.assertFalse(npc.may_appear_on_start_page)
        self.assertEqual(self.child.npc.count(), 2)
        self.assertEqual(self.child.handouts.get(), self.handout)
        self.assertFalse(Character.objects.filter(created_by=self.game_master).pc())

        # It hides elements and links from players by default ...
        self.assertFalse(master.plotelement_set.filter(is_visible=True).exists())
        for _relation, through in PLOT_ELEMENT_LINKS.values():
            links = through.objects.filter(plotelement__plot=master)
            self.assertFalse(links.filter(is_visible=True).exists())
        # ... or keeps their visibility.
        root = foreign.plotelement_set.get(name="Act one")
        child = foreign.plotelement_set.get(name="Scene")
        self.assertTrue(root.is_visible)
        self.assertFalse(child.is_visible)
        self.assertEqual(
            {
                (link.character.name, link.is_visible)
                for link in child.plotelementnpc_set.all()
            },
            {("Guide", True), ("Innkeeper", False)},
        )
        self.assertTrue(child.plotelementhandout_set.get().is_visible)
        self.assertFalse(root.plotelementhandout_set.get().is_visible)
        self.assertFalse(child.plotelementlocation_set.get().is_visible)

        # Adopting a master hands plot and NPCs to the new owner; the copy is
        # no template, its NPCs are no player characters.
        adopted = master.clone(campaign=self.other_campaign, owner=self.other)
        self.assertEqual(adopted.cloned_from, master)
        self.assertEqual(adopted.created_by, self.other)
        self.assertFalse(adopted.is_homebrew)
        npc = adopted.plot_npc_set.get(name="Guide")
        self.assertEqual(npc.created_by, self.other)
        self.assertEqual(npc.npc_campaign, self.other_campaign)
        self.assertCountEqual(Plot.objects.templates(), [master, foreign])
        self.assertEqual(
            list(Character.objects.filter(created_by=self.other).pc()),
            [self.player_character],
        )

        # Private masters are only available to their owner and staff.
        foreign.is_homebrew = True
        foreign.save()
        for user, expected in (
            (self.game_master, [master, foreign]),
            (self.staff, [master, foreign]),
            (self.other, [master]),
            (AnonymousUser(), [master]),
        ):
            with self.subTest(user=str(user)):
                self.assertCountEqual(Plot.objects.available_to(user), expected)

        # Deleting a master deletes its NPC copies.
        npc_ids = list(master.plot_npc_set.values_list("pk", flat=True))
        handout_ids = list(
            Handout.objects.filter(plotelement__plot=master).values_list(
                "pk", flat=True
            )
        )
        master.delete_with_content()
        self.assertFalse(Character.objects.filter(pk__in=npc_ids).exists())
        self.assertFalse(Handout.objects.filter(pk__in=handout_ids).exists())
        self.assertEqual(self.plot.plot_npc_set.count(), 2)

        # Deleting a campaign plot deletes its NPCs, handouts and locations
        # and keeps the player characters and other plots' locations it links.
        kept = Location.objects.create(plot=foreign, name="Kept", description="-")
        self.plot.plotelement_set.first().locations.add(kept)
        self.player_character.plot = self.plot
        self.player_character.save(update_fields=["plot"])

        self.plot.delete_with_content()

        self.assertFalse(Plot.objects.filter(pk=self.plot.pk).exists())
        self.assertFalse(
            Character.objects.filter(pk__in=[self.npc.pk, self.editor_npc.pk]).exists()
        )
        self.player_character.refresh_from_db()
        self.assertIsNone(self.player_character.plot)
        self.assertEqual(self.player_character.campaign, self.campaign)
        self.assertFalse(Handout.objects.filter(pk=self.handout.pk).exists())
        self.assertFalse(Location.objects.filter(pk=self.location.pk).exists())
        self.assertTrue(Location.objects.filter(pk=kept.pk).exists())

    def set_image(self, obj, name, focal=(50, 50), field="image"):
        from django.core.files.base import ContentFile

        from apps.table_phasesix.tests.utils import image_bytes

        getattr(obj, field).save(name, ContentFile(image_bytes((16, 9))), save=False)
        setattr(obj, f"{field}_focal_x", focal[0])
        setattr(obj, f"{field}_focal_y", focal[1])
        obj.save()

    def test_master_of_a_plot_without_images_copies_the_campaign_images(self):
        self.set_image(self.campaign, "campaign.png", focal=(20, 80))
        self.set_image(
            self.campaign, "wide.png", focal=(10, 90), field="backdrop_image"
        )

        master = self.plot.make_master(self.game_master)

        master.refresh_from_db()
        self.assertTrue(master.image)
        self.assertNotEqual(master.image.name, self.campaign.image.name)
        with master.image.open("rb") as copy, self.campaign.image.open("rb") as source:
            self.assertEqual(copy.read(), source.read())
        self.assertEqual((master.image_focal_x, master.image_focal_y), (20, 80))
        self.assertNotEqual(
            master.backdrop_image.name, self.campaign.backdrop_image.name
        )
        self.assertEqual(
            (master.backdrop_image_focal_x, master.backdrop_image_focal_y), (10, 90)
        )

        # The plot's own images win over the campaign's.
        self.set_image(self.plot, "plot.png", focal=(70, 30))
        self.set_image(
            self.plot, "plotwide.png", focal=(60, 40), field="backdrop_image"
        )
        master = self.plot.make_master(self.game_master)
        master.refresh_from_db()
        with master.image.open("rb") as copy, self.plot.image.open("rb") as source:
            self.assertEqual(copy.read(), source.read())
        self.assertTrue(master.image.name.startswith("plot_images/"))
        self.assertEqual((master.image_focal_x, master.image_focal_y), (70, 30))
        self.assertTrue(master.backdrop_image.name.startswith("plot_backdrop_images/"))
        self.assertEqual(
            (master.backdrop_image_focal_x, master.backdrop_image_focal_y), (60, 40)
        )


class PlotAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.rules.models import Extension

        cls.admin = User.objects.create_superuser("plot-admin")
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="admin-epoch", type="e"
        )
        world = Extension.objects.create(
            name_de="World", identifier="admin-world", type="w"
        )
        campaign = Campaign.objects.create(
            name="Admin campaign",
            created_by=cls.admin,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        cls.campaign_plot = Plot.objects.create(
            name="Campaign plot",
            player_abstract="",
            gm_description="",
            epoch_extension=epoch,
            world_extension=world,
            created_by=cls.admin,
            campaign=campaign,
        )
        PlotElement.objects.create(plot=cls.campaign_plot, name="Start")
        cls.private_master = cls.campaign_plot.make_master(cls.admin, name="Private")
        cls.private_master.is_homebrew = True
        cls.private_master.save()
        cls.published = cls.campaign_plot.make_master(cls.admin, name="Published")

    def setUp(self):
        self.client.force_login(self.admin)
        self.changelist = reverse("admin:plots_plot_changelist")

    def run_action(self, action, *plots):
        return self.client.post(
            self.changelist,
            {"action": action, "_selected_action": [plot.pk for plot in plots]},
        )

    def test_changelist_shows_the_kind_column(self):
        response = self.client.get(self.changelist, HTTP_ACCEPT_LANGUAGE="en")

        self.assertContains(response, "Private master")
        self.assertContains(response, "Published template")
        self.assertContains(response, "Campaign plot")
        # The kind filter separates templates, masters and campaign plots.
        for kind, expected in (
            ("published", [self.published]),
            ("private", [self.private_master]),
            ("campaign", [self.campaign_plot]),
        ):
            with self.subTest(kind=kind):
                response = self.client.get(self.changelist, {"kind": kind})
                self.assertEqual(response.status_code, 200)
                self.assertCountEqual(response.context["cl"].queryset, expected)

    def test_publish_and_make_private_only_touch_templates(self):
        self.run_action("publish_masters", self.private_master, self.campaign_plot)
        self.private_master.refresh_from_db()
        self.assertFalse(self.private_master.is_homebrew)

        self.run_action("make_private", self.published, self.campaign_plot)
        self.published.refresh_from_db()
        self.campaign_plot.refresh_from_db()
        self.assertTrue(self.published.is_homebrew)
        self.assertFalse(self.campaign_plot.is_homebrew)

        # Making masters copies only campaign plots.
        self.run_action("make_masters", self.campaign_plot, self.published)
        master = Plot.objects.templates().get(is_homebrew=False, name="Campaign plot")
        self.assertEqual(master.created_by, self.admin)
        self.assertEqual(master.plotelement_set.get().name, "Start")
        self.assertEqual(Plot.objects.templates().count(), 3)


class PlotMasterViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.rules.models import Extension

        cls.game_master = User.objects.create_user("view-gm", is_staff=True)
        cls.plain_game_master = User.objects.create_user("view-plain-gm")
        cls.staff = User.objects.create_user("view-staff", is_staff=True)
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="view-epoch", type="e"
        )
        world = Extension.objects.create(
            name_de="World", identifier="view-world", type="w"
        )
        currency = CurrencyMap.objects.create(name="Coins")

        def campaign(name, owner):
            return Campaign.objects.create(
                name=name,
                created_by=owner,
                world_extension=world,
                epoch_extension=epoch,
                currency_map=currency,
            )

        cls.campaign = campaign("Master campaign", cls.game_master)
        cls.empty_campaign = campaign("Empty campaign", cls.game_master)
        cls.plain_campaign = campaign("Plain campaign", cls.plain_game_master)
        cls.plot = Plot.objects.create(
            name="Campaign plot",
            player_abstract="",
            gm_description="",
            epoch_extension=epoch,
            world_extension=world,
            created_by=cls.game_master,
            campaign=cls.campaign,
        )
        PlotElement.objects.create(plot=cls.plot, name="Start", is_visible=True)
        cls.plain_plot = Plot.objects.create(
            name="Plain plot",
            player_abstract="",
            gm_description="",
            epoch_extension=epoch,
            world_extension=world,
            created_by=cls.plain_game_master,
            campaign=cls.plain_campaign,
        )

    def master_url(self, plot=None):
        return reverse("plots:master_plot", kwargs={"pk": (plot or self.plot).pk})

    def test_master_form_renders_its_success_page(self):
        self.client.force_login(self.game_master)

        response = self.client.get(self.master_url())

        self.assertContains(response, 'data-fetch-form-follow-redirect="true"')
        self.assertTrue(response.context["form"]["reset_visibility"].initial)

        # An invalid form shows its errors and creates nothing.
        response = self.client.post(
            self.master_url(), {"name": ""}, HTTP_ACCEPT_LANGUAGE="en"
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors["name"])
        self.assertFalse(Plot.objects.templates().exists())

        # Only the staff game master may master a plot.
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.master_url()).status_code, 403)
        self.client.force_login(self.plain_game_master)
        response = self.client.get(self.master_url(self.plain_plot))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Plot.objects.templates().exists())

        # Creating a master publishes it and highlights it on the success page.
        self.client.force_login(self.game_master)
        response = self.client.post(
            self.master_url(),
            {"name": "My master", "reset_visibility": "on"},
            follow=True,
            HTTP_ACCEPT_LANGUAGE="en",
        )
        master = Plot.objects.templates().get()
        self.assertEqual(response.context["created"], master.pk)
        self.assertEqual(master.name, "My master")
        self.assertFalse(master.is_homebrew)
        self.assertEqual(master.created_by, self.game_master)
        self.assertFalse(master.plotelement_set.get().is_visible)

        # An unchecked reset keeps the visibility.
        self.client.post(self.master_url(), {"name": "Open master"})
        master = Plot.objects.templates().get(name="Open master")
        self.assertTrue(master.plotelement_set.get().is_visible)

    def test_staff_toggle_publishes_and_hides_templates_only(self):
        master = self.plot.make_master(self.game_master)
        url = reverse("plots:toggle_master_published", kwargs={"pk": master.pk})
        self.client.force_login(self.staff)

        self.client.post(url)
        master.refresh_from_db()
        self.assertTrue(master.is_homebrew)
        self.client.post(url)
        master.refresh_from_db()
        self.assertFalse(master.is_homebrew)

        campaign_url = reverse(
            "plots:toggle_master_published", kwargs={"pk": self.plot.pk}
        )
        self.assertEqual(self.client.post(campaign_url).status_code, 404)
        self.client.force_login(self.plain_game_master)
        self.assertEqual(self.client.post(url).status_code, 403)
        master.refresh_from_db()
        self.assertFalse(master.is_homebrew)

    def test_campaign_plot_offers_mastering_to_staff_only(self):
        def plot_view(plot, campaign):
            return self.client.get(
                reverse(
                    "plots:xhr_campaign_plot_view",
                    kwargs={"campaign_pk": campaign.pk, "plot_pk": plot.pk},
                )
            )

        self.client.force_login(self.game_master)
        self.assertContains(plot_view(self.plot, self.campaign), self.master_url())
        self.client.force_login(self.plain_game_master)
        self.assertNotContains(
            plot_view(self.plain_plot, self.plain_campaign),
            self.master_url(self.plain_plot),
        )

    def test_template_picker_and_preview_mark_private_masters(self):
        master = self.plot.make_master(self.game_master, name="Secret master")
        master.is_homebrew = True
        master.save()
        self.client.force_login(self.game_master)

        picker = self.client.get(
            reverse(
                "campaigns:xhr_campaign_fragment",
                kwargs={
                    "pk": self.empty_campaign.pk,
                    "fragment_template": "dramaturgy",
                },
            )
        )
        preview = self.client.get(
            reverse(
                "campaigns:xhr_plot_preview",
                kwargs={"pk": self.empty_campaign.pk, "plot_pk": master.pk},
            )
        )

        for response in (picker, preview):
            self.assertContains(response, "fa-lock")


class PlotEditPermissionTests(TestCase):
    """The plot editor is open to the campaign's game master, not only to staff."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Foe, FoeType, Lineage

        cls.game_master = User.objects.create_user("edit-gm")
        cls.other_user = User.objects.create_user("edit-other")
        cls.staff = User.objects.create_user("edit-staff", is_staff=True)
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="edit-epoch", type="e"
        )
        world = Extension.objects.create(
            name_de="World", identifier="edit-world", type="w"
        )
        currency = CurrencyMap.objects.create(name="Coins")

        def campaign(name, owner):
            return Campaign.objects.create(
                name=name,
                created_by=owner,
                world_extension=world,
                epoch_extension=epoch,
                currency_map=currency,
            )

        plot_fields = {
            "player_abstract": "",
            "gm_description": "",
            "epoch_extension": epoch,
            "world_extension": world,
        }
        cls.campaign = campaign("Edit campaign", cls.game_master)
        cls.plot = Plot.objects.create(
            name="Edit plot",
            created_by=cls.game_master,
            campaign=cls.campaign,
            **plot_fields,
        )
        cls.element = PlotElement.objects.create(plot=cls.plot, name="Start")
        cls.spare_element = PlotElement.objects.create(plot=cls.plot, name="Spare")
        cls.handout = Handout.objects.create(
            plot=cls.plot, name="Letter", description=""
        )
        cls.location = Location.objects.create(
            plot=cls.plot, name="Inn", description=""
        )
        cls.foe = Foe.objects.create(
            name_de="Wolf",
            slug="edit-wolf",
            type=FoeType.objects.create(name_de="Beast"),
        )
        cls.npc = Character.objects.create(
            name="Innkeeper",
            created_by=cls.game_master,
            plot=cls.plot,
            pronoun=Pronoun.objects.create(nominative_de="they", dative_de="them"),
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=currency,
        )
        cls.element.handouts.add(cls.handout)
        cls.element.locations.add(cls.location)
        cls.element.foes.add(cls.foe)
        cls.element.npc.add(cls.npc)

        other_plot = Plot.objects.create(
            name="Other plot",
            created_by=cls.other_user,
            campaign=campaign("Other campaign", cls.other_user),
            **plot_fields,
        )
        cls.other_element = PlotElement.objects.create(plot=other_plot, name="Other")
        cls.other_handout = Handout.objects.create(
            plot=other_plot, name="Other letter", description=""
        )
        cls.other_element.handouts.add(cls.other_handout)
        cls.template = Plot.objects.create(
            name="Template", created_by=cls.staff, **plot_fields
        )

    def cases(self):
        """(method, url name, URL kwargs, POST data, status for the game master).

        Ordered so that requests deleting something come last.
        """
        element = {"plot_element_pk": self.element.pk}
        return [
            (
                "post",
                "plots:quick_create_plot_element",
                {"plot_pk": self.plot.pk},
                None,
                200,
            ),
            (
                "post",
                "plots:inline_plot_element_field",
                {"pk": self.element.pk},
                {"field": "name", "value": "Renamed"},
                200,
            ),
            (
                "post",
                "plots:inline_plot_field",
                {"pk": self.plot.pk},
                {"field": "name", "value": "Plot"},
                200,
            ),
            (
                "post",
                "plots:xhr_reorder_plot_element",
                {},
                {
                    "parent_id": "root",
                    "element_ids[]": [self.spare_element.pk, self.element.pk],
                },
                200,
            ),
            (
                "post",
                "plots:create_handout",
                element,
                {"name": "Map", "description": "Old map"},
                302,
            ),
            (
                "post",
                "plots:create_location",
                element,
                {"name": "Cave", "description": "Dark cave"},
                302,
            ),
            ("get", "plots:select_plot_npc", {"pk": self.element.pk}, None, 200),
            ("get", "plots:update_plot_npc", {**element, "pk": self.npc.pk}, None, 200),
            ("get", "plots:select_plot_foe", {"pk": self.element.pk}, None, 200),
            ("get", "plots:update_plot_foe", {**element, "pk": self.foe.pk}, None, 200),
            (
                "post",
                "plots:assign_plot_foe",
                {"pk": self.spare_element.pk, "foe_pk": self.foe.pk},
                None,
                200,
            ),
            (
                "post",
                "plots:delete_plot_foe",
                {**element, "pk": self.foe.pk},
                None,
                200,
            ),
            (
                "post",
                "plots:delete_handout",
                {**element, "pk": self.handout.pk},
                None,
                200,
            ),
            (
                "post",
                "plots:delete_location",
                {**element, "pk": self.location.pk},
                None,
                200,
            ),
            (
                "post",
                "plots:delete_plot_npc",
                {**element, "pk": self.npc.pk},
                None,
                200,
            ),
            (
                "post",
                "plots:delete_plot_element",
                {"pk": self.spare_element.pk},
                None,
                200,
            ),
        ]

    def request(self, method, url_name, kwargs, data):
        return getattr(self.client, method)(
            reverse(url_name, kwargs=kwargs), data or {}
        )

    def test_game_master_may_use_the_plot_editor_without_staff_status(self):
        self.client.force_login(self.game_master)

        for method, url_name, kwargs, data, status in self.cases():
            with self.subTest(url_name):
                response = self.request(method, url_name, kwargs, data)
                self.assertEqual(response.status_code, status)

        self.assertTrue(self.plot.plotelement_set.filter(name="Renamed").exists())
        self.assertTrue(self.element.handouts.filter(name="Map").exists())
        self.assertFalse(PlotElement.objects.filter(pk=self.spare_element.pk).exists())
        # Unlinked from its last part, the handout stays on the plot, unassigned.
        self.assertIn(self.handout, self.plot.unassigned_handouts())

    def test_other_users_are_forbidden(self):
        # Anonymous users are sent to the login page.
        for method, url_name, kwargs, data, _status in self.cases():
            with self.subTest(url_name, user="anonymous"):
                response = self.request(method, url_name, kwargs, data)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(
                    response["Location"].startswith(str(settings.LOGIN_URL))
                )

        for user in (self.other_user, self.staff):
            self.client.force_login(user)
            for method, url_name, kwargs, data, _status in self.cases():
                with self.subTest(user=user.username, url=url_name):
                    response = self.request(method, url_name, kwargs, data)
                    self.assertEqual(response.status_code, 403)

        self.assertEqual(self.plot.plotelement_set.count(), 2)
        self.assertTrue(Handout.objects.filter(pk=self.handout.pk).exists())
        self.assertEqual(list(self.element.npc.all()), [self.npc])
        self.assertEqual(list(self.element.foes.all()), [self.foe])

        # Template plots stay staff only.
        url = reverse(
            "plots:quick_create_plot_element", kwargs={"plot_pk": self.template.pk}
        )
        self.client.force_login(self.game_master)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(url).status_code, 200)

    def test_content_of_another_plot_cannot_be_reached_through_an_own_element(self):
        self.client.force_login(self.game_master)
        element = {"plot_element_pk": self.element.pk}

        responses = [
            self.client.post(
                reverse(
                    "plots:delete_handout",
                    kwargs={**element, "pk": self.other_handout.pk},
                )
            ),
            self.client.post(
                reverse(
                    "plots:assign_handout",
                    kwargs={**element, "handout_pk": self.other_handout.pk},
                )
            ),
            self.client.get(
                reverse(
                    "plots:update_handout",
                    kwargs={**element, "pk": self.other_handout.pk},
                )
            ),
            self.client.post(
                reverse(
                    "plots:quick_create_plot_child",
                    kwargs={
                        "plot_pk": self.plot.pk,
                        "parent_pk": self.other_element.pk,
                    },
                )
            ),
        ]

        self.assertEqual([r.status_code for r in responses], [404] * 4)
        self.assertEqual(list(self.other_element.handouts.all()), [self.other_handout])
        self.assertFalse(self.other_element.children.exists())

    def test_reordering_elements_of_another_plot_is_forbidden(self):
        self.client.force_login(self.game_master)

        response = self.client.post(
            reverse("plots:xhr_reorder_plot_element"),
            {"parent_id": self.element.pk, "element_ids[]": [self.other_element.pk]},
        )

        self.assertEqual(response.status_code, 403)
        self.other_element.refresh_from_db()
        self.assertIsNone(self.other_element.parent)

    def test_reordering_with_non_numeric_ids_is_a_bad_request(self):
        self.client.force_login(self.game_master)
        url = reverse("plots:xhr_reorder_plot_element")

        responses = [
            self.client.post(url, {"parent_id": "abc", "element_ids[]": []}),
            self.client.post(url, {"element_ids[]": [self.element.pk]}),
            self.client.post(
                url, {"parent_id": "root", "element_ids[]": [self.element.pk, "x"]}
            ),
            self.client.post(
                url, {"parent_id": self.element.pk, "element_ids[]": ["1.5"]}
            ),
            self.client.post(url, {"parent_id": "root", "element_ids[]": ["9" * 20]}),
        ]

        self.assertEqual([r.status_code for r in responses], [400] * 5)


class CampaignPlotInlineEditingTests(TestCase):
    """The game master edits plot elements in place on the campaign page."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Foe, FoeType, Lineage

        cls.game_master = User.objects.create_user("inline-gm")
        cls.player = User.objects.create_user("inline-player")
        cls.stranger = User.objects.create_user("inline-stranger")
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        cls.campaign = Campaign.objects.create(
            name="Inline campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        Character.objects.create(
            name="Player character",
            slug="inline-player-character",
            pronoun=Pronoun.objects.create(nominative_de="they", dative_de="them"),
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=currency,
            created_by=cls.player,
            campaign=cls.campaign,
        )
        cls.plot = Plot.objects.create(
            name="Inline plot",
            epoch_extension=epoch,
            world_extension=world,
            created_by=cls.game_master,
            campaign=cls.campaign,
        )
        cls.chapter = PlotElement.objects.create(
            plot=cls.plot,
            name="Open chapter",
            player_summary="Everyone reads this.",
            is_visible=True,
        )
        cls.secret = PlotElement.objects.create(
            plot=cls.plot, parent=cls.chapter, name="Secret scene", gm_notes="Shh"
        )
        cls.foe = Foe.objects.create(
            name_en="Marsh troll",
            name_de="Marsh troll",
            type=FoeType.objects.create(name_en="Giants"),
        )
        cls.foe.extensions.add(world)
        cls.location = Location.objects.create(
            plot=cls.plot, name="Old mill", description="-"
        )
        cls.chapter.locations.add(cls.location)
        cls.npc = Character.objects.create(
            name="Hidden informant",
            slug="inline-hidden-informant",
            pronoun=Pronoun.objects.first(),
            lineage=Lineage.objects.first(),
            currency_map=currency,
            created_by=cls.game_master,
            plot=cls.plot,
        )
        cls.secret.npc.add(cls.npc)

    def post_visibility(self, user, action, element=None):
        self.client.force_login(user)
        return self.client.post(
            reverse(
                "plots:plot_element_visibility",
                kwargs={"pk": (element or self.chapter).pk, "action": action},
            )
        )

    def link_url(self, name, kind, object_pk, element=None):
        return reverse(
            name,
            kwargs={
                "pk": (element or self.chapter).pk,
                "kind": kind,
                "object_pk": object_pk,
            },
        )

    def remove_link(self, kind, object_pk, scope, element=None, user=None):
        self.client.force_login(user or self.game_master)
        return self.client.post(
            self.link_url("plots:remove_plot_element_link", kind, object_pk, element),
            {"scope": scope},
        )

    def node(self, user=None, element=None):
        if user:
            self.client.force_login(user)
        return self.client.get(
            reverse(
                "plots:xhr_campaign_plot_element",
                kwargs={
                    "campaign_pk": self.campaign.pk,
                    "pk": (element or self.chapter).pk,
                },
            )
        )

    def plot_view(self, user, as_player=False):
        self.client.force_login(user)
        url = reverse(
            "plots:xhr_campaign_plot_view",
            kwargs={"campaign_pk": self.campaign.pk, "plot_pk": self.plot.pk},
        )
        return self.client.get(f"{url}?as_player=1" if as_player else url)

    def test_show_all_and_hide_all_set_the_part_and_its_links(self):
        self.secret.foes.add(self.foe)

        self.post_visibility(self.game_master, "show-all", self.secret)

        self.secret.refresh_from_db()
        self.assertTrue(self.secret.is_visible)
        self.assertTrue(self.secret.plotelementnpc_set.get().is_visible)
        self.assertTrue(self.secret.plotelementfoe_set.get().is_visible)
        # Other parts keep their links.
        self.assertFalse(self.chapter.plotelementlocation_set.get().is_visible)

        self.post_visibility(self.game_master, "hide-all", self.secret)

        self.secret.refresh_from_db()
        self.assertFalse(self.secret.is_visible)
        self.assertFalse(self.secret.plotelementnpc_set.get().is_visible)
        self.assertFalse(self.secret.plotelementfoe_set.get().is_visible)

    def test_unknown_visibility_actions_are_not_found(self):
        self.assertEqual(
            self.post_visibility(self.game_master, "cycle").status_code, 404
        )

    def test_game_master_toggles_one_link(self):
        self.client.force_login(self.game_master)
        # Links are looked up through the part.
        for kind, object_pk in (
            ("npc", self.npc.pk),  # linked to the secret scene, not the chapter
            ("foe", self.foe.pk),
            ("castle", self.location.pk),
        ):
            with self.subTest(kind=kind):
                response = self.client.post(
                    self.link_url("plots:plot_element_link_visibility", kind, object_pk)
                )
                self.assertEqual(response.status_code, 404)
        # The player preview's sidebars hide veiled content ...
        location_sidebar = reverse(
            "campaigns:xhr_location_sidebar",
            kwargs={"campaign_pk": self.campaign.pk, "pk": self.location.pk},
        )
        npc_sidebar = reverse(
            "campaigns:xhr_character_sidebar",
            kwargs={"pk": self.npc.pk, "sidebar_template": "character"},
        )
        # The NPC's large portrait (the modal of its sidebar and panel) has the same rules.
        npc_portrait = reverse(
            "campaigns:xhr_character_sidebar",
            kwargs={"pk": self.npc.pk, "sidebar_template": "character_portrait"},
        )
        for sidebar in (location_sidebar, npc_sidebar, npc_portrait):
            with self.subTest(sidebar=sidebar):
                self.assertEqual(self.client.get(sidebar).status_code, 200)
                self.assertIn(
                    self.client.get(f"{sidebar}?as_player=1").status_code, (403, 404)
                )
        self.assertTrue(self.client.get(location_sidebar).context["may_edit"])
        # ... and the preview flag widens nothing for other users.
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.assertNotContains(self.register(user, as_player=True), "Old mill")
                self.assertEqual(
                    self.client.get(f"{location_sidebar}?as_player=1").status_code, 404
                )
        self.client.force_login(self.game_master)
        url = self.link_url(
            "plots:plot_element_link_visibility", "location", self.location.pk
        )

        response = self.client.post(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["is_visible"], True)
        self.assertTrue(self.chapter.plotelementlocation_set.get().is_visible)
        # The preview sidebar of visible content offers no game master controls.
        response = self.client.get(f"{location_sidebar}?as_player=1")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["may_edit"])
        self.assertContains(self.register(self.player), "Old mill")
        self.client.force_login(self.game_master)
        self.assertFalse(self.client.post(url).json()["is_visible"])
        self.assertNotContains(self.register(self.player), "Old mill")

        # A link toggle reports the part states and the register entry.
        PlotElement.objects.filter(pk=self.chapter.pk).update(is_visible=False)
        self.client.force_login(self.game_master)
        url = self.link_url(
            "plots:plot_element_link_visibility", "npc", self.npc.pk, self.secret
        )

        shown = self.client.post(url).json()

        self.assertEqual(
            shown["parts"],
            {str(self.secret.pk): "title-only", str(self.chapter.pk): "title-only"},
        )
        self.assertTrue(shown["register_visible"])
        self.assertEqual(
            (shown["kind"], shown["object_id"], shown["is_visible"]),
            ("npc", self.npc.pk, True),
        )

        # Another visible link keeps the register entry visible.
        self.chapter.npc.add(self.npc, through_defaults={"is_visible": True})
        hidden = self.client.post(url).json()

        self.assertFalse(hidden["is_visible"])
        self.assertTrue(hidden["register_visible"])
        self.assertEqual(hidden["parts"][str(self.secret.pk)], "hidden")
        self.assertEqual(hidden["parts"][str(self.chapter.pk)], "title-only")

        self.chapter.plotelementnpc_set.update(is_visible=False)
        self.assertTrue(self.client.post(url).json()["register_visible"])
        self.assertFalse(self.client.post(url).json()["register_visible"])

    def object_visibility_url(self, kind, object_pk):
        return reverse(
            "plots:plot_object_visibility",
            kwargs={"plot_pk": self.plot.pk, "kind": kind, "object_pk": object_pk},
        )

    def test_register_switch_shows_or_hides_every_link_of_an_object(self):
        from apps.plots.visibility import PlotContent

        PlotElement.objects.filter(pk=self.chapter.pk).update(is_visible=False)
        self.chapter.npc.add(self.npc)
        url = self.object_visibility_url("npc", self.npc.pk)
        # The game master's register entries carry the switch; players' do not.
        gm_npc = PlotContent(self.plot, self.campaign, self.game_master).npcs[0]
        self.assertEqual(gm_npc.visibility_url, url)
        self.assertFalse(hasattr(gm_npc, "delete_url"))
        self.secret.plotelementnpc_set.update(is_visible=True)
        player_npc = PlotContent(self.plot, self.campaign, self.player).npcs[0]
        self.assertFalse(hasattr(player_npc, "visibility_url"))
        self.client.force_login(self.game_master)

        # One visible link: players see it, so the switch hides every link.
        hidden = self.client.post(url).json()

        self.assertFalse(hidden["is_visible"])
        self.assertEqual(hidden["element_ids"], [self.chapter.pk, self.secret.pk])
        self.assertEqual(
            hidden["parts"],
            {str(self.chapter.pk): "hidden", str(self.secret.pk): "hidden"},
        )
        self.assertFalse(self.npc.plotelementnpc_set.filter(is_visible=True).exists())
        self.assertEqual(PlotContent(self.plot, self.campaign, self.player).npcs, [])

        shown = self.client.post(url).json()

        self.assertTrue(shown["is_visible"])
        self.assertEqual(
            shown["parts"],
            {str(self.chapter.pk): "title-only", str(self.secret.pk): "title-only"},
        )
        self.assertFalse(self.npc.plotelementnpc_set.filter(is_visible=False).exists())
        self.assertEqual(
            PlotContent(self.plot, self.campaign, self.player).npcs, [self.npc]
        )

        # Only objects some part of this plot links; unassigned ones have no links.
        unassigned = Location.objects.create(plot=self.plot, name="Ruin")
        other_plot = Plot.objects.create(
            name="Other plot",
            epoch_extension=self.plot.epoch_extension,
            world_extension=self.plot.world_extension,
            created_by=self.game_master,
        )
        PlotElement.objects.create(plot=other_plot, name="Elsewhere").foes.add(self.foe)
        for kind, object_pk in (
            ("location", unassigned.pk),
            ("foe", self.foe.pk),
            ("castle", self.location.pk),
        ):
            with self.subTest(kind=kind):
                response = self.client.post(self.object_visibility_url(kind, object_pk))
                self.assertEqual(response.status_code, 404)
        self.assertFalse(
            other_plot.plotelement_set.get().plotelementfoe_set.get().is_visible
        )
        # Nor predefined characters, even if a part still links one.
        type(self.npc).objects.filter(pk=self.npc.pk).update(is_pregen=True)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertFalse(self.npc.plotelementnpc_set.filter(is_visible=False).exists())

    def test_game_master_notes_are_never_shown_to_players(self):
        from apps.plots.visibility import campaign_plot_context

        # Hidden ancestors of a shown part stay as title-only context.
        PlotElement.objects.filter(pk=self.chapter.pk).update(is_visible=False)
        clue = PlotElement.objects.create(
            plot=self.plot,
            parent=self.secret,
            name="Clue",
            player_summary="A torn map",
            is_visible=True,
        )

        chapters = campaign_plot_context(self.plot, self.campaign, self.player)[
            "chapters"
        ]

        self.assertEqual([chapter.id for chapter in chapters], [self.chapter.id])
        chapter = chapters[0]
        self.assertTrue(chapter.is_title_only)
        self.assertFalse(chapter.may_view_player_summary)
        scene = chapter.display_children[0]
        self.assertEqual(scene.id, self.secret.id)
        self.assertTrue(scene.is_title_only)
        self.assertEqual(scene.npc_links, [])
        self.assertEqual([part.id for part in scene.display_children], [clue.id])
        self.assertFalse(scene.display_children[0].is_title_only)
        response = self.plot_view(self.player)
        self.assertNotContains(response, "Everyone reads this.")
        self.assertNotContains(response, "Hidden informant")
        self.assertNotContains(response, "Shh")

        PlotElement.objects.filter(pk=self.secret.pk).update(is_visible=True)

        self.assertContains(self.plot_view(self.game_master), "Shh")
        self.assertNotContains(self.plot_view(self.player), "Shh")
        self.assertNotContains(self.plot_view(self.game_master, as_player=True), "Shh")
        # Players cannot use the player preview to see more.
        self.assertNotContains(self.plot_view(self.player, as_player=True), "Shh")

    def test_game_master_sets_how_many_of_a_foe_a_scene_has(self):
        from django.db import connection

        from apps.plots.models import PlotElementFoe
        from apps.plots.visibility import campaign_plot_context
        from apps.rules.models import Foe

        legionary = Foe.objects.create(name_de="Legionär", type=self.foe.type)
        # One by one: add() makes several links in no particular order.
        self.chapter.foes.add(self.foe)
        self.chapter.foes.add(legionary)
        url = reverse(
            "plots:plot_element_foe_count",
            kwargs={"pk": self.chapter.pk, "object_pk": legionary.pk},
        )

        def count(user, value):
            self.client.force_login(user)
            return self.client.post(url, {"count": value})

        response = count(self.game_master, 6)
        self.assertEqual(
            response.json(),
            {
                "status": "ok",
                "element_id": self.chapter.pk,
                "kind": "foe",
                "object_id": legionary.pk,
                "count": 6,
                "foe_count": 7,
            },
        )
        self.assertEqual(count(self.game_master, 99).json()["count"], 99)
        for value in (0, 100, "six", ""):
            with self.subTest(value=value):
                response = count(self.game_master, value)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        # Only who may edit the plot; only a link of this part.
        self.assertEqual(count(self.player, 2).status_code, 403)
        self.assertEqual(count(self.stranger, 2).status_code, 403)
        self.client.force_login(self.game_master)
        not_here = reverse(
            "plots:plot_element_foe_count",
            kwargs={"pk": self.secret.pk, "object_pk": legionary.pk},
        )
        self.assertEqual(self.client.post(not_here, {"count": 2}).status_code, 404)
        link = self.chapter.plotelementfoe_set.get(foe=legionary)
        self.assertEqual((link.count, link.is_visible), (99, False))

        # The part's foe count sums the links' counts.
        chapter = campaign_plot_context(self.plot, self.campaign, self.game_master)[
            "chapters"
        ][0]
        self.assertEqual(chapter.foe_count, 100)

        # Both shown to players. Updating a link (here the first one) moves
        # its row in the table; the chips keep the order the links were made in.
        # A scan of the table returns the rows in storage order, as on a large
        # table; an index scan would hide the move.
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_indexscan = off")
            cursor.execute("SET LOCAL enable_bitmapscan = off")
        PlotElementFoe.objects.filter(plotelement=self.chapter).update(is_visible=True)
        PlotElementFoe.objects.filter(pk=link.pk).update(count=3)
        PlotElementFoe.objects.filter(plotelement=self.chapter, foe=self.foe).update(
            count=1
        )
        for viewer in (self.game_master, self.player):
            with self.subTest(viewer=viewer.username):
                chapter = campaign_plot_context(self.plot, self.campaign, viewer)[
                    "chapters"
                ][0]
                self.assertEqual(
                    [link.item for link in chapter.foe_links], [self.foe, legionary]
                )

        # The game master changes it in the foe's modal, and on the chip of a
        # group (campaigns/plot/_foe_count.html): a single foe's chip has no
        # field. Players get the group's chip without its count.
        field = f'data-foe-count="{self.chapter.pk}-{legionary.pk}"'
        single = f'data-foe-count="{self.chapter.pk}-{self.foe.pk}"'
        page = self.plot_view(self.game_master)
        self.assertContains(page, field, count=1)
        self.assertContains(page, 'data-foe-count-saved="3"')
        self.assertNotContains(page, single)
        for preview in (False, True):
            viewer = self.game_master if preview else self.player
            response = self.plot_view(viewer, as_player=preview)
            self.assertContains(response, f'data-sidebar-right-title="{legionary}"')
            self.assertNotContains(response, "data-foe-count=")
        self.client.force_login(self.game_master)
        for foe, saved in ((legionary, "3"), (self.foe, "1")):
            with self.subTest(foe=foe.name):
                modal = self.client.get(
                    reverse(
                        "plots:update_plot_foe",
                        kwargs={"plot_element_pk": self.chapter.pk, "pk": foe.pk},
                    )
                )
                self.assertContains(
                    modal, f'data-foe-count="{self.chapter.pk}-{foe.pk}"'
                )
                self.assertContains(modal, f'data-foe-count-saved="{saved}"')

    def test_removing_a_link_follows_its_scope(self):
        from apps.characters.models import Character

        # Removing it here keeps it elsewhere in the plot ...
        self.secret.locations.add(self.location)
        response = self.remove_link("location", self.location.pk, "here")
        self.assertEqual(response.json(), {"status": "ok", "scope": "here"})
        self.assertFalse(self.chapter.locations.exists())
        self.assertEqual(self.secret.locations.get(), self.location)
        # ... and removing the last link keeps it on the plot, unassigned.
        self.remove_link("location", self.location.pk, "here", self.secret)
        self.assertFalse(self.location.plotelement_set.exists())
        self.assertEqual(list(self.plot.unassigned_locations()), [self.location])

        # Removing from the plot keeps the links of other plots.
        other = PlotElement.objects.create(
            plot=Plot.objects.create(
                name="Other plot",
                epoch_extension=self.plot.epoch_extension,
                world_extension=self.plot.world_extension,
                created_by=self.game_master,
            ),
            name="Elsewhere",
        )
        other.locations.add(self.location)
        self.chapter.locations.add(self.location)

        self.remove_link("location", self.location.pk, "plot")

        self.assertFalse(self.chapter.locations.exists())
        self.assertEqual(other.locations.get(), self.location)

        # Removing from the plot unlinks every part; the scope may come in
        # the query.
        self.chapter.npc.add(self.npc)
        self.secret.foes.add(self.foe)
        self.chapter.foes.add(self.foe)
        response = self.client.post(
            self.link_url("plots:remove_plot_element_link", "foe", self.foe.pk)
            + "?scope=plot"
        )
        self.assertEqual(response.json()["scope"], "plot")
        self.assertFalse(self.foe.plotelement_set.exists())
        self.assertTrue(type(self.foe).objects.filter(pk=self.foe.pk).exists())
        # It leaves the plot's foe pool too.
        self.assertFalse(self.plot.foes.filter(pk=self.foe.pk).exists())

        self.remove_link("npc", self.npc.pk, "plot")

        self.assertFalse(self.chapter.npc.exists())
        self.assertFalse(self.secret.npc.exists())
        # An unlinked plot NPC stays in the plot, unassigned.
        self.assertEqual(Character.objects.get(pk=self.npc.pk).plot, self.plot)
        self.assertEqual(list(self.plot.unassigned_npcs()), [self.npc])

    def test_deleting_a_link_deletes_only_what_the_plot_owns(self):
        from apps.characters.models import Character

        response = self.remove_link("location", self.location.pk, "everywhere")

        self.assertEqual(response.status_code, 400)
        self.assertTrue(self.chapter.locations.exists())

        # Foes and foreign NPCs cannot be deleted.
        self.chapter.foes.add(self.foe)
        player_character = Character.objects.get(slug="inline-player-character")
        self.chapter.npc.add(player_character)
        self.assertEqual(
            self.remove_link("foe", self.foe.pk, "delete").status_code, 403
        )
        self.assertEqual(
            self.remove_link("npc", player_character.pk, "delete").status_code, 403
        )
        self.assertTrue(self.chapter.foes.exists())
        self.assertTrue(Character.objects.filter(pk=player_character.pk).exists())
        self.assertTrue(self.chapter.npc.filter(pk=player_character.pk).exists())

        # Material of another plot cannot be deleted here.
        foreign = Location.objects.create(
            plot=Plot.objects.create(
                name="Other plot",
                epoch_extension=self.plot.epoch_extension,
                world_extension=self.plot.world_extension,
                created_by=self.game_master,
            ),
            name="Elsewhere",
            description="-",
        )
        self.chapter.locations.add(foreign)
        response = self.remove_link("location", foreign.pk, "delete")
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Location.objects.filter(pk=foreign.pk).exists())

        # Deleting a link deletes the object.
        handout = Handout.objects.create(plot=self.plot, name="Note", description="-")
        self.chapter.handouts.add(handout)
        self.secret.handouts.add(handout)
        self.assertEqual(
            self.remove_link("handout", handout.pk, "delete").status_code, 200
        )
        self.assertFalse(Handout.objects.filter(pk=handout.pk).exists())
        self.assertEqual(
            self.remove_link("npc", self.npc.pk, "delete", self.secret).status_code,
            200,
        )
        self.assertFalse(Character.objects.filter(pk=self.npc.pk).exists())

    def test_node_keeps_hidden_elements_from_players(self):
        self.assertContains(self.node(self.player), "Everyone reads this.")
        self.assertEqual(self.node(self.player, self.secret).content, b"")
        self.assertContains(self.node(self.game_master, self.secret), "Secret scene")
        # The player preview survives a node refresh.
        PlotElement.objects.filter(pk=self.chapter.pk).update(gm_notes="GM only note")
        url = reverse(
            "plots:xhr_campaign_plot_element",
            kwargs={"campaign_pk": self.campaign.pk, "pk": self.chapter.pk},
        )
        self.assertContains(self.client.get(url), "GM only note")
        response = self.client.get(f"{url}?as_player=1")
        self.assertContains(response, "Everyone reads this.")
        self.assertNotContains(response, "GM only note")
        hidden = reverse(
            "plots:xhr_campaign_plot_element",
            kwargs={"campaign_pk": self.campaign.pk, "pk": self.secret.pk},
        )
        self.assertEqual(self.client.get(f"{hidden}?as_player=1").content, b"")

    def test_long_register_groups_offer_show_all(self):
        for number in range(10):
            location = Location.objects.create(
                plot=self.plot, name=f"Place {number}", description="-"
            )
            self.chapter.locations.add(location)

        response = self.plot_view(self.game_master)

        self.assertContains(response, "data-register-more", count=1)
        self.assertContains(response, ' is-overflow"', count=3)
        self.assertNotContains(response, "data-register-filter")

    def register(self, user, as_player=False):
        self.client.force_login(user)
        url = reverse(
            "plots:xhr_campaign_plot_register",
            kwargs={"campaign_pk": self.campaign.pk, "plot_pk": self.plot.pk},
        )
        return self.client.get(f"{url}?as_player=1" if as_player else url)

    def remove_modal(self, kind, object_pk, element=None, user=None):
        self.client.force_login(user or self.game_master)
        return self.client.get(
            self.link_url(
                "plots:remove_plot_element_link_modal", kind, object_pk, element
            )
        )

    def remove_options(self, response):
        return {
            key: response.context[key]
            for key in (
                "fate",
                "offer_here",
                "offer_plot",
                "offer_delete",
                "other_parts",
            )
        }

    def test_remove_modal_says_unlinked_material_is_kept(self):
        response = self.remove_modal("location", self.location.pk)

        self.assertEqual(
            self.remove_options(response),
            {
                "fate": "unassigned",
                "offer_here": True,
                "offer_plot": False,
                "offer_delete": True,
                "other_parts": 0,
            },
        )
        self.assertContains(response, gettext("Unlink from this part"))
        self.assertNotContains(response, gettext("Remove and delete"))
        self.assertContains(response, "?scope=here")
        self.assertNotContains(response, "?scope=plot")
        self.assertContains(response, "?scope=delete")

    def test_remove_modal_says_an_unlinked_npc_stays_unassigned(self):
        response = self.remove_modal("npc", self.npc.pk, element=self.secret)

        self.assertEqual(response.context["fate"], "unassigned")
        self.assertTrue(response.context["offer_delete"])
        self.assertContains(response, "?scope=here")

    def test_remove_modal_offers_the_whole_plot_for_shared_foes(self):
        self.chapter.foes.add(self.foe)
        self.secret.foes.add(self.foe)

        response = self.remove_modal("foe", self.foe.pk)

        self.assertEqual(
            self.remove_options(response),
            {
                "fate": "unassigned",
                "offer_here": True,
                "offer_plot": True,
                "offer_delete": False,
                "other_parts": 1,
            },
        )
        self.assertContains(response, gettext("Unlink from this part"))
        self.assertContains(response, "?scope=plot")
        # A foe in a single part may still leave the plot.
        self.secret.foes.remove(self.foe)
        response = self.remove_modal("foe", self.foe.pk)
        self.assertTrue(response.context["offer_plot"])

    def test_remove_modal_offers_deleting_material_used_in_several_parts(self):
        self.secret.locations.add(self.location)

        response = self.remove_modal("location", self.location.pk)

        self.assertEqual(
            self.remove_options(response),
            {
                "fate": "unassigned",
                "offer_here": True,
                "offer_plot": True,
                "offer_delete": True,
                "other_parts": 1,
            },
        )
        self.assertContains(response, "?scope=plot")
        self.assertContains(response, "?scope=delete")

    def test_remove_modal_is_for_the_game_master_and_linked_items_only(self):
        self.assertEqual(
            self.remove_modal(
                "location", self.location.pk, user=self.player
            ).status_code,
            403,
        )
        self.assertEqual(self.remove_modal("foe", self.foe.pk).status_code, 404)
        self.assertEqual(self.remove_modal("spell", self.foe.pk).status_code, 404)
        self.client.logout()
        response = self.client.get(
            self.link_url(
                "plots:remove_plot_element_link_modal", "location", self.location.pk
            )
        )
        self.assertEqual(response.status_code, 302)

        # Only the game master changes visibility and removes links.
        urls = (
            reverse(
                "plots:plot_element_visibility",
                kwargs={"pk": self.secret.pk, "action": "toggle"},
            ),
            self.link_url(
                "plots:plot_element_link_visibility", "npc", self.npc.pk, self.secret
            ),
            self.link_url(
                "plots:remove_plot_element_link", "npc", self.npc.pk, self.secret
            ),
            self.object_visibility_url("npc", self.npc.pk),
        )
        for url in urls:
            for user in (self.player, self.stranger):
                with self.subTest(url=url, user=user):
                    self.client.force_login(user)
                    self.assertEqual(
                        self.client.post(url, {"scope": "delete"}).status_code, 403
                    )
            with self.subTest(url=url, user="anonymous"):
                self.client.logout()
                self.assertEqual(self.client.post(url).status_code, 302)
        self.secret.refresh_from_db()
        self.assertFalse(self.secret.is_visible)
        self.assertFalse(self.secret.plotelementnpc_set.get().is_visible)
        self.assertTrue(type(self.npc).objects.filter(pk=self.npc.pk).exists())

    def test_part_toggle_reports_the_part_and_its_ancestors(self):
        response = self.post_visibility(self.game_master, "toggle", self.secret)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "status": "ok",
                "element_id": self.secret.pk,
                "is_visible": True,
                "parts": {
                    str(self.secret.pk): "visible",
                    str(self.chapter.pk): "visible",
                },
            },
        )
        self.secret.refresh_from_db()
        self.assertTrue(self.secret.is_visible)
        self.assertFalse(
            self.post_visibility(self.game_master, "toggle", self.secret).json()[
                "is_visible"
            ]
        )

        PlotElement.objects.filter(pk=self.chapter.pk).update(is_visible=False)
        clue = PlotElement.objects.create(
            plot=self.plot, parent=self.secret, name="Clue"
        )
        sibling = PlotElement.objects.create(
            plot=self.plot, parent=self.chapter, name="Sibling"
        )

        shown = self.post_visibility(self.game_master, "toggle", clue).json()
        hidden = self.post_visibility(self.game_master, "toggle", clue).json()

        self.assertEqual(
            shown["parts"],
            {
                str(clue.pk): "visible",
                str(self.secret.pk): "title-only",
                str(self.chapter.pk): "title-only",
            },
        )
        self.assertEqual(
            hidden["parts"],
            {
                str(clue.pk): "hidden",
                str(self.secret.pk): "hidden",
                str(self.chapter.pk): "hidden",
            },
        )
        self.assertNotIn(str(sibling.pk), shown["parts"])


class PlotContentPickerTests(TestCase):
    """The sidebars that add NPCs, foes, locations and handouts to a plot part."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("picker-gm")
        cls.player = User.objects.create_user("picker-player")
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        campaign = Campaign.objects.create(
            name="Picker campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        cls.plot = Plot.objects.create(
            name="Picker plot",
            epoch_extension=epoch,
            world_extension=world,
            created_by=cls.game_master,
            campaign=campaign,
        )
        cls.chapter = PlotElement.objects.create(plot=cls.plot, name="Chapter")
        cls.other = PlotElement.objects.create(plot=cls.plot, name="Other part")
        pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")
        lineage = Lineage.objects.create(name_de="Human")

        def character(name, **kwargs):
            return Character.objects.create(
                name=name,
                pronoun=pronoun,
                lineage=lineage,
                currency_map=currency,
                created_by=cls.game_master,
                **kwargs,
            )

        cls.plot_npc = character("Innkeeper", plot=cls.plot)
        cls.other.npc.add(cls.plot_npc)
        cls.own_characters = [character(f"Hero {n}") for n in range(6)]
        cls.mill = Location.objects.create(
            plot=cls.plot, name="Old mill", description="A ruin"
        )
        cls.other.locations.add(cls.mill)
        cls.letter = Handout.objects.create(
            plot=cls.plot, name="Letter", description="Sealed"
        )
        cls.chapter.handouts.add(cls.letter)

    def setUp(self):
        self.client.force_login(self.game_master)

    def test_npc_picker_splits_plot_npcs_from_own_characters(self):
        response = self.client.get(
            reverse("plots:select_plot_npc", kwargs={"pk": self.chapter.pk})
        )

        content = response.content.decode()
        self.assertLess(content.index("Innkeeper"), content.index("Hero 0"))
        self.assertContains(
            response,
            reverse(
                "plots:assign_plot_npc",
                kwargs={"pk": self.chapter.pk, "character_pk": self.plot_npc.pk},
            ),
        )
        self.assertContains(
            response,
            reverse(
                "plots:add_plot_npc",
                kwargs={
                    "pk": self.chapter.pk,
                    "character_pk": self.own_characters[0].pk,
                },
            ),
        )
        # 7 rows: long enough for the filter; every row has the same avatar box.
        self.assertContains(response, 'class="plot-picker-search"')
        self.assertContains(response, 'class="plot-picker-avatar"', count=7)
        self.assertNotContains(response, "silhouette")

    def test_npc_picker_searches_and_pages_on_the_server(self):
        from django.contrib.auth.models import User

        from apps.characters.models import Character

        url = reverse("plots:select_plot_npc", kwargs={"pk": self.chapter.pk})
        stranger = User.objects.create_user("picker-stranger")
        Character.objects.create(
            name="Hero of a stranger",
            pronoun=self.own_characters[0].pronoun,
            lineage=self.own_characters[0].lineage,
            currency_map=self.own_characters[0].currency_map,
            created_by=stranger,
        )
        with patch("apps.plots.pickers.PAGE_SIZE", 4):
            # The first page of each group, and a way to the next one.
            response = self.client.get(url)
            own = response.context["picker"].group("own-characters")
            self.assertEqual(
                [character.name for character in own.page.rows],
                ["Hero 0", "Hero 1", "Hero 2", "Hero 3"],
            )
            self.assertContains(response, "group=own-characters&amp;offset=4")
            self.assertEqual(response.context["picker"].total, 7)

            response = self.client.get(url, {"group": "own-characters", "offset": 4})

            self.assertTemplateUsed(response, "plots/sidebar/_picker_rows.html")
            page = response.context["page"]
            self.assertEqual(
                [character.name for character in page.rows], ["Hero 4", "Hero 5"]
            )
            self.assertFalse(page.has_more)
            self.assertEqual(self.client.get(url, {"group": "spells"}).status_code, 404)

        # The search answers with the results only, beyond the first page and
        # never with other users' characters.
        for query, names in (
            ("hero 5", ["Hero 5"]),
            ("HERO", [f"Hero {n}" for n in range(6)]),
            ("inn", ["Innkeeper"]),
            ("stranger", []),
        ):
            with self.subTest(query=query):
                response = self.client.get(url, {"q": query})
                self.assertTemplateUsed(response, "plots/sidebar/_picker_results.html")
                picker = response.context["picker"]
                found = [row.name for group in picker.groups for row in group.page.rows]
                self.assertEqual(found, names)
                self.assertEqual(picker.match_count, len(names))

        # A "Create new" error re-renders the picker from the POST-only create
        # view; its search and "Show more" still ask the picker's own URL.
        response = self.client.post(
            reverse("plots:create_plot_npc", kwargs={"pk": self.chapter.pk}),
            {"name": ""},
        )
        self.assertTrue(response.context["form"].errors)
        self.assertEqual(response.context["picker"].url, url)

    def test_material_sidebars_assign_create_and_edit(self):
        create_location = reverse(
            "plots:create_location", kwargs={"plot_element_pk": self.chapter.pk}
        )
        # The location picker offers the plot's other locations ...
        response = self.client.get(create_location)
        self.assertTemplateUsed(response, "plots/sidebar/select_material.html")
        self.assertEqual(list(response.context["existing"]), [self.mill])
        # ... the handout picker leaves out the handouts of this part.
        response = self.client.get(
            reverse("plots:create_handout", kwargs={"plot_element_pk": self.chapter.pk})
        )
        self.assertNotIn(self.letter, response.context["existing"])
        self.assertEqual(active_picker_tab(response), "create")
        # An invalid new location stays in the sidebar with its errors ...
        response = self.client.post(create_location, {"name": "", "description": ""})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "plots/sidebar/select_material.html")
        self.assertTrue(response.context["form"].errors["name"])
        # ... a valid one is created in the part.
        response = self.client.post(
            create_location, {"name": "Cave", "description": "Dark"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.chapter.locations.filter(name="Cave").exists())

        # The edit sidebar offers saving and removing.
        response = self.client.get(
            reverse(
                "plots:update_handout",
                kwargs={"plot_element_pk": self.chapter.pk, "pk": self.letter.pk},
            )
        )

        self.assertTemplateUsed(response, "plots/sidebar/edit_material.html")
        self.assertContains(
            response,
            reverse(
                "plots:delete_handout",
                kwargs={"plot_element_pk": self.chapter.pk, "pk": self.letter.pk},
            ),
        )

        # The pickers stay closed to players.
        self.client.force_login(self.player)
        for name, kwargs in (
            ("plots:select_plot_npc", {"pk": self.chapter.pk}),
            ("plots:select_plot_foe", {"pk": self.chapter.pk}),
            ("plots:create_location", {"plot_element_pk": self.chapter.pk}),
            ("plots:create_handout", {"plot_element_pk": self.chapter.pk}),
        ):
            with self.subTest(url=name):
                response = self.client.get(reverse(name, kwargs=kwargs))
                self.assertEqual(response.status_code, 403)


class OwnPlotTestCase(TestCase):
    """A campaign with an own plot, its game master, a player and a stranger."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap, CurrencyMapUnit
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("kickoff-gm")
        cls.player = User.objects.create_user("kickoff-player")
        cls.stranger = User.objects.create_user("kickoff-stranger")
        cls.staff = User.objects.create_user("kickoff-staff", is_staff=True)
        cls.currency = CurrencyMap.objects.create(name="Kickoff coins")
        CurrencyMapUnit.objects.create(
            currency_map=cls.currency, name_en="Coin", value=1, is_common=True
        )
        cls.epoch = Extension.objects.create(
            name_en="Epoch", identifier="kickoff-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_en="World", identifier="kickoff-world", type="w"
        )
        cls.extension = Extension.objects.create(
            name_en="Ghosts", identifier="kickoff-ghosts", type="x"
        )
        cls.pronoun = Pronoun.objects.create(nominative_en="they", dative_en="them")
        cls.lineage = Lineage.objects.create(name_en="Human")
        cls.Campaign = Campaign
        cls.Character = Character
        cls.campaign, cls.plot = cls.make_campaign("Moor")
        Character.objects.create(
            name="Hero",
            created_by=cls.player,
            campaign=cls.campaign,
            pronoun=cls.pronoun,
            lineage=cls.lineage,
            currency_map=cls.currency,
        )

    @classmethod
    def make_campaign(cls, name):
        campaign = cls.Campaign.objects.create(
            name=name,
            created_by=cls.game_master,
            world_extension=cls.world,
            epoch_extension=cls.epoch,
            currency_map=cls.currency,
        )
        campaign.extensions.add(cls.extension)
        plot = Plot.objects.create(
            name=name,
            player_abstract="Old premise",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.game_master,
            campaign=campaign,
        )
        return campaign, plot

    def setUp(self):
        self.client.force_login(self.game_master)

    def plot_view(self, plot=None, query=""):
        plot = plot or self.plot
        url = reverse(
            "plots:xhr_campaign_plot_view",
            kwargs={"campaign_pk": plot.campaign_id, "plot_pk": plot.pk},
        )
        return self.client.get(url + query, HTTP_ACCEPT_LANGUAGE="en")


class PlotKickoffTests(OwnPlotTestCase):
    """An own plot starts with the kickoff wizard instead of a hint element."""

    def kickoff(self, data, plot=None):
        plot = plot or self.plot
        return self.client.post(
            reverse("plots:plot_kickoff", kwargs={"plot_pk": plot.pk}),
            data,
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def test_each_structure_creates_its_chapters_with_the_location_and_npcs(self):
        from apps.plots.kickoff import STRUCTURES

        for key, structure in STRUCTURES.items():
            with self.subTest(structure=key):
                campaign, plot = self.make_campaign(f"Campaign {key}")

                response = self.kickoff(
                    {
                        "structure": key,
                        "location_name": "Old mill",
                        "location_description": "Creaking wheels.",
                        "npc_0_name": "Grey lady",
                        "npc_0_role": "Antagonist",
                        "npc_0_note": "Wants her ring back.",
                        "npc_2_name": "Miller",
                    },
                    plot=plot,
                )

                self.assertRedirects(
                    response,
                    campaign.get_absolute_url(),
                    fetch_redirect_response=False,
                )
                chapters = list(plot.plotelement_set.filter(parent=None))
                self.assertEqual(
                    [chapter.name for chapter in chapters],
                    [str(part.name) for part in structure.chapters],
                )
                self.assertTrue(all(chapter.gm_notes for chapter in chapters))
                self.assertFalse(any(chapter.is_visible for chapter in chapters))
                first = chapters[0]
                location = first.plotelementlocation_set.get()
                self.assertEqual(location.location.name, "Old mill")
                self.assertFalse(location.is_visible)
                links = first.plotelementnpc_set.order_by("character__name")
                self.assertEqual(
                    [link.character.name for link in links], ["Grey lady", "Miller"]
                )
                self.assertFalse(any(link.is_visible for link in links))
                for link in links:
                    self.assertEqual(link.character.plot, plot)
                    self.assertEqual(link.character.npc_campaign, campaign)
                self.assertEqual(
                    links[0].character.description,
                    "**Antagonist**\n\nWants her ring back.",
                )
                children = list(first.children.all())
                if structure.location_as_part:
                    self.assertEqual([child.name for child in children], ["Old mill"])
                    self.assertEqual(children[0].locations.get(), location.location)
                else:
                    self.assertEqual(children, [])

    def test_the_hook_updates_the_plot_texts(self):
        self.kickoff(
            {
                "name": "The grey lady",
                "player_abstract": "A ghost on the moor.",
                "gm_description": "She was murdered.",
                "structure": "three_acts",
            }
        )

        self.plot.refresh_from_db()
        self.assertEqual(
            (self.plot.name, self.plot.player_abstract, self.plot.gm_description),
            ("The grey lady", "A ghost on the moor.", "She was murdered."),
        )
        names = list(
            self.plot.plotelement_set.filter(parent=None)
            .order_by("ordering")
            .values_list("name", flat=True)
        )
        self.assertEqual(names, ["Setup", "Confrontation", "Finale"])

        # Every step may stay empty.
        _campaign, plot = self.make_campaign("Empty steps")
        response = self.kickoff({}, plot=plot)
        self.assertEqual(response.status_code, 302)
        plot.refresh_from_db()
        self.assertEqual(plot.name, "Empty steps")
        self.assertEqual(plot.player_abstract, "Old premise")
        chapter = plot.plotelement_set.get()
        self.assertEqual(chapter.name, "Chapter one")
        self.assertFalse(chapter.locations.exists())
        self.assertFalse(chapter.npc.exists())

    def test_invalid_input_creates_nothing_and_opens_the_step_with_the_error(self):
        locations = Location.objects.count()
        npcs = self.Character.objects.count()

        response = self.kickoff(
            {
                "name": "Renamed",
                "location_description": "A place without a name",
                "npc_1_role": "Ally",
                "structure": "five_rooms",
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-step="2"')
        self.assertContains(response, "Give the location a name")
        self.assertContains(response, "Give the NPC a name")
        self.assertContains(response, 'value="five_rooms"\n                 checked')
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.name, "Moor")
        self.assertFalse(self.plot.plotelement_set.exists())
        self.assertEqual(Location.objects.count(), locations)
        self.assertEqual(self.Character.objects.count(), npcs)

    def test_a_failing_npc_rolls_everything_back(self):
        with patch("apps.plots.kickoff.create_quick_npc", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.kickoff({"location_name": "Mill", "npc_0_name": "Miller"})

        self.assertFalse(self.plot.plotelement_set.exists())
        self.assertFalse(Location.objects.filter(name="Mill").exists())

    def test_only_the_game_master_kicks_off_an_own_plot_once(self):
        for user in (self.player, self.stranger):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.kickoff({}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.kickoff({}).status_code, 302)
        self.assertFalse(self.plot.plotelement_set.exists())
        # Master plots are never kicked off.
        master = Plot.objects.create(
            name="Empty master",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            created_by=self.staff,
        )
        self.client.force_login(self.staff)
        self.assertEqual(self.kickoff({}, plot=master).status_code, 404)

        # A plot with chapters is not kicked off again.
        self.client.force_login(self.game_master)
        PlotElement.objects.create(plot=self.plot, name="Act one")

        self.assertEqual(self.kickoff({}).status_code, 409)
        self.assertEqual(self.plot.plotelement_set.count(), 1)

    def test_only_the_game_master_creates_an_own_plot_and_only_once(self):
        from apps.rules.models import Extension

        extension = Extension.objects.create(
            name_de="Own plot extension", identifier="own_plot_ext", type="x"
        )
        campaign = self.Campaign.objects.create(
            name="Guarded campaign",
            created_by=self.game_master,
            world_extension=self.world,
            epoch_extension=self.epoch,
            currency_map=self.currency,
        )
        campaign.extensions.add(extension)
        url = reverse("plots:create_own_plot", kwargs={"campaign_pk": campaign.pk})
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertFalse(Plot.objects.filter(campaign=campaign).exists())

        self.client.force_login(self.game_master)
        self.assertEqual(self.client.post(url).status_code, 200)
        # It takes the campaign's name, epoch and extensions, without a hint element.
        plot = Plot.objects.get(campaign=campaign)
        self.assertEqual(plot.name, "Guarded campaign")
        self.assertEqual(plot.epoch_extension, self.epoch)
        self.assertEqual(plot.world_extension, self.world)
        self.assertEqual(list(plot.extensions.all()), [extension])
        self.assertFalse(plot.plotelement_set.exists())
        self.assertEqual(self.client.post(url).status_code, 409)
        self.assertEqual(Plot.objects.filter(campaign=campaign).count(), 1)

    def test_quick_npc_belongs_to_the_plot_and_its_game_master(self):
        from apps.characters.models import CharacterSkill
        from apps.plots.npcs import create_quick_npc
        from apps.rules.models import (
            Lineage,
            Skill,
            Template,
            TemplateCategory,
            TemplateModifier,
        )

        # The lizard's base is 10 and its lineage template adds 1.
        scales = Template.objects.create(
            name_en="Scales",
            category=TemplateCategory.objects.create(name_en="Lineage"),
        )
        TemplateModifier.objects.create(
            template=scales, aspect="base_max_health", aspect_modifier=1
        )
        lizard = Lineage.objects.create(
            name_en="Lizard Folk", npc_only=True, base_max_health=10
        )
        scales.variant_of = lizard
        scales.save()
        elf = Lineage.objects.create(name_en="Elf")
        for lineage in (lizard, elf):
            lineage.extensions.add(self.world)
        element = PlotElement.objects.create(plot=self.plot, name="Scene")

        npc = create_quick_npc(
            self.plot, self.game_master, "Innkeeper", role="Informant", element=element
        )

        self.assertEqual(npc.plot, self.plot)
        self.assertIsNone(npc.campaign)
        self.assertEqual(npc.npc_campaign, self.campaign)
        self.assertEqual(npc.created_by, self.game_master)
        self.assertEqual(npc.currency_map, self.currency)
        self.assertEqual(npc.description, "**Informant**")
        self.assertFalse(npc.may_appear_on_start_page)
        self.assertCountEqual(
            npc.extensions.all(), [self.world, self.epoch, self.extension]
        )
        self.assertEqual(
            CharacterSkill.objects.filter(character=npc).count(), Skill.objects.count()
        )
        self.assertEqual(npc.charactercurrency_set.get().quantity, 0)
        self.assertTrue(npc.may_edit(self.game_master))
        self.assertFalse(npc.may_edit(self.player))
        self.assertFalse(element.plotelementnpc_set.get(character=npc).is_visible)
        # It defaults to a playable lineage.
        self.assertEqual(npc.lineage, elf)
        lizard_npc = create_quick_npc(
            self.plot, self.game_master, "Scaled one", lineage=lizard
        )
        self.assertEqual(lizard_npc.lineage, lizard)
        # It starts at full health, its lineage template's bonus included.
        lizard_npc.refresh_from_db()
        self.assertEqual((lizard_npc.health, lizard_npc.max_health), (11, 11))


class QuickNpcVariantTests(OwnPlotTestCase):
    """A lineage with several variants on offer needs a choice."""

    def variants(self, lineage, *names, **fields):
        from apps.rules.models import Template, TemplateCategory

        category = TemplateCategory.objects.create(name_en="Models")
        found = []
        for name in names:
            template = Template.objects.create(
                name_en=name, category=category, variant_of=lineage, **fields
            )
            template.extensions.add(self.world)
            found.append(template)
        return found

    def test_the_forms_ask_for_the_variant_of_a_lineage_with_several(self):
        from apps.plots.npcs import create_quick_npc
        from apps.rules.models import Lineage

        android, elf = (
            Lineage.objects.create(name_en=name) for name in ("Android", "Elf")
        )
        for lineage in (android, elf):
            lineage.extensions.add(self.world)
        element = PlotElement.objects.create(plot=self.plot, name="Scene")
        [only] = self.variants(elf, "Elf")
        [ghost] = self.variants(android, "House spirit")
        [guard] = self.variants(android, "Guard", npc_only=True)
        self.client.force_login(self.game_master)
        urls = {
            "npc": reverse("plots:create_plot_npc", kwargs={"pk": element.pk}),
            "unassigned": reverse(
                "plots:create_unassigned_npc", kwargs={"plot_pk": self.plot.pk}
            ),
            "pregen": reverse("plots:create_pregen", kwargs={"plot_pk": self.plot.pk}),
        }

        # A player takes a predefined character over: the NPC-only one does not
        # count, and there is nothing to choose.
        form = self.client.get(urls["pregen"]).context["form"]
        self.assertNotIn("variant", form.fields)
        self.client.post(urls["pregen"], {"name": "Ada", "lineage": android.pk})
        self.assertEqual(self.Character.objects.get(name="Ada").variant, ghost)

        [cook] = self.variants(android, "Cook")
        for kind, url in urls.items():
            chosen, refused = (cook, guard) if kind == "pregen" else (guard, only)
            for data in ({}, {"variant": refused.pk}, {"variant": "x"}):
                with self.subTest(kind=kind, data=data):
                    response = self.client.post(
                        url, {"name": kind, "lineage": android.pk, **data}
                    )
                    self.assertTrue(response.context["form"].has_error("variant"))
            self.assertFalse(self.Character.objects.filter(name=kind).exists())
            data = {"name": kind, "lineage": android.pk, "variant": chosen.pk}
            self.assertEqual(self.client.post(url, data).status_code, 302)
            self.assertEqual(self.Character.objects.get(name=kind).variant, chosen)

        # One variant needs no answer, but it is no other lineage's.
        data = {"name": "Lia", "lineage": elf.pk}
        response = self.client.post(urls["npc"], data | {"variant": cook.pk})
        self.assertTrue(response.context["form"].has_error("variant"))
        self.client.post(urls["npc"], data)
        self.assertEqual(self.Character.objects.get(name="Lia").variant, only)
        # Without anybody to ask, the first.
        npc = create_quick_npc(self.plot, self.game_master, "Bo", lineage=android)
        self.assertEqual(npc.variant, ghost)


class PlotLinkDiscoveryTests(OwnPlotTestCase):
    """The NPC sidebar creates quick NPCs in the part."""

    def setUp(self):
        super().setUp()
        self.element = PlotElement.objects.create(plot=self.plot, name="Arrival")

    def create_npc(self, data, element=None):
        element = element or self.element
        return self.client.post(
            reverse("plots:create_plot_npc", kwargs={"pk": element.pk}),
            data,
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def test_creating_an_npc_links_it_to_the_part(self):
        from apps.rules.models import Lineage

        # Only the game master creates NPCs.
        for user in (self.player, self.stranger):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.create_npc({"name": "Spy"}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.create_npc({"name": "Spy"}).status_code, 302)
        self.assertFalse(self.element.npc.exists())
        self.client.force_login(self.game_master)
        # An NPC needs a name.
        characters = self.Character.objects.count()
        response = self.create_npc({"role": "Ally"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors["name"])
        self.assertEqual(self.Character.objects.count(), characters)

        # NPC-only lineages may be chosen.
        lizard = Lineage.objects.create(
            name_de="Echsen", name_en="Lizard Folk", npc_only=True
        )
        lizard.extensions.add(self.world)
        response = self.create_npc(
            {
                "name": "Ferryman",
                "role": "Informant",
                "note": "Knows the river.",
                "lineage": lizard.pk,
            }
        )

        self.assertRedirects(
            response, self.campaign.get_absolute_url(), fetch_redirect_response=False
        )
        link = self.element.plotelementnpc_set.get()
        self.assertFalse(link.is_visible)
        npc = link.character
        self.assertEqual(npc.name, "Ferryman")
        self.assertEqual(npc.lineage, lizard)
        self.assertEqual(npc.plot, self.plot)
        self.assertEqual(npc.npc_campaign, self.campaign)
        self.assertEqual(npc.created_by, self.game_master)
        self.assertEqual(npc.description, "**Informant**\n\nKnows the river.")

        # Staff create NPCs in a master.
        master = Plot.objects.create(
            name="Master",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            created_by=self.staff,
        )
        element = PlotElement.objects.create(plot=master, name="Start")
        self.client.force_login(self.staff)

        response = self.create_npc({"name": "Hermit"}, element=element)

        self.assertRedirects(
            response,
            reverse("curators_desk:master_plot", kwargs={"pk": master.pk}),
            fetch_redirect_response=False,
        )
        npc = element.npc.get()
        self.assertEqual(npc.plot, master)
        self.assertIsNone(npc.npc_campaign)


class PlotPickerTabTests(OwnPlotTestCase):
    """The NPC, location, handout and foe pickers: "Choose" and "Create new" tabs."""

    def setUp(self):
        super().setUp()
        self.element = PlotElement.objects.create(plot=self.plot, name="Arrival")
        self.other = PlotElement.objects.create(plot=self.plot, name="Mill")
        self.client.force_login(self.game_master)

    def get(self, name, **kwargs):
        return self.client.get(reverse(name, kwargs=kwargs), HTTP_ACCEPT_LANGUAGE="en")

    def location_picker(self):
        return self.get("plots:create_location", plot_element_pk=self.element.pk)

    def npc_picker(self):
        return self.get("plots:select_plot_npc", pk=self.element.pk)

    def foe_picker(self, element=None):
        return self.get("plots:select_plot_foe", pk=(element or self.element).pk)

    def make_foe(self, name, **fields):
        from apps.rules.models import Foe, FoeType

        foe_type, _created = FoeType.objects.get_or_create(name_en="Beasts")
        return Foe.objects.create(name_en=name, name_de=name, type=foe_type, **fields)

    def test_nothing_to_choose_opens_create_new(self):
        for response in (
            self.location_picker(),
            self.get("plots:create_handout", plot_element_pk=self.element.pk),
            self.npc_picker(),
        ):
            with self.subTest(response=response.request["PATH_INFO"]):
                self.assertEqual(active_picker_tab(response), "create")
                self.assertContains(response, 'role="tablist"')
                self.assertContains(response, 'aria-selected="true"', count=1)
        # The foe picker opens "Choose" until every foe in scope is linked.
        world_foe = self.make_foe("Wolf")
        world_foe.extensions.add(self.world)
        homebrew = self.make_foe(
            "Moor hag", is_homebrew=True, homebrew_campaign=self.campaign
        )
        self.assertEqual(active_picker_tab(self.foe_picker()), "choose")
        self.element.foes.add(world_foe, homebrew)
        self.assertEqual(active_picker_tab(self.foe_picker()), "create")

    def test_form_errors_open_create_new_even_with_choices(self):
        self.other.locations.add(
            Location.objects.create(plot=self.other.plot, name="Cave", description=".")
        )
        self.other.npc.add(
            self.Character.objects.create(
                name="Ferryman",
                created_by=self.game_master,
                plot=self.plot,
                pronoun=self.pronoun,
                lineage=self.lineage,
                currency_map=self.currency,
            )
        )

        # Something to choose opens "Choose" ...
        self.assertEqual(active_picker_tab(self.location_picker()), "choose")
        self.assertEqual(active_picker_tab(self.npc_picker()), "choose")

        # ... but form errors open "Create new".
        location = self.client.post(
            reverse(
                "plots:create_location", kwargs={"plot_element_pk": self.element.pk}
            ),
            {"name": "", "description": ""},
        )
        npc = self.client.post(
            reverse("plots:create_plot_npc", kwargs={"pk": self.element.pk}),
            {"role": "Ally"},
        )

        for response in (location, npc):
            with self.subTest(response=response.request["PATH_INFO"]):
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "is-invalid")
                self.assertEqual(active_picker_tab(response), "create")


class PlotFoeScopeTests(OwnPlotTestCase):
    """The foe picker offers canon foes of the plot's rules, the campaign's own
    homebrew and the foes the plot already links. The foe assignment accepts
    these and canon foes of other worlds, never other campaigns' homebrew."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from apps.rules.models import Extension, Foe, FoeType

        foe_type = FoeType.objects.create(name_en="Beasts")
        core = Extension.objects.create(
            name_en="Core", identifier="scope-core", type="x", is_mandatory=True
        )
        elsewhere = Extension.objects.create(
            name_en="Elsewhere", identifier="scope-elsewhere", type="w"
        )
        other_campaign, _other_plot = cls.make_campaign("Fen")
        cls.plot.extensions.add(cls.extension)

        def foe(name, *extensions, **fields):
            foe = Foe.objects.create(
                name_en=name, name_de=name, type=foe_type, **fields
            )
            foe.extensions.set(extensions)
            return foe

        cls.canon = [
            foe("Wolf", cls.world),
            foe("Bandit", cls.epoch),
            foe("Ghost", cls.extension),
            foe("Rat", core),
        ]
        cls.aliens = [foe("Sand worm", elsewhere), foe("Stray dog")]
        cls.own_homebrew = foe(
            "Moor hag", is_homebrew=True, homebrew_campaign=cls.campaign
        )
        cls.foreign_homebrew = foe(
            "Fen witch", cls.world, is_homebrew=True, homebrew_campaign=other_campaign
        )
        # Another campaign's homebrew the plot already links, e.g. from the
        # master plot it was copied from.
        cls.linked_homebrew = foe(
            "Bog troll", is_homebrew=True, homebrew_campaign=other_campaign
        )
        PlotElement.objects.create(plot=cls.plot, name="Mill").foes.add(
            cls.linked_homebrew
        )
        cls.master = Plot.objects.create(
            name="Master",
            player_abstract="",
            gm_description="",
            epoch_extension=cls.epoch,
            world_extension=cls.world,
            created_by=cls.staff,
        )
        PlotElement.objects.create(plot=cls.master, name="Mill").foes.add(
            cls.own_homebrew
        )

    def setUp(self):
        super().setUp()
        self.element = PlotElement.objects.create(plot=self.plot, name="Arrival")

    def picker(self, element):
        response = self.client.get(
            reverse("plots:select_plot_foe", kwargs={"pk": element.pk})
        )
        self.assertEqual(response.status_code, 200)
        return set(response.context["picker"].group("foes").all)

    def assign(self, element, foe):
        return self.client.post(
            reverse(
                "plots:assign_plot_foe", kwargs={"pk": element.pk, "foe_pk": foe.pk}
            )
        )

    def test_the_foe_picker_filters_by_role_and_tier(self):
        from apps.rules.models import Foe

        wolf, bandit, ghost, rat = self.canon
        Foe.objects.filter(pk=wolf.pk).update(role="bruiser", tier=2)
        Foe.objects.filter(pk=bandit.pk).update(role="minion", tier=1)
        Foe.objects.filter(pk=ghost.pk).update(role="bruiser", tier=3)
        url = reverse("plots:select_plot_foe", kwargs={"pk": self.element.pk})

        def names(**params):
            response = self.client.get(url, params)
            picker = response.context["picker"]
            return {foe.name for foe in picker.group("foes").page.rows}, response

        for params, found in (
            ({"role": "bruiser"}, {"Wolf", "Ghost"}),
            ({"tier": "1"}, {"Bandit"}),
            ({"role": "bruiser", "tier": "3"}, {"Ghost"}),
            ({"role": "bruiser", "q": "wol"}, {"Wolf"}),
            ({"role": "solo"}, set()),
        ):
            with self.subTest(params=params):
                rows, response = names(**params)
                self.assertEqual(rows, found)
                # A filter alone answers with the results only.
                self.assertTemplateUsed(response, "plots/sidebar/_picker_results.html")
                self.assertTemplateNotUsed(response, "plots/sidebar/select_foe.html")
                # A filter that leaves nothing says so, as a search does.
                self.assertEqual(
                    "plot-picker-no-match" in response.content.decode(),
                    not found,
                )
        # Unknown values are ignored.
        everything = {*(foe.name for foe in self.canon), "Moor hag", "Bog troll"}
        for params in ({"role": "dragon"}, {"tier": "5"}, {"tier": "x"}):
            with self.subTest(params=params):
                self.assertEqual(names(**params)[0], everything)
        # "Show more" keeps the search and the filters; the "Choose" count
        # stays the whole list.
        picker = self.client.get(
            url, {"role": "bruiser", "tier": "2", "q": "w"}
        ).context["picker"]
        self.assertEqual(picker.query, "q=w&role=bruiser&tier=2")
        self.assertTrue(picker.is_narrowed)
        self.assertEqual(picker.total, len(everything))
        self.assertEqual(
            [(f.param, f.value) for f in picker.filters],
            [("role", "bruiser"), ("tier", 2)],
        )

    def test_the_foe_picker_and_the_assignment_follow_the_plot_scope(self):
        # The picker lists canon, own and linked foes only.
        self.assertEqual(
            self.picker(self.element),
            {*self.canon, self.own_homebrew, self.linked_homebrew},
        )
        # The search finds only foes in scope.
        url = reverse("plots:select_plot_foe", kwargs={"pk": self.element.pk})
        for query, found in (("wolf", ["Wolf"]), ("fen witch", []), ("sand", [])):
            with self.subTest(query=query):
                picker = self.client.get(url, {"q": query}).context["picker"]
                self.assertEqual(
                    [foe.name for foe in picker.group("foes").page.rows], found
                )
        # Foreign homebrew is refused by id.
        self.assertEqual(
            self.assign(self.element, self.foreign_homebrew).status_code, 404
        )
        self.assertFalse(self.element.foes.exists())
        # Foes in scope and canon foes out of scope may be assigned.
        allowed = [*self.canon, self.own_homebrew, self.linked_homebrew, *self.aliens]
        for foe in allowed:
            with self.subTest(foe=foe.name):
                self.assertEqual(self.assign(self.element, foe).status_code, 200)
        self.assertEqual(set(self.element.foes.all()), set(allowed))

        # A master plot has no campaign homebrew but keeps its links.
        self.client.force_login(self.staff)
        element = PlotElement.objects.create(plot=self.master, name="Arrival")
        # The master plot has no extensions, so the Ghost is out of its scope.
        canon = {foe for foe in self.canon if foe.name != "Ghost"}

        self.assertEqual(self.picker(element), {*canon, self.own_homebrew})
        for foe in (self.foreign_homebrew, self.linked_homebrew):
            with self.subTest(foe=foe.name):
                self.assertEqual(self.assign(element, foe).status_code, 404)
        self.assertEqual(self.assign(element, self.own_homebrew).status_code, 200)

    def test_a_foe_hidden_in_the_world_is_offered_only_where_it_is_linked(self):
        from apps.rules.models import Foe

        bandit, sand_worm = self.canon[1], self.aliens[0]
        bandit.hidden_in_worlds.add(self.world)
        abroad = self.Campaign.objects.create(
            name="Dunes",
            created_by=self.game_master,
            world_extension=sand_worm.extensions.get(),
            epoch_extension=self.epoch,
            currency_map=self.currency,
        )

        # Another world with the same epoch still offers it.
        self.assertNotIn(bandit, self.picker(self.element))
        self.assertNotIn(bandit, Foe.objects.for_plot(self.master))
        self.assertNotIn(bandit, Foe.objects.for_campaign(self.campaign))
        self.assertIn(bandit, Foe.objects.for_campaign(abroad))
        self.assertIn(bandit, Foe.objects.for_plot(abroad.get_or_create_plot()))

        # By id it may still be linked, and then it keeps its place.
        self.assertEqual(self.assign(self.element, bandit).status_code, 200)
        self.assertIn(bandit, self.element.foes.all())
        # The other parts of the plot offer it now, as any foe of the pool.
        ambush = PlotElement.objects.create(plot=self.plot, name="Ambush")
        self.assertIn(bandit, self.picker(ambush))
        self.assertIn(bandit, Foe.objects.for_campaign(self.campaign))
        # Its epoch is the campaign's, so only foes of other rules are reported.
        self.assign(self.element, sand_worm)
        self.assertEqual(
            set(self.campaign.out_of_scope_content()["foes"]),
            {sand_worm, self.linked_homebrew},
        )

    def test_further_epochs_bring_their_foes_to_the_plot_and_its_campaigns(self):
        from apps.rules.models import Extension, Foe

        past = Extension.objects.create(
            name_en="Past", identifier="scope-past", type="e"
        )
        # Not an epoch: ignored, though nothing in the database refuses it.
        stray = Extension.objects.create(
            name_en="Stray", identifier="scope-stray", type="w"
        )
        legionary = Foe.objects.create(name_en="Legionary", type=self.canon[0].type)
        legionary.extensions.add(past)
        nomad = Foe.objects.create(name_en="Nomad", type=self.canon[0].type)
        nomad.extensions.add(stray)
        other_campaign, other_plot = self.make_campaign("Heath")
        plot = Plot.objects.select_related("campaign").get(pk=self.plot.pk)

        def offered():
            """Who offers the legionary: this plot, its campaign, the master,
            the other campaign's plot and the other campaign."""
            return [
                Foe.objects.for_plot(plot).filter(pk=legionary.pk).exists(),
                Foe.objects.for_campaign(self.campaign)
                .filter(pk=legionary.pk)
                .exists(),
                Foe.objects.for_plot(self.master).filter(pk=legionary.pk).exists(),
                Foe.objects.for_plot(other_plot).filter(pk=legionary.pk).exists(),
                Foe.objects.for_campaign(other_campaign)
                .filter(pk=legionary.pk)
                .exists(),
            ]

        # Without further epochs, as before: nobody offers it, and on the
        # plot it is out of the campaign's scope.
        self.assertEqual(offered(), [False] * 5)
        plot.foes.add(legionary)
        self.assertIn(legionary, self.campaign.out_of_scope_content()["foes"])
        plot.foes.remove(legionary)

        # Only the plots with the epoch and their campaign offer it.
        plot.epoch_extensions.add(past, stray)
        self.master.epoch_extensions.add(past)
        self.assertEqual(offered(), [True, True, True, False, False])
        self.assertNotIn(nomad, Foe.objects.for_plot(plot))
        self.assertNotIn(nomad, Foe.objects.for_campaign(self.campaign))
        plot.foes.add(legionary)
        self.assertNotIn(legionary, self.campaign.out_of_scope_content()["foes"])
        # The characters keep the campaign's one epoch.
        self.assertNotIn(past, self.campaign.rule_extensions())

        # One query per scoped list, as before.
        for scope in (
            lambda: Foe.objects.for_plot(plot),
            lambda: Foe.objects.for_campaign(plot.campaign),
            lambda: self.campaign.out_of_scope_content()["foes"],
        ):
            with self.assertNumQueries(1):
                list(scope())

        # Copies keep them: a master made from the campaign plot, and the
        # campaign plot made from that master.
        master = plot.clone(master=True)
        self.assertEqual(set(master.epoch_extensions.all()), {past, stray})
        adopting = self.Campaign.objects.create(
            name="Barrow",
            created_by=self.game_master,
            world_extension=self.world,
            epoch_extension=self.epoch,
            currency_map=self.currency,
        )
        copy = master.clone(campaign=adopting)
        self.assertEqual(set(copy.epoch_extensions.all()), {past, stray})
        copy.foes.remove(legionary)
        self.assertIn(legionary, Foe.objects.for_campaign(adopting))

        # The campaign moving to that epoch takes it out of the further ones.
        adopting.epoch_extension = past
        adopting.save(update_fields=["epoch_extension"])
        adopting.sync_plot_scope()
        copy.refresh_from_db()
        self.assertEqual(copy.epoch_extension, past)
        self.assertEqual(list(copy.epoch_extensions.all()), [stray])

    def test_the_admin_leaves_the_plots_own_epoch_out_of_its_further_ones(self):
        from django.forms import modelform_factory

        from apps.plots.admin import PlotAdminForm
        from apps.rules.models import Extension

        past = Extension.objects.create(
            name_en="Past", identifier="admin-past", type="e"
        )
        own = self.plot.epoch_extension
        form = modelform_factory(
            Plot, form=PlotAdminForm, fields=["epoch_extension", "epoch_extensions"]
        )(
            {"epoch_extension": own.pk, "epoch_extensions": [own.pk, past.pk]},
            instance=self.plot,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(list(self.plot.epoch_extensions.all()), [past])


class PlotInlineFieldTests(TestCase):
    """One field at a time, saved by ``inline_edit.js`` from the plot editors."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage
        from apps.worlds.models import World

        cls.game_master = User.objects.create_user("field-gm")
        cls.player = User.objects.create_user("field-player")
        cls.staff = User.objects.create_user("field-staff", is_staff=True)
        cls.epoch = Extension.objects.create(
            name_de="Epoch", identifier="field-epoch", type="e"
        )
        cls.other_epoch = Extension.objects.create(
            name_de="Other epoch", identifier="field-other-epoch", type="e"
        )
        cls.world = Extension.objects.create(
            name_de="World", identifier="field-world", type="w"
        )
        cls.other_world = Extension.objects.create(
            name_de="Other world", identifier="field-other-world", type="w"
        )
        # Masters may only move into a master world's extension.
        World.objects.create(
            name_de="Other world",
            brand_name_de="Other world",
            slug="field-other-world",
            extension=cls.other_world,
            is_master_world=True,
        )
        cls.extension = Extension.objects.create(
            name_de="Magic", identifier="field-magic", type="x"
        )
        cls.other_extension = Extension.objects.create(
            name_de="Machines", identifier="field-machines", type="x"
        )
        cls.mandatory = Extension.objects.create(
            name_de="Core", identifier="field-core", type="x", is_mandatory=True
        )
        currency = CurrencyMap.objects.create(name="Coins")

        def campaign(name, owner):
            return Campaign.objects.create(
                name=name,
                created_by=owner,
                world_extension=cls.world,
                epoch_extension=cls.epoch,
                currency_map=currency,
            )

        cls.plot_fields = {
            "player_abstract": "Old abstract",
            "gm_description": "Old description",
            "epoch_extension": cls.epoch,
            "world_extension": cls.world,
        }
        cls.campaign = campaign("Field campaign", cls.game_master)
        cls.plot = Plot.objects.create(
            name="Field plot",
            created_by=cls.game_master,
            campaign=cls.campaign,
            **cls.plot_fields,
        )
        cls.element = PlotElement.objects.create(
            plot=cls.plot, name="Start", player_summary="Old summary"
        )
        Character.objects.create(
            name="Hero",
            created_by=cls.player,
            campaign=cls.campaign,
            pronoun=Pronoun.objects.create(nominative_de="they", dative_de="them"),
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=currency,
        )
        other_plot = Plot.objects.create(
            name="Other plot",
            created_by=cls.player,
            campaign=campaign("Other campaign", cls.player),
            **cls.plot_fields,
        )
        cls.other_element = PlotElement.objects.create(plot=other_plot, name="Other")
        cls.master = Plot.objects.create(
            name="Master", created_by=cls.staff, **cls.plot_fields
        )
        cls.master_element = PlotElement.objects.create(plot=cls.master, name="Hall")

    def setUp(self):
        self.client.force_login(self.game_master)

    def save_plot_field(self, plot, field, *values, **extra):
        data = {"field": field, **extra}
        if values:
            data["value"] = list(values) if len(values) > 1 else values[0]
        return self.client.post(
            reverse("plots:inline_plot_field", kwargs={"pk": plot.pk}), data
        )

    def save_element_field(self, element, field, value):
        return self.client.post(
            reverse("plots:inline_plot_element_field", kwargs={"pk": element.pk}),
            {"field": field, "value": value},
        )

    def test_invalid_fields_and_foreign_plots_are_refused(self):
        # A campaign plot has no master fields.
        for field, value in [
            ("epoch_extension", self.other_epoch.pk),
            ("language", "de"),
            ("extensions", self.extension.pk),
            ("image", ""),
        ]:
            with self.subTest(field=field):
                self.assertEqual(
                    self.save_plot_field(self.plot, field, str(value)).status_code,
                    400,
                )
        # Missing or unknown fields are rejected.
        for field in ("", "campaign", "created_by", "is_homebrew", "world_extension"):
            with self.subTest(field=field):
                response = self.save_plot_field(
                    self.plot, field, str(self.other_world.pk)
                )

                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        response = self.save_element_field(self.element, "plot", str(self.master.pk))
        self.assertEqual(response.status_code, 400)
        # An empty name is rejected.
        for value in ("", "   "):
            with self.subTest(value=value):
                response = self.save_plot_field(self.plot, "name", value)

                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.json()["error"])
        response = self.save_element_field(self.element, "name", "")
        self.assertEqual(response.status_code, 400)
        # Unknown ids are not found.
        response = self.client.post(
            reverse("plots:inline_plot_field", kwargs={"pk": 0}),
            {"field": "name", "value": "x"},
        )
        self.assertEqual(response.status_code, 404)

        # The game master may not save another campaign's element or a master ...
        responses = [
            self.save_element_field(self.other_element, "name", "Taken"),
            self.save_element_field(self.master_element, "name", "Taken"),
            self.save_plot_field(self.master, "name", "Taken"),
        ]
        self.assertEqual([response.status_code for response in responses], [403] * 3)
        self.other_element.refresh_from_db()
        self.assertEqual(self.other_element.name, "Other")
        # ... players may not save the campaign's plot, visitors are sent to the login.
        self.client.force_login(self.player)
        self.assertEqual(
            self.save_plot_field(self.plot, "name", "Taken").status_code, 403
        )
        self.assertEqual(
            self.save_element_field(self.element, "name", "Taken").status_code, 403
        )
        self.client.logout()
        self.assertEqual(
            self.save_plot_field(self.plot, "name", "Taken").status_code, 302
        )

        self.plot.refresh_from_db()
        self.element.refresh_from_db()
        self.assertEqual(self.plot.name, "Field plot")
        self.assertEqual(self.plot.world_extension, self.world)
        self.assertEqual(self.element.name, "Start")
        self.assertEqual(self.element.plot, self.plot)

    def test_saving_a_field_answers_its_value_and_markup(self):
        # The game master saves a plot text and gets its markup.
        response = self.save_plot_field(self.plot, "player_abstract", "A **dark** inn")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["value"], "A **dark** inn")
        self.assertIn("<strong>dark</strong>", response.json()["html"])
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.player_abstract, "A **dark** inn")
        self.assertEqual(self.plot.gm_description, "Old description")
        # Saving one field leaves the others alone.
        stale = Plot.objects.get(pk=self.plot.pk)
        Plot.objects.filter(pk=self.plot.pk).update(gm_description="Changed meanwhile")
        self.save_plot_field(stale, "player_abstract", "New abstract")
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.gm_description, "Changed meanwhile")
        # Texts may be emptied, the name is answered escaped.
        response = self.save_plot_field(self.plot, "gm_description", "")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"value": "", "html": ""})
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.gm_description, "")
        response = self.save_plot_field(self.plot, "name", "Fire & <b>ice</b>")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "value": "Fire & <b>ice</b>",
                "html": "Fire &amp; &lt;b&gt;ice&lt;/b&gt;",
            },
        )

        # The same for element fields.
        cases = [
            ("name", "Arrival", "Arrival"),
            ("player_summary", "_Rain_", "<em>Rain</em>"),
            ("gm_notes", "Secret", "<p>Secret</p>"),
        ]
        for field, value, html in cases:
            with self.subTest(field=field):
                response = self.save_element_field(self.element, field, value)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["value"], value)
                self.assertIn(html, response.json()["html"])
        self.element.refresh_from_db()
        self.assertEqual(
            (self.element.name, self.element.player_summary, self.element.gm_notes),
            ("Arrival", "_Rain_", "Secret"),
        )
        response = self.save_element_field(self.element, "player_summary", "")
        self.assertEqual(response.status_code, 200)
        self.element.refresh_from_db()
        self.assertEqual(self.element.player_summary, "")

        # Staff save master metadata.
        self.client.force_login(self.staff)

        world = self.save_plot_field(
            self.master, "world_extension", str(self.other_world.pk)
        )
        epoch = self.save_plot_field(
            self.master, "epoch_extension", str(self.other_epoch.pk)
        )
        language = self.save_plot_field(self.master, "language", "de")

        self.assertEqual(
            world.json(), {"value": self.other_world.pk, "html": "Other world"}
        )
        self.assertEqual(
            epoch.json(), {"value": self.other_epoch.pk, "html": "Other epoch"}
        )
        self.assertEqual(language.json()["value"], "de")
        self.master.refresh_from_db()
        self.assertEqual(
            (
                self.master.world_extension,
                self.master.epoch_extension,
                self.master.language,
            ),
            (self.other_world, self.other_epoch, "de"),
        )

    def test_master_metadata_must_be_a_valid_choice(self):
        self.client.force_login(self.staff)
        cases = [
            ("world_extension", str(self.other_epoch.pk)),
            ("world_extension", ""),
            ("epoch_extension", str(self.world.pk)),
            ("language", "xx"),
            ("extensions", str(self.mandatory.pk)),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                response = self.save_plot_field(self.master, field, value)

                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.json()["error"])
        self.master.refresh_from_db()
        self.assertEqual(self.master.world_extension, self.world)
        self.assertFalse(self.master.extensions.exists())
        # A broken image is rejected.
        from django.core.files.uploadedfile import SimpleUploadedFile

        broken = SimpleUploadedFile("cover.png", b"not an image", "image/png")
        response = self.save_plot_field(self.master, "image", broken)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()["error"])

    def test_staff_set_and_clear_master_extensions(self):
        self.client.force_login(self.staff)

        response = self.save_plot_field(
            self.master,
            "extensions",
            str(self.extension.pk),
            str(self.other_extension.pk),
        )

        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(
            response.json()["value"], [self.extension.pk, self.other_extension.pk]
        )
        self.assertCountEqual(
            self.master.extensions.all(), [self.extension, self.other_extension]
        )

        response = self.save_plot_field(self.master, "extensions")

        self.assertEqual(response.json(), {"value": [], "html": ""})
        self.assertFalse(self.master.extensions.exists())

    def test_staff_upload_and_remove_master_image(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.table_phasesix.tests.utils import image_bytes

        self.client.force_login(self.staff)
        image = SimpleUploadedFile("cover.png", image_bytes((64, 36)), "image/png")

        response = self.save_plot_field(self.master, "image", image)

        self.assertEqual(response.status_code, 200)
        self.master.refresh_from_db()
        self.assertTrue(self.master.image)
        self.assertEqual(response.json()["value"], self.master.image.url)
        self.assertIn("<img", response.json()["html"])

        response = self.save_plot_field(self.master, "image", "")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["value"], "")
        self.assertIn("plot-thumbnail-sigil", response.json()["html"])
        self.master.refresh_from_db()
        self.assertFalse(self.master.image)


class PlotNpcTestCase(OwnPlotTestCase):
    """A part "Arrival" linking the plot NPC "Ferryman"; "Hero" is the PC."""

    def setUp(self):
        super().setUp()
        self.element = PlotElement.objects.create(plot=self.plot, name="Arrival")
        self.npc = self.make_npc("Ferryman")
        self.element.npc.add(self.npc)
        self.hero = self.Character.objects.get(name="Hero")

    def make_npc(self, name, plot=None):
        return self.Character.objects.create(
            name=name,
            created_by=self.game_master,
            plot=plot or self.plot,
            pronoun=self.pronoun,
            lineage=self.lineage,
            currency_map=self.currency,
        )

    def remove_link(self, kind, object_pk, scope, element=None):
        return self.client.post(
            reverse(
                "plots:remove_plot_element_link",
                kwargs={
                    "pk": (element or self.element).pk,
                    "kind": kind,
                    "object_pk": object_pk,
                },
            ),
            {"scope": scope},
        )

    def register(self, as_player=False):
        url = reverse(
            "plots:xhr_campaign_plot_register",
            kwargs={"campaign_pk": self.campaign.pk, "plot_pk": self.plot.pk},
        )
        return self.client.get(
            f"{url}?as_player=1" if as_player else url, HTTP_ACCEPT_LANGUAGE="en"
        )

    def assert_unassigned(self, kind, item):
        self.assertIn(item, getattr(self.plot, f"unassigned_{kind}s")())


class KeepUnlinkedMaterialTests(PlotNpcTestCase):
    """Unlinking never deletes: NPCs, handouts and locations stay on the plot,
    unassigned. Only removing with ``scope=delete`` deletes."""

    def test_unlinking_the_last_link_keeps_everything(self):
        handout = Handout.objects.create(plot=self.plot, name="Letter", description="-")
        location = Location.objects.create(plot=self.plot, name="Mill", description="-")
        self.element.handouts.add(handout)
        self.element.locations.add(location)

        for kind, item, scope in (
            ("npc", self.npc, "here"),
            ("handout", handout, "plot"),
            ("location", location, "here"),
        ):
            with self.subTest(kind=kind, scope=scope):
                self.assertEqual(
                    self.remove_link(kind, item.pk, scope).status_code, 200
                )
                self.assertTrue(type(item).objects.filter(pk=item.pk).exists())

        self.assertFalse(self.element.npc.exists())
        self.assertEqual(list(self.plot.unassigned_npcs()), [self.npc])
        self.assert_unassigned("handout", handout)
        self.assert_unassigned("location", location)

        # The old delete views only unlink, too.
        handout = Handout.objects.create(plot=self.plot, name="Note", description="-")
        location = Location.objects.create(plot=self.plot, name="Barn", description="-")
        self.element.handouts.add(handout)
        self.element.locations.add(location)
        self.element.npc.add(self.npc)
        element = {"plot_element_pk": self.element.pk}
        for url_name, item in (
            ("plots:delete_handout", handout),
            ("plots:delete_location", location),
            ("plots:delete_plot_npc", self.npc),
        ):
            with self.subTest(url_name):
                response = self.client.post(
                    reverse(url_name, kwargs={**element, "pk": item.pk})
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(type(item).objects.filter(pk=item.pk).exists())
        self.assertFalse(self.element.npc.exists())
        self.assertEqual(list(self.plot.unassigned_npcs()), [self.npc])
        self.assert_unassigned("handout", handout)
        self.assert_unassigned("location", location)

        # Material another plot links is not moved.
        _campaign, other_plot = self.make_campaign("Fen")
        other = PlotElement.objects.create(plot=other_plot, name="Elsewhere")
        location = Location.objects.create(plot=self.plot, name="Pier", description="-")
        self.element.locations.add(location)
        other.locations.add(location)
        self.remove_link("location", location.pk, "here")
        self.assertEqual(list(location.plotelement_set.all()), [other])

    def test_deleting_a_part_keeps_its_material(self):
        # The create views send the new object's id.
        element = {"plot_element_pk": self.element.pk}
        created = {}
        for url, data, model in (
            (
                reverse("plots:create_handout", kwargs=element),
                {"name": "Letter", "description": "-"},
                Handout,
            ),
            (
                reverse("plots:create_location", kwargs=element),
                {"name": "Mill", "description": "-"},
                Location,
            ),
        ):
            with self.subTest(model=model.__name__):
                response = self.client.post(url, data)
                self.assertEqual(response.status_code, 302)
                created[model] = model.objects.get(name=data["name"])
                self.assertEqual(response["X-Object-Id"], str(created[model].pk))
        handout, location = created[Handout], created[Location]

        response = self.client.post(
            reverse("plots:delete_plot_element", kwargs={"pk": self.element.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(PlotElement.objects.filter(pk=self.element.pk).exists())
        self.assertEqual(list(self.plot.unassigned_npcs()), [self.npc])
        self.assertEqual(handout.plot, self.plot)
        self.assert_unassigned("handout", handout)
        self.assert_unassigned("location", location)

    def test_a_player_character_is_never_deleted(self):
        # A player character that the plot also lists, with the plot set.
        self.Character.objects.filter(pk=self.hero.pk).update(plot=self.plot)
        self.element.npc.add(self.hero)

        self.assertEqual(
            self.remove_link("npc", self.hero.pk, "delete").status_code, 403
        )
        self.remove_link("npc", self.hero.pk, "here")
        self.element.npc.add(self.hero)
        self.client.post(
            reverse(
                "plots:delete_plot_npc",
                kwargs={"plot_element_pk": self.element.pk, "pk": self.hero.pk},
            )
        )

        self.hero.refresh_from_db()
        self.assertEqual(self.hero.campaign, self.campaign)
        self.assertFalse(self.element.npc.filter(pk=self.hero.pk).exists())
        # Not an NPC of the plot, so not unassigned either.
        self.assertNotIn(self.hero, self.plot.unassigned_npcs())

    def test_scope_delete_still_deletes(self):
        self.assertEqual(
            self.remove_link("npc", self.npc.pk, "delete").status_code, 200
        )

        self.assertFalse(self.Character.objects.filter(pk=self.npc.pk).exists())

    def test_unassigned_npcs_are_listed_for_the_game_master_only(self):
        self.element.is_visible = True
        self.element.save()
        self.element.plotelementnpc_set.update(is_visible=True)
        ghost = self.make_npc("Ghost of the moor")

        response = self.register()

        self.assertContains(response, 'id="register-npc-unassigned"')
        self.assertContains(response, "Ghost of the moor")
        self.assertContains(response, 'id="register-npc"')
        preview = self.register(as_player=True)
        self.client.force_login(self.player)
        for response in (preview, self.register()):
            with self.subTest(response=response):
                self.assertContains(response, "Ferryman")
                self.assertNotContains(response, "register-npc-unassigned")
                self.assertNotContains(response, "Ghost of the moor")

        sidebar = reverse(
            "campaigns:xhr_character_sidebar",
            kwargs={"pk": ghost.pk, "sidebar_template": "character"},
        )
        self.assertIn(self.client.get(sidebar).status_code, (403, 404))
        self.client.force_login(self.game_master)
        self.assertEqual(self.client.get(sidebar).status_code, 200)

        # A copy of the plot keeps the unassigned NPCs.
        copy = self.plot.clone(campaign=None, owner=self.game_master)
        self.assertEqual(
            sorted(copy.plot_npc_set.values_list("name", flat=True)),
            ["Ferryman", "Ghost of the moor"],
        )
        self.assertEqual(
            [npc.name for npc in copy.unassigned_npcs()], ["Ghost of the moor"]
        )
        self.assertEqual(self.plot.plot_npc_set.count(), 2)

        # The NPC picker links unassigned NPCs again.
        response = self.client.get(
            reverse("plots:select_plot_npc", kwargs={"pk": self.element.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )
        picker = response.context["picker"]
        self.assertEqual(list(picker.group("unassigned-npcs").all), [ghost])
        self.assertNotIn(ghost, picker.group("own-characters").all)
        count = self.Character.objects.count()
        assign_url = reverse(
            "plots:assign_plot_npc",
            kwargs={"pk": self.element.pk, "character_pk": ghost.pk},
        )
        self.assertEqual(self.client.post(assign_url).status_code, 200)
        self.assertEqual(self.Character.objects.count(), count)
        self.assertTrue(self.element.npc.filter(pk=ghost.pk).exists())
        self.assertFalse(self.plot.unassigned_npcs().exists())

    def create_npc(self, data):
        return self.client.post(
            reverse("plots:create_plot_npc", kwargs={"pk": self.element.pk}),
            data,
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def test_a_taken_npc_name_needs_create_anyway(self):
        ghost = self.make_npc("Ghost of the moor")
        count = self.Character.objects.count()

        for name, existing in (("ferryman", self.npc), (" GHOST of the moor", ghost)):
            with self.subTest(name=name):
                response = self.create_npc({"name": name})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.Character.objects.count(), count)
                self.assertIn(existing.name, response.context["form"].errors["name"][0])
                self.assertContains(response, 'type="checkbox" name="create_anyway"')
                self.assertEqual(active_picker_tab(response), "create")
        self.assertIn("Not in any scene", response.context["form"].errors["name"][0])

        response = self.create_npc({"name": "Ferryman", "create_anyway": "on"})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.element.npc.filter(name="Ferryman").count(), 2)
        # A new name needs no confirmation; the view sends the new NPC's id.
        response = self.create_npc({"name": "Lighthouse keeper"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["X-Object-Id"],
            str(self.Character.objects.get(name="Lighthouse keeper").pk),
        )


class UnassignedPoolTests(PlotNpcTestCase):
    """What is on the plot but in no scene: the foe pool, the plot's handouts
    and locations, its own NPCs; the register's "+" and delete endpoints and
    ``PlotContent.groups``."""

    def setUp(self):
        super().setUp()
        from apps.rules.models import Foe, FoeType

        self.Foe = Foe
        self.foe = Foe.objects.create(
            name_de="Moor hound",
            slug="pool-hound",
            type=FoeType.objects.create(name_de="Beast"),
        )
        # A foe of the plot's world, so the pickers offer it.
        self.foe.extensions.add(self.world)

    def test_linking_a_foe_puts_it_into_the_pool_and_unlinking_keeps_it(self):
        from apps.plots.models import PlotElementFoe

        other = PlotElement.objects.create(plot=self.plot, name="Moor")
        for link in (
            lambda: self.element.foes.add(self.foe),
            lambda: self.foe.plotelement_set.add(other),
            lambda: PlotElementFoe.objects.create(plotelement=other, foe=self.foe),
        ):
            self.plot.foes.clear()
            PlotElementFoe.objects.filter(foe=self.foe).delete()
            link()
            self.assertEqual(list(self.plot.foes.all()), [self.foe])
            self.assertFalse(self.plot.unassigned_foes().exists())

        PlotElementFoe.objects.filter(foe=self.foe).delete()
        self.assertEqual(list(self.plot.unassigned_foes()), [self.foe])

    def test_the_register_creates_and_picks_without_a_scene(self):
        plot = {"plot_pk": self.plot.pk}
        for url_name, data, model in (
            (
                "plots:create_unassigned_npc",
                {"name": "Witch", "role": "Antagonist"},
                self.Character,
            ),
            (
                "plots:create_unassigned_location",
                {"name": "Bog", "description": "-"},
                Location,
            ),
            (
                "plots:create_unassigned_handout",
                {"name": "Note", "description": "-"},
                Handout,
            ),
        ):
            with self.subTest(url_name):
                url = reverse(url_name, kwargs=plot)
                self.assertEqual(self.client.get(url).status_code, 200)
                response = self.client.post(url, data)
                self.assertEqual(response.status_code, 302)
                item = model.objects.get(name=data["name"])
                self.assertEqual(response["X-Object-Id"], str(item.pk))
                self.assertEqual(item.plot, self.plot)
                self.assertFalse(item.plotelement_set.exists())

        response = self.client.get(reverse("plots:select_unassigned_foe", kwargs=plot))
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["object"])
        self.assertIn(self.foe, response.context["picker"].group("foes").all)
        response = self.client.post(
            reverse("plots:add_unassigned_foe", kwargs={**plot, "foe_pk": self.foe.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(self.plot.unassigned_foes()), [self.foe])
        # Then the picker no longer offers it.
        response = self.client.get(reverse("plots:select_unassigned_foe", kwargs=plot))
        self.assertNotIn(self.foe, response.context["picker"].group("foes").all)

        self.client.force_login(self.player)
        for url_name in (
            "plots:create_unassigned_location",
            "plots:select_unassigned_foe",
        ):
            with self.subTest(player=url_name):
                self.assertEqual(
                    self.client.get(reverse(url_name, kwargs=plot)).status_code, 403
                )

    def test_unassigned_entries_are_deleted_from_the_register(self):
        handout = Handout.objects.create(plot=self.plot, name="Note", description="-")
        location = Location.objects.create(plot=self.plot, name="Bog", description="-")
        witch = self.make_npc("Witch")
        self.plot.foes.add(self.foe)

        def url(name, kind, pk):
            return reverse(
                name, kwargs={"plot_pk": self.plot.pk, "kind": kind, "pk": pk}
            )

        # What a scene links is no unassigned entry.
        self.assertEqual(
            self.client.get(
                url("plots:delete_unassigned_modal", "npc", self.npc.pk)
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                url("plots:delete_unassigned_modal", "spell", 1)
            ).status_code,
            404,
        )
        for kind, item in (
            ("handout", handout),
            ("location", location),
            ("npc", witch),
            ("foe", self.foe),
        ):
            with self.subTest(kind):
                response = self.client.get(
                    url("plots:delete_unassigned_modal", kind, item.pk)
                )
                self.assertEqual(response.status_code, 200)
                response = self.client.post(
                    url("plots:delete_unassigned", kind, item.pk)
                )
                self.assertEqual(response.status_code, 200)
        self.assertFalse(Handout.objects.filter(pk=handout.pk).exists())
        self.assertFalse(Location.objects.filter(pk=location.pk).exists())
        self.assertFalse(self.Character.objects.filter(pk=witch.pk).exists())
        # A foe only leaves the plot.
        self.assertFalse(self.plot.foes.exists())
        self.assertTrue(self.Foe.objects.filter(pk=self.foe.pk).exists())

    def test_the_groups_of_the_register(self):
        from apps.plots.visibility import PlotContent

        handout = Handout.objects.create(plot=self.plot, name="Note", description="-")
        self.element.handouts.add(
            Handout.objects.create(plot=self.plot, name="Map", description="-"),
            through_defaults={"is_visible": True},
        )
        witch = self.make_npc("Witch")
        self.plot.foes.add(self.foe)

        groups = PlotContent(self.plot, self.campaign, self.game_master).groups
        self.assertEqual(
            [group["kind"] for group in groups],
            ["npc", "foe", "location", "handout", "item"],
        )
        by_kind = {group["kind"]: group for group in groups}
        npcs = by_kind["npc"]
        self.assertEqual(
            (npcs["items"], npcs["unassigned"], npcs["count"]), ([self.npc], [witch], 2)
        )
        self.assertEqual(
            npcs["create_url"],
            reverse("plots:create_unassigned_npc", kwargs={"plot_pk": self.plot.pk}),
        )
        self.assertEqual(npcs["create_in"], "sidebar")
        unassigned = npcs["unassigned"][0]
        self.assertEqual(
            unassigned.delete_url,
            reverse(
                "plots:delete_unassigned_modal",
                kwargs={"plot_pk": self.plot.pk, "kind": "npc", "pk": witch.pk},
            ),
        )
        self.assertEqual((unassigned.element_ids, unassigned.is_visible), ([], False))
        self.assertEqual(by_kind["foe"]["unassigned"], [self.foe])
        handouts = by_kind["handout"]
        self.assertEqual([item.name for item in handouts["items"]], ["Map"])
        self.assertEqual(handouts["unassigned"], [handout])
        self.assertTrue(handouts["items"][0].is_visible)

        # Players: what scenes reveal, nothing unassigned, no "+".
        groups = PlotContent(self.plot, self.campaign, self.player).groups
        for group in groups:
            with self.subTest(player=group["kind"]):
                self.assertEqual(group["unassigned"], [])
                self.assertIsNone(group["create_url"])
        self.assertEqual(
            [item.name for item in {g["kind"]: g for g in groups}["handout"]["items"]],
            ["Map"],
        )

        # A campaign's homebrew items are the last group, for the game master
        # alone, who creates them with the homebrew tab's form and edits them
        # in the homebrew modals.
        from apps.armory.models import Item, ItemType

        item = Item.objects.create(
            name_de="Bog lantern",
            type=ItemType.objects.create(name_de="Gear"),
            weight=1,
            price=1,
            is_homebrew=True,
            homebrew_campaign=self.campaign,
        )
        content = PlotContent(self.plot, self.campaign, self.game_master)
        items = content.groups[-1]
        create_url = (
            reverse("characters:xhr_character_objects", kwargs={"object_type": "item"})
            + f"?campaign_pk={self.campaign.pk}&omit_category_list=true&place=plot"
        )
        self.assertEqual(
            (items["kind"], items["items"], items["create_url"], items["create_in"]),
            ("item", [item], create_url, "modal"),
        )
        self.assertEqual(list(content.queryset("items")), [item])
        self.assertEqual(self.client.get(create_url).status_code, 200)
        self.client.force_login(self.player)
        self.assertEqual(self.client.get(create_url).status_code, 403)
        self.client.force_login(self.game_master)
        for content in (
            PlotContent(self.plot, self.campaign, self.player),
            PlotContent(self.plot, self.campaign, self.game_master, as_player=True),
        ):
            with self.subTest(may_edit=content.may_edit):
                self.assertNotIn("item", [group["kind"] for group in content.groups])
                self.assertFalse(content.queryset("items").exists())
        entry = PlotContent(self.plot, self.campaign, self.game_master).items[0]
        kwargs = {"pk": self.campaign.pk, "object_type": "item", "homebrew_pk": item.pk}
        self.assertEqual(
            (entry.edit_url, entry.delete_url),
            (
                reverse("campaigns:xhr_update_homebrew", kwargs=kwargs),
                reverse("campaigns:xhr_delete_homebrew", kwargs=kwargs),
            ),
        )

    def test_a_master_lists_predefined_characters_and_its_lore_items(self):
        from apps.armory.models import Item, ItemType
        from apps.plots.visibility import PlotContent

        master = self.plot.make_master(self.staff)
        item = Item.objects.create(
            name_de="Rope",
            type=ItemType.objects.create(name_de="Gear"),
            weight=1,
            price=1,
            is_homebrew=True,
            homebrew_plot=master,
        )
        groups = PlotContent(master, None, self.staff).groups
        self.assertEqual(
            [group["kind"] for group in groups],
            ["pregen", "npc", "foe", "location", "handout", "item"],
        )
        items = groups[-1]
        self.assertEqual((items["items"], items["create_in"]), ([item], "modal"))
        kwargs = {"pk": master.pk, "object_type": "item", "lore_pk": item.pk}
        entry = items["items"][0]
        self.assertEqual(
            (entry.edit_url, entry.delete_url),
            (
                reverse("curators_desk:update_master_plot_lore", kwargs=kwargs),
                reverse("curators_desk:delete_master_plot_lore", kwargs=kwargs),
            ),
        )
        self.assertEqual(
            items["create_url"],
            reverse(
                "curators_desk:create_master_plot_lore",
                kwargs={"pk": master.pk, "object_type": "item"},
            ),
        )

    @override_settings(ALLOWED_HOSTS=["*"])
    def test_a_scene_counts_from_one_to_99_of_a_foe(self):
        from django.contrib.auth.models import User
        from django.core.exceptions import ValidationError
        from django.db import IntegrityError, transaction

        from apps.plots.models import PlotElementFoe
        from phasesix.test_utils import admin_change_form_data

        self.element.foes.add(self.foe)
        link = PlotElementFoe.objects.get(plotelement=self.element, foe=self.foe)
        self.assertEqual(link.count, 1)
        for count, valid in (
            (1, True),
            (PlotElementFoe.MAX_COUNT, True),
            (0, False),
            (100, False),
        ):
            with self.subTest(count=count):
                link.count = count
                if valid:
                    link.full_clean()
                else:
                    with self.assertRaises(ValidationError):
                        link.full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            PlotElementFoe.objects.filter(pk=link.pk).update(count=0)

        # The admin's scene inline sets it.
        self.client.force_login(User.objects.create_superuser("count-admin"))
        url = reverse("admin:plots_plotelement_change", args=[self.element.pk])
        data = admin_change_form_data(self.client.get(url))
        data["plotelementfoe_set-0-count"] = "6"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        link.refresh_from_db()
        self.assertEqual(link.count, 6)

    def test_a_copy_takes_the_pool_and_the_unassigned_material(self):
        from django.db import connection

        from apps.plots.models import PlotElementFoe, PlotElementLocation

        handout = Handout.objects.create(plot=self.plot, name="Note", description="-")
        location = Location.objects.create(plot=self.plot, name="Bog", description="-")
        self.element.locations.add(location)
        self.plot.foes.add(self.foe)
        self.element.foes.add(self.foe, through_defaults={"count": 6})
        fen = Location.objects.create(plot=self.plot, name="Fen", description="-")
        self.element.locations.add(fen)
        wisp = self.Foe.objects.create(name_de="Irrlicht", type=self.foe.type)
        self.element.foes.add(wisp)
        # Updated, the first links move to the end of the table's rows; a scan
        # returns them in that storage order, as on a large table.
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_indexscan = off")
            cursor.execute("SET LOCAL enable_bitmapscan = off")
        PlotElementFoe.objects.filter(foe=self.foe).update(is_visible=True)
        PlotElementLocation.objects.filter(location=location).update(is_visible=True)

        copy = self.plot.clone()

        self.assertCountEqual(copy.foes.all(), [self.foe, wisp])
        # A scene's foe link keeps how many of the foe it has, and the copy's
        # links come in the source's order.
        copied = copy.plotelement_set.get()
        self.assertEqual(
            [
                (link.foe, link.count)
                for link in copied.plotelementfoe_set.order_by("pk")
            ],
            [(self.foe, 6), (wisp, 1)],
        )
        self.assertEqual(
            [
                link.location.name
                for link in copied.plotelementlocation_set.order_by("pk")
            ],
            ["Bog", "Fen"],
        )
        self.assertEqual([h.name for h in copy.unassigned_handouts()], ["Note"])
        self.assertEqual(
            sorted(loc.name for loc in copy.locations.all()), ["Bog", "Fen"]
        )
        self.assertNotIn(location, copy.locations.all())
        self.assertNotIn(handout, copy.handouts.all())
        # Deleting the plot takes its material and its pool, not the foe.
        copy.delete_with_content()
        self.assertEqual(Handout.objects.filter(name="Note").count(), 1)
        self.assertTrue(self.Foe.objects.filter(pk=self.foe.pk).exists())


class DeleteUnassignedNpcTests(PlotNpcTestCase):
    """The game master deletes unassigned NPCs from the register, after a
    confirmation, under the rules of ``scope=delete``."""

    def setUp(self):
        super().setUp()
        self.ghost = self.make_npc("Ghost of the moor")

    def urls(self, npc=None):
        kwargs = {"plot_pk": self.plot.pk, "kind": "npc", "pk": (npc or self.ghost).pk}
        return (
            reverse("plots:delete_unassigned_modal", kwargs=kwargs),
            reverse("plots:delete_unassigned", kwargs=kwargs),
        )

    def test_game_master_deletes_after_confirming(self):
        modal_url, delete_url = self.urls()
        # Others may not delete.
        for user in (self.player, self.stranger, self.staff):
            self.client.force_login(user)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.get(modal_url).status_code, 403)
                self.assertEqual(self.client.post(delete_url).status_code, 403)
        self.client.logout()
        for response in (self.client.get(modal_url), self.client.post(delete_url)):
            with self.subTest(user="anonymous"):
                self.assertEqual(response.status_code, 302)
                self.assertTrue(
                    response["Location"].startswith(str(settings.LOGIN_URL))
                )
        self.assertTrue(self.Character.objects.filter(pk=self.ghost.pk).exists())

        # Only unassigned NPCs of the plot can be deleted: not a player
        # character with the plot set, a linked NPC or another plot's NPC.
        self.client.force_login(self.game_master)
        self.Character.objects.filter(pk=self.hero.pk).update(plot=self.plot)
        _campaign, other_plot = self.make_campaign("Fen")
        stranger_npc = self.make_npc("Fen witch", plot=other_plot)
        for npc in (self.hero, self.npc, stranger_npc):
            npc_modal_url, npc_delete_url = self.urls(npc)
            with self.subTest(npc=npc.name):
                self.assertEqual(self.client.get(npc_modal_url).status_code, 404)
                self.assertEqual(self.client.post(npc_delete_url).status_code, 404)
                self.assertTrue(self.Character.objects.filter(pk=npc.pk).exists())
        self.hero.refresh_from_db()
        self.assertEqual(self.hero.campaign, self.campaign)

        response = self.client.get(modal_url, HTTP_ACCEPT_LANGUAGE="en")

        self.assertContains(response, "Ghost of the moor")
        self.assertContains(response, f'data-action-trigger-url="{delete_url}"')
        self.assertContains(response, "refresh-plot-register")
        self.assertTrue(self.Character.objects.filter(pk=self.ghost.pk).exists())

        response = self.client.post(delete_url)

        self.assertEqual(response.json(), {"status": "ok"})
        self.assertFalse(self.Character.objects.filter(pk=self.ghost.pk).exists())
        self.assertTrue(self.Character.objects.filter(pk=self.npc.pk).exists())


class PregenTests(PlotNpcTestCase):
    """Predefined characters belong to the plot like NPCs, but are no NPCs."""

    def setUp(self):
        super().setUp()
        self.pregen = self.make_npc("Wanderer")
        self.Character.objects.filter(pk=self.pregen.pk).update(is_pregen=True)
        self.pregen.refresh_from_db()

    def switch_urls(self, character, to):
        kwargs = {"plot_pk": self.plot.pk, "pk": character.pk}
        return (
            reverse("plots:switch_pregen_modal", kwargs=kwargs),
            reverse("plots:switch_pregen", kwargs=kwargs) + f"?to={to}",
        )

    def test_pregens_are_listed_apart_from_npcs(self):
        from apps.plots.chronicle import Chronicle
        from apps.plots.visibility import PlotContent

        Character = self.Character
        self.assertEqual(list(Character.objects.pregens()), [self.pregen])
        self.assertEqual(list(self.plot.pregens()), [self.pregen])
        self.assertTrue(self.plot.has_pregens)
        self.assertTrue(self.campaign.has_pregens)
        # Lists annotate it, without a query per plot.
        plots = list(Plot.objects.with_has_pregens().order_by("pk"))
        with self.assertNumQueries(0):
            self.assertEqual(
                {plot.pk: plot.has_pregens for plot in plots},
                {plot.pk: plot.pk == self.plot.pk for plot in plots},
            )
        self.assertTrue(self.pregen.is_plot_character)
        self.assertFalse(self.pregen.is_plot_npc)
        self.assertTrue(self.pregen.is_unclaimed_pregen)
        self.assertIn(self.pregen, Character.objects.plot_characters_of(self.campaign))
        from apps.table_phasesix import bridge
        from apps.table_phasesix.providers import tokens as table_tokens

        for npcs in (
            Character.objects.npc(),
            Character.objects.npcs_of(self.campaign),
            Character.objects.pc(),
            Character.objects.without_plot_npcs(),
            self.plot.unassigned_npcs(),
            # The table's token picker.
            table_tokens.npcs(bridge.Scope(campaign=self.campaign)),
        ):
            with self.subTest(npcs=npcs.query):
                self.assertNotIn(self.pregen, npcs)
        # Not even a part that still links one lists it as an NPC.
        self.element.is_visible = True
        self.element.save()
        self.element.npc.add(self.pregen, through_defaults={"is_visible": True})
        content = PlotContent(self.plot, self.campaign, self.game_master)
        self.assertEqual(content.npcs, [self.npc])
        self.assertEqual(content.unassigned_npcs, [])
        self.assertEqual(content.pregens, [self.pregen])
        self.assertNotIn(self.pregen, Chronicle(self.plot).npcs)
        # Players do not see them in the register (they choose on joining).
        self.assertEqual(PlotContent(self.plot, self.campaign, self.player).pregens, [])
        self.assertEqual(self.register().context["content"].pregens, [self.pregen])

        # A copy of the plot keeps its unclaimed predefined characters.
        copy = self.plot.clone(campaign=None, owner=self.game_master)
        self.assertEqual(
            [(npc.name, npc.is_pregen) for npc in copy.pregens()], [("Wanderer", True)]
        )
        # A claimed one is a PC of the campaign: it stays behind.
        self.Character.objects.filter(pk=self.pregen.pk).update(
            campaign=self.campaign, plot=None, created_by=self.player
        )
        self.assertFalse(Plot.objects.get(pk=self.plot.pk).has_pregens)
        self.assertFalse(
            Plot.objects.with_has_pregens().get(pk=self.plot.pk).has_pregens
        )
        self.assertFalse(self.plot.clone(owner=self.game_master).pregens().exists())

    def test_the_game_master_creates_a_pregen_from_the_register(self):
        url = reverse("plots:create_pregen", kwargs={"plot_pk": self.plot.pk})
        for user in (self.player, self.stranger):
            self.client.force_login(user)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(
                    self.client.post(url, {"name": "Thief"}).status_code, 403
                )
        self.client.force_login(self.game_master)
        from apps.plots.forms import QuickNpcForm
        from apps.rules.models import Lineage

        ghoul = Lineage.objects.create(name_en="Ghoul", npc_only=True)
        ghoul.extensions.add(self.world)
        self.assertIn(ghoul, QuickNpcForm(plot=self.plot).fields["lineage"].queryset)
        form = self.client.get(url).context["form"]
        self.assertTrue(form.pregen)
        # Players take them over: no NPC-only lineages.
        self.assertNotIn(ghoul, form.fields["lineage"].queryset)
        # An NPC named like a predefined character is not offered to "Choose".
        response = self.client.post(
            reverse("plots:create_plot_npc", kwargs={"pk": self.element.pk}),
            {"name": "wanderer"},
            HTTP_ACCEPT_LANGUAGE="en",
        )
        errors = response.context["form"].errors
        self.assertIn("predefined characters", errors["name"][0])

        response = self.client.post(
            url, {"name": "Thief", "role": "Rogue"}, HTTP_ACCEPT_LANGUAGE="en"
        )

        self.assertEqual(response.status_code, 302)
        thief = self.Character.objects.get(name="Thief")
        self.assertEqual(response["X-Object-Id"], str(thief.pk))
        self.assertEqual(
            (thief.plot, thief.campaign, thief.is_pregen, thief.created_by),
            (self.plot, None, True, self.game_master),
        )
        self.assertFalse(thief.plotelement_set.exists())
        # A taken name needs "Create anyway", as for NPCs.
        response = self.client.post(url, {"name": "thief"}, HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].has_error("name"))

    def test_the_game_master_switches_npcs_and_pregens(self):
        modal_url, to_pregen = self.switch_urls(self.npc, "pregen")
        for user in (self.player, self.stranger, self.staff):
            self.client.force_login(user)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.get(modal_url).status_code, 403)
                self.assertEqual(self.client.post(to_pregen).status_code, 403)
        self.client.force_login(self.game_master)
        # Only the plot's own characters switch, not its PCs.
        _modal, hero_url = self.switch_urls(self.hero, "pregen")
        self.assertEqual(self.client.post(hero_url).status_code, 404)
        with self.assertRaises(ValueError):
            self.hero.set_pregen(True)
        self.assertEqual(self.client.post(to_pregen[:-6] + "nobody").status_code, 400)
        self.assertEqual(self.client.get(modal_url).context["link_count"], 1)

        # The NPC leaves the parts that link it; a second click changes nothing.
        # The response names those parts, so the spine updates just them.
        from apps.plots.visibility import part_states

        states = part_states(self.element)
        response = self.client.post(to_pregen)
        self.assertEqual(response.json()["unlinked"], [self.element.pk])
        self.assertEqual(
            response.json()["parts"],
            {str(pk): state for pk, state in states.items()},
        )
        response = self.client.post(to_pregen)
        self.assertEqual(
            response.json(),
            {"status": "ok", "is_pregen": True, "unlinked": [], "parts": {}},
        )
        self.npc.refresh_from_db()
        self.assertTrue(self.npc.is_pregen)
        self.assertFalse(self.element.npc.exists())
        # A predefined character is in no part: the NPC picker neither offers
        # nor links it.
        picker = self.client.get(
            reverse("plots:select_plot_npc", kwargs={"pk": self.element.pk})
        )
        for group in picker.context["picker"].groups:
            self.assertNotIn(self.npc, group.all)
        assign_url = reverse(
            "plots:assign_plot_npc",
            kwargs={"pk": self.element.pk, "character_pk": self.npc.pk},
        )
        self.assertEqual(self.client.post(assign_url).status_code, 403)

        _modal, to_npc = self.switch_urls(self.npc, "npc")
        self.client.post(to_npc)
        self.assertEqual(list(self.plot.unassigned_npcs()), [self.npc])
        self.assertEqual(list(self.plot.pregens()), [self.pregen])

        # A PC made from a predefined character becomes a plain NPC.
        self.pregen.campaign, self.pregen.plot = self.campaign, None
        self.pregen.save()
        self.pregen.switch_pc_npc_campaign()
        self.assertFalse(self.pregen.is_pregen)
        self.assertIn(self.pregen, self.Character.objects.npcs_of(self.campaign))


class PlotWikiLinkTests(OwnPlotTestCase):
    """Plot texts link ``[[slug|Label]]`` to the wiki pages of the plot's world."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from apps.rules.models import Extension
        from apps.worlds.models import WikiPage, World

        world = World.objects.create(
            name_de="Moorwelt",
            brand_name_de="Moor",
            slug="moorwelt",
            extension=cls.world,
        )
        cls.page = WikiPage.objects.create(
            name_de="Asgoran", slug="asgoran", world=world
        )
        WikiPage.objects.create(
            name_de="Brann", short_name_de="Brann der Alte", slug="brann", world=world
        )
        elsewhere = World.objects.create(
            name_de="Anderswo",
            brand_name_de="Anderswo",
            slug="anderswo",
            extension=Extension.objects.create(
                name_en="Elsewhere", identifier="wiki-elsewhere", type="w"
            ),
        )
        WikiPage.objects.create(name_de="Fremd", slug="fremd", world=elsewhere)
        WikiPage.objects.create(
            name_de="Entwurf", slug="entwurf", world=world, is_active=False
        )
        cls.plot.player_abstract = (
            "Ride to [[asgoran|the city]] and [[nowhere|the void]]."
        )
        cls.plot.gm_description = "Beware [[brann]]."
        cls.plot.save()
        cls.element = PlotElement.objects.create(
            plot=cls.plot,
            name="Gate",
            player_summary="The gate of [[asgoran|Asgoran]].",
            gm_notes="Not [[fremd|a foreign page]].",
            is_visible=True,
        )
        cls.link = f'<a href="{cls.page.get_absolute_url()}">'

    def test_player_preview_and_plot_preview_link_the_wiki(self):
        preview = self.client.get(
            reverse(
                "campaigns:xhr_plot_preview",
                kwargs={"pk": self.campaign.pk, "plot_pk": self.plot.pk},
            )
        )
        player_preview = self.plot_view(query="?as_player=1")

        for response in (preview, player_preview):
            with self.subTest(response=response):
                self.assertContains(response, f"{self.link}the city</a>")
                self.assertContains(response, f"{self.link}Asgoran</a>")
                self.assertNotContains(response, "[[")

        # Saved texts link active pages of the plot's world; everything else,
        # and any HTML in a label, stays escaped text.
        from apps.rules.models import Extension
        from apps.worlds.models import WikiPage
        from apps.worlds.wiki_links import WikiLinks

        brann = WikiPage.objects.get(slug="brann").get_absolute_url()
        save_url = reverse(
            "plots:inline_plot_element_field", kwargs={"pk": self.element.pk}
        )
        for text, html in (
            ("[[asgoran|the city]]", f"{self.link}the city</a>"),
            ("[[brann]]", f'<a href="{brann}">Brann der Alte</a>'),
            ("[[nowhere|the void]] [[fremd|a page]]", "the void a page"),
            (
                "See [[entwurf|the draft]] and [[entwurf]].",
                "See the draft and entwurf.",
            ),
            (
                "[[asgoran|<script>alert(1)</script>]]",
                f"{self.link}&lt;script&gt;alert(1)&lt;/script&gt;</a>",
            ),
            ("[[nowhere|<iframe>x</iframe>]]", "&lt;iframe&gt;x&lt;/iframe&gt;"),
            # A quote in the label stays text; it never reaches the attributes.
            (
                '[[asgoran|x" onclick="alert(1)]]',
                f'{self.link}x" onclick="alert(1)</a>',
            ),
        ):
            with self.subTest(text=text):
                response = self.client.post(
                    save_url, {"field": "player_summary", "value": text}
                )
                answer = response.json()["html"]
                self.assertIn(html, answer)
                self.assertNotIn("<script>", answer)
                self.assertNotIn("<iframe>", answer)
        # Without a world, links show their label.
        lonely = Extension.objects.create(
            name_en="Lonely", identifier="wiki-lonely", type="w"
        )
        campaign, plot = self.make_campaign("Lonely")
        campaign.world_extension = lonely
        campaign.save()
        plot.world_extension = lonely
        plot.save()
        self.assertEqual(
            WikiLinks.for_plot(plot).replace("To [[asgoran|the city]], [[asgoran]]."),
            "To the city, asgoran.",
        )

        # An inline save answers linked HTML and stores the raw text.
        text = "The gate of [[asgoran|Asgoran]]."
        response = self.client.post(
            reverse("plots:inline_plot_element_field", kwargs={"pk": self.element.pk}),
            {"field": "player_summary", "value": text},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["value"], text)
        self.assertIn(f"{self.link}Asgoran</a>", response.json()["html"])
        self.element.refresh_from_db()
        self.assertEqual(self.element.player_summary, text)

        # The wiki pages are loaded once, however many links.
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def queries(text):
            self.plot.player_abstract = text
            self.plot.save()
            self.element.player_summary = text
            self.element.save()
            with CaptureQueriesContext(connection) as context:
                self.assertContains(self.plot_view(), "the city")
            return [query["sql"] for query in context.captured_queries]

        one = queries("[[asgoran|the city]]")
        many = queries(
            " ".join(f"[[{slug}|the city]]" for slug in ["asgoran", "brann"] * 6)
            + " [[nowhere|x]] [[fremd|y]]"
        )
        self.assertEqual(len(one), len(many))
        self.assertEqual(sum('FROM "worlds_wikipage"' in sql for sql in many), 1)

    def test_handout_and_location_sidebars_link_the_wiki(self):
        handout = Handout.objects.create(
            plot=self.plot, name="Letter", description="Come to [[asgoran|Asgoran]]."
        )
        location = Location.objects.create(
            plot=self.plot, name="Inn", description="An inn in [[asgoran|Asgoran]]."
        )
        self.element.handouts.add(handout)
        self.element.locations.add(location)

        for name, item in (
            ("campaigns:xhr_handout_sidebar", handout),
            ("campaigns:xhr_location_sidebar", location),
        ):
            with self.subTest(name=name):
                response = self.client.get(
                    reverse(
                        name, kwargs={"campaign_pk": self.campaign.pk, "pk": item.pk}
                    )
                )
                self.assertContains(response, f"{self.link}Asgoran</a>")


class PlotScopeTests(TestCase):
    """A plot's complexity and session range (``Plot.clean``, the length bands)."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.rules.models import Extension

        cls.staff = User.objects.create_user("scope-staff", is_staff=True)
        cls.world = Extension.objects.create(
            name_de="Weite", identifier="scope-world", type="w"
        )
        cls.epoch = Extension.objects.create(
            name_de="Zeit", identifier="scope-epoch", type="e"
        )

    def plot(self, name="Scope", **fields):
        return Plot.objects.create(
            name=name,
            player_abstract="Abstract",
            gm_description="Description",
            world_extension=self.world,
            epoch_extension=self.epoch,
            created_by=self.staff,
            **fields,
        )

    def test_the_session_range_is_validated_and_a_single_count_fills_both(self):
        from django.core.exceptions import ValidationError

        plot = self.plot()
        plot.sessions_min = 4
        plot.full_clean()
        self.assertEqual(plot.sessions_max, 4)
        with translation.override("en"):
            self.assertEqual(plot.sessions_label, "about 4 sessions")

        for fields, error_field in (
            ({"sessions_min": None, "sessions_max": 3}, "sessions_min"),
            ({"sessions_min": 5, "sessions_max": 3}, "sessions_max"),
            ({"sessions_min": 0, "sessions_max": 2}, "sessions_min"),
            ({"sessions_min": 1, "sessions_max": 100}, "sessions_max"),
            ({"complexity": 4}, "complexity"),
        ):
            with self.subTest(fields=fields):
                plot = self.plot(**{"sessions_min": None, "sessions_max": None})
                for name, value in fields.items():
                    setattr(plot, name, value)
                with self.assertRaises(ValidationError) as raised:
                    plot.full_clean()
                self.assertIn(error_field, raised.exception.message_dict)

        # The curators desk form takes the same rules.
        from apps.plots.forms import MasterPlotSettingsForm

        plot = self.plot()
        data = {
            "world_extension": self.world.pk,
            "epoch_extension": self.epoch.pk,
            "language": "en",
            "complexity": "3",
            "sessions_min": "1",
            "sessions_max": "",
        }
        form = MasterPlotSettingsForm(data, instance=plot)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        plot.refresh_from_db()
        self.assertEqual(
            (plot.complexity, plot.sessions_min, plot.sessions_max), (3, 1, 1)
        )
        with translation.override("en"):
            self.assertEqual(plot.sessions_label, "1 session (one-shot)")
        form = MasterPlotSettingsForm(
            {**data, "sessions_min": "6", "sessions_max": "2"}, instance=plot
        )
        self.assertFalse(form.is_valid())
        self.assertIn("sessions_max", form.errors)

    def test_length_bands_and_complexity_filter_plots_and_clones_keep_them(self):
        ranges = {
            "one": (1, 1),
            "two": (2, 3),
            "three-five": (3, 5),
            "four-eight": (4, 8),
            "eight-nine": (8, 9),
            "long": (9, 20),
        }
        plots = {
            name: self.plot(name, sessions_min=low, sessions_max=high, complexity=2)
            for name, (low, high) in ranges.items()
        }
        self.plot("unset")
        expected = {
            "oneshot": {"one"},
            "short": {"two"},
            "medium": {"three-five", "four-eight"},
            "long": {"eight-nine", "long"},
        }
        for band, names in expected.items():
            with self.subTest(band=band):
                self.assertEqual(
                    {plot.name for plot in Plot.objects.of_length(band)}, names
                )
                for name in names:
                    self.assertEqual(plots[name].length_band, band)
        # The labels are translated since PS2: compare the English ones.
        with translation.override("en"):
            self.assertEqual(plots["three-five"].sessions_label, "3–5 sessions")
        self.assertEqual(Plot.objects.of_complexity(2).count(), len(ranges))
        self.assertFalse(Plot.objects.of_complexity(1).exists())

        clone = plots["three-five"].clone(master=True)
        self.assertEqual(
            (clone.complexity, clone.sessions_min, clone.sessions_max), (2, 3, 5)
        )
