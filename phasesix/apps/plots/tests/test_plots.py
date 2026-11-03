import re
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import Resolver404, resolve, reverse
from django.utils import translation
from django.utils.translation import gettext, ngettext

from apps.plots.models import Handout, Location, Plot, PlotElement
from apps.plots.openai import PlotOpenAIService
from phasesix.migration_testing import MigratedBackTestCase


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


class CampaignPlotViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

        cls.game_master = User.objects.create_user("plot-gm")
        cls.player = User.objects.create_user("plot-player")
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        cls.campaign = Campaign.objects.create(
            name="Plot campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        Character.objects.create(
            name="Player character",
            slug="plot-player-character",
            pronoun=Pronoun.objects.create(nominative_de="they", dative_de="them"),
            lineage=Lineage.objects.create(name_de="Human"),
            currency_map=currency,
            created_by=cls.player,
            campaign=cls.campaign,
        )
        cls.plot = Plot.objects.create(
            name="Plot",
            player_abstract="",
            gm_description="",
            epoch_extension=epoch,
            world_extension=world,
            created_by=cls.game_master,
            campaign=cls.campaign,
        )
        root = PlotElement.objects.create(plot=cls.plot, name="Act one")
        child = PlotElement.objects.create(plot=cls.plot, parent=root, name="Scene")
        PlotElement.objects.create(
            plot=cls.plot,
            parent=child,
            name="Hidden clue",
            player_summary="Only players know",
            is_visible=True,
        )
        PlotElement.objects.create(
            plot=cls.plot, parent=child, name="GM secret", gm_notes="Secret"
        )

    def plot_view(self, user):
        self.client.force_login(user)
        return self.client.get(
            reverse(
                "plots:xhr_campaign_plot_view",
                kwargs={"campaign_pk": self.campaign.pk, "plot_pk": self.plot.pk},
            )
        )

    def test_player_sees_nested_elements_visible_to_players(self):
        response = self.plot_view(self.player)

        self.assertContains(response, "Hidden clue")
        self.assertContains(response, "Only players know")
        self.assertNotContains(response, "GM secret")

    def test_game_master_sees_every_nested_element(self):
        response = self.plot_view(self.game_master)

        self.assertContains(response, "Hidden clue")
        self.assertContains(response, "GM secret")

    def test_plot_preview_shows_nested_elements(self):
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse(
                "campaigns:xhr_plot_preview",
                kwargs={"pk": self.campaign.pk, "plot_pk": self.plot.pk},
            )
        )

        self.assertContains(response, "GM secret")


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
        cls.location = Location.objects.create(name="Cellar", description="Damp")
        cls.handout = Handout.objects.create(name="Letter", description="Sealed")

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

    def test_game_master_sees_everything_once_with_every_element(self):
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

    def test_players_and_outsiders_see_the_visible_links_only(self):
        from django.contrib.auth.models import AnonymousUser

        for user in (self.player, AnonymousUser(), self.visitor):
            with self.subTest(user=user):
                content = self.content(user)

                self.assertEqual(content.npcs, [self.npc])
                self.assertEqual(content.npcs[0].element_ids, [self.act_one.id])
                self.assertEqual(content.foes, [self.foe])
                self.assertEqual(content.locations, [])
                self.assertEqual(content.handouts[0].element_ids, [self.act_one.id])
                self.assertEqual(content.pcs, [self.pc])

    def test_one_visible_link_makes_an_object_visible(self):
        self.act_two.locations.add(self.location, through_defaults={"is_visible": True})

        content = self.content(self.player)

        self.assertEqual(content.locations, [self.location])
        self.assertEqual(content.locations[0].element_ids, [self.act_two.id])
        self.assertTrue(self.content(self.game_master).locations[0].is_visible)

    def test_players_see_the_campaign_plot_when_its_spine_shows_them_a_part(self):
        from django.contrib.auth.models import AnonymousUser
        from django.db.models import OuterRef

        from apps.campaigns.models import Campaign
        from apps.plots.models import PLOT_ELEMENT_LINKS
        from apps.plots.visibility import (
            campaign_plot_context,
            players_see_campaign_plot,
        )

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

    def test_player_preview_sees_what_players_see(self):
        from apps.plots.visibility import PlotContent

        content = PlotContent(
            self.plot, self.campaign, self.game_master, as_player=True
        )

        self.assertEqual(content.locations, [])
        self.assertEqual(content.npcs[0].element_ids, [self.act_one.id])

    def test_queryset_follows_the_link_visibility(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertEqual(
            list(self.content(AnonymousUser()).queryset("foes")), [self.foe]
        )
        self.assertFalse(self.content(self.player).queryset("locations").exists())
        self.assertEqual(
            list(self.content(self.game_master).queryset("locations")),
            [self.location],
        )
        self.act_one.plotelementfoe_set.update(is_visible=False)
        self.assertFalse(self.content(self.player).queryset("foes").exists())

    def test_content_players_can_see_comes_before_gm_only_content(self):
        hidden = Location.objects.create(name="Attic", description="-")
        self.act_two.locations.add(hidden)
        shared = Location.objects.create(name="Square", description="-")
        PlotElement.objects.create(plot=self.plot, name="Act three").locations.add(
            shared, through_defaults={"is_visible": True}
        )

        locations = self.content(self.game_master).locations

        self.assertEqual(locations, [shared, hidden, self.location])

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

    def test_cloned_npc_belongs_to_the_campaign(self):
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

    def test_cloning_into_a_foreign_campaign_plot_is_denied(self):
        own = self.character("Own hero", self.other_staff)

        response = self.post(
            self.other_staff,
            "plots:add_plot_npc",
            pk=self.element.pk,
            character_pk=own.pk,
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.element.npc.exists())

    def test_cloning_into_a_template_keeps_the_npc_campaign_free(self):
        own = self.character("Own hero", self.author)

        self.post(
            self.author,
            "plots:add_plot_npc",
            pk=self.template_element.pk,
            character_pk=own.pk,
        )

        self.assertIsNone(self.template_element.npc.get().npc_campaign)

    def test_game_master_assigns_a_plot_npc_of_another_author(self):
        npc = self.character("Template npc", self.author, plot=self.plot)
        other = PlotElement.objects.create(plot=self.plot, name="Other scene")

        response = self.post(
            self.game_master, "plots:assign_plot_npc", pk=other.pk, character_pk=npc.pk
        )

        self.assertEqual(response.status_code, 200)
        npc.refresh_from_db()
        self.assertIn(npc, other.npc.all())
        self.assertEqual(npc.npc_campaign, self.campaign)

    def test_assigning_in_a_foreign_campaign_plot_is_denied(self):
        npc = self.character("Template npc", self.other_staff, plot=self.plot)

        response = self.post(
            self.other_staff,
            "plots:assign_plot_npc",
            pk=self.element.pk,
            character_pk=npc.pk,
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.element.npc.exists())

    def test_game_master_removes_a_plot_npc_of_another_author(self):
        npc = self.character("Template npc", self.author, plot=self.plot)
        self.element.npc.add(npc)

        response = self.post(
            self.game_master,
            "plots:delete_plot_npc",
            plot_element_pk=self.element.pk,
            pk=npc.pk,
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.element.npc.exists())

    def test_removing_from_a_foreign_campaign_plot_is_denied(self):
        npc = self.character("Template npc", self.other_staff, plot=self.plot)
        self.element.npc.add(npc)

        response = self.post(
            self.other_staff,
            "plots:delete_plot_npc",
            plot_element_pk=self.element.pk,
            pk=npc.pk,
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.element.npc.filter(pk=npc.pk).exists())

    def test_staff_manage_the_own_npcs_of_a_master(self):
        npc = self.character("Template npc", self.author, plot=self.template)
        self.template_element.npc.add(npc)

        response = self.post(
            self.other_staff,
            "plots:delete_plot_npc",
            plot_element_pk=self.template_element.pk,
            pk=npc.pk,
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.template_element.npc.exists())

    def test_removing_a_foreign_npc_from_a_template_still_needs_its_author(self):
        npc = self.character("Linked npc", self.author)
        self.template_element.npc.add(npc)

        response = self.post(
            self.other_staff,
            "plots:delete_plot_npc",
            plot_element_pk=self.template_element.pk,
            pk=npc.pk,
        )

        self.assertEqual(response.status_code, 403)

    def test_only_the_game_master_opens_the_npc_editor(self):
        npc = self.character("Template npc", self.author, plot=self.plot)
        self.element.npc.add(npc)
        url = reverse(
            "plots:update_plot_npc",
            kwargs={"plot_element_pk": self.element.pk, "pk": npc.pk},
        )

        self.client.force_login(self.other_staff)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.game_master)
        self.assertEqual(self.client.get(url).status_code, 200)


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
        cls.handout = Handout.objects.create(name="Letter", description="Dear GM")
        cls.root.handouts.add(cls.handout)
        cls.child.handouts.add(cls.handout, through_defaults={"is_visible": True})
        cls.location = Location.objects.create(name="Inn", description="Cosy")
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

    def test_master_is_a_published_template_owned_by_the_user(self):
        master = self.plot.make_master(self.game_master, name="Master")

        self.assertEqual(master.name, "Master")
        self.assertIsNone(master.campaign)
        self.assertIsNone(master.cloned_from)
        self.assertFalse(master.is_homebrew)
        self.assertEqual(master.homebrew_campaign, self.campaign)
        self.assertEqual(master.created_by, self.game_master)
        self.assertEqual(master.gm_description, "Secret story")
        self.assertIn(master, Plot.objects.templates())
        self.assertCountEqual(
            master.extensions.all(), [self.plot_extension, self.campaign_extension]
        )

    def test_master_copies_elements_handouts_locations_and_npcs(self):
        master = self.plot.make_master(self.game_master)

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

    def test_master_hides_elements_from_players_by_default(self):
        master = self.plot.make_master(self.game_master)

        from apps.plots.models import PLOT_ELEMENT_LINKS

        self.assertFalse(master.plotelement_set.filter(is_visible=True).exists())
        for _relation, through in PLOT_ELEMENT_LINKS.values():
            links = through.objects.filter(plotelement__plot=master)
            self.assertFalse(links.filter(is_visible=True).exists())
        self.assertEqual(master.plotelement_set.get(name="Scene").npc.count(), 2)

    def test_master_can_keep_the_element_and_link_visibility(self):
        master = self.plot.make_master(self.game_master, reset_visibility=False)

        root = master.plotelement_set.get(name="Act one")
        child = master.plotelement_set.get(name="Scene")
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

    def test_private_masters_are_only_available_to_their_owner_and_staff(self):
        from django.contrib.auth.models import AnonymousUser

        master = self.plot.make_master(self.game_master)
        master.is_homebrew = True
        master.save()
        published = self.plot.make_master(self.game_master, name="Published")

        for user, expected in (
            (self.game_master, [master, published]),
            (self.staff, [master, published]),
            (self.other, [published]),
            (AnonymousUser(), [published]),
        ):
            with self.subTest(user=str(user)):
                self.assertCountEqual(Plot.objects.available_to(user), expected)

    def test_campaign_plots_and_their_copies_are_no_templates(self):
        template = self.plot.make_master(self.game_master)
        template.clone(campaign=self.other_campaign)

        self.assertEqual(list(Plot.objects.templates()), [template])

    def test_for_campaign_matches_world_and_epoch(self):
        from apps.rules.models import Extension

        master = self.plot.make_master(self.game_master)
        foreign = self.plot.make_master(self.game_master)
        foreign.world_extension = Extension.objects.create(
            name_de="Elsewhere", identifier="master-elsewhere", type="w"
        )
        foreign.save()

        self.assertEqual(
            list(Plot.objects.templates().for_campaign(self.other_campaign)), [master]
        )

    def test_adopting_a_template_hands_plot_and_npcs_to_the_new_owner(self):
        template = self.plot.make_master(self.author)

        adopted = template.clone(campaign=self.other_campaign, owner=self.other)

        self.assertEqual(adopted.cloned_from, template)
        self.assertEqual(adopted.created_by, self.other)
        self.assertFalse(adopted.is_homebrew)
        npc = adopted.plot_npc_set.get(name="Guide")
        self.assertEqual(npc.created_by, self.other)
        self.assertEqual(npc.npc_campaign, self.other_campaign)

    def test_deleting_a_campaign_plot_deletes_its_npcs(self):
        from apps.characters.models import Character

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

    def test_deleting_a_plot_keeps_handouts_and_locations_other_plots_use(self):
        other_plot = self.plot.make_master(self.game_master)
        other_plot.plotelement_set.first().locations.add(self.location)

        self.plot.delete_with_content()

        self.assertFalse(Handout.objects.filter(pk=self.handout.pk).exists())
        self.assertTrue(Location.objects.filter(pk=self.location.pk).exists())

    def test_deleting_a_master_deletes_its_npc_copies(self):
        from apps.characters.models import Character

        master = self.plot.make_master(self.game_master)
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

    def set_image(self, obj, name, focal=(50, 50)):
        from django.core.files.base import ContentFile

        from apps.table.tests.utils import image_bytes

        obj.image.save(name, ContentFile(image_bytes((16, 9))), save=False)
        obj.image_focal_x, obj.image_focal_y = focal
        obj.save()

    def test_master_of_a_plot_without_image_copies_the_campaign_image(self):
        self.set_image(self.campaign, "campaign.png", focal=(20, 80))

        master = self.plot.make_master(self.game_master)

        master.refresh_from_db()
        self.assertTrue(master.image)
        self.assertNotEqual(master.image.name, self.campaign.image.name)
        with master.image.open("rb") as copy, self.campaign.image.open("rb") as source:
            self.assertEqual(copy.read(), source.read())
        self.assertEqual((master.image_focal_x, master.image_focal_y), (20, 80))

    def test_master_keeps_the_plot_image_over_the_campaign_image(self):
        self.set_image(self.campaign, "campaign.png", focal=(20, 80))
        self.set_image(self.plot, "plot.png", focal=(70, 30))

        master = self.plot.make_master(self.game_master)

        master.refresh_from_db()
        self.assertIn("plot", master.image.name)
        self.assertEqual((master.image_focal_x, master.image_focal_y), (70, 30))

    def test_master_without_any_image_stays_without(self):
        master = self.plot.make_master(self.game_master)

        master.refresh_from_db()
        self.assertFalse(master.image)

    def test_plot_npcs_are_no_player_characters(self):
        from apps.characters.models import Character

        self.plot.make_master(self.game_master)

        self.assertEqual(
            list(Character.objects.filter(created_by=self.other).pc()),
            [self.player_character],
        )
        self.assertFalse(Character.objects.filter(created_by=self.game_master).pc())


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

    def test_kind_filter_separates_templates_masters_and_campaign_plots(self):
        for kind, expected in (
            ("published", [self.published]),
            ("private", [self.private_master]),
            ("campaign", [self.campaign_plot]),
        ):
            with self.subTest(kind=kind):
                response = self.client.get(self.changelist, {"kind": kind})
                self.assertEqual(response.status_code, 200)
                self.assertCountEqual(response.context["cl"].queryset, expected)

    def test_changelist_shows_the_kind_column(self):
        response = self.client.get(self.changelist, HTTP_ACCEPT_LANGUAGE="en")

        self.assertContains(response, "Private master")
        self.assertContains(response, "Published template")
        self.assertContains(response, "Campaign plot")

    def test_publish_and_make_private_only_touch_templates(self):
        self.run_action("publish_masters", self.private_master, self.campaign_plot)
        self.private_master.refresh_from_db()
        self.assertFalse(self.private_master.is_homebrew)

        self.run_action("make_private", self.published, self.campaign_plot)
        self.published.refresh_from_db()
        self.campaign_plot.refresh_from_db()
        self.assertTrue(self.published.is_homebrew)
        self.assertFalse(self.campaign_plot.is_homebrew)

    def test_make_master_copies_only_campaign_plots(self):
        self.run_action("make_masters", self.campaign_plot, self.published)

        masters = Plot.objects.templates().filter(
            is_homebrew=False, name="Campaign plot"
        )
        master = masters.get()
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

    def test_staff_game_master_sees_the_master_form(self):
        self.client.force_login(self.game_master)

        response = self.client.get(self.master_url())

        self.assertContains(response, 'value="Campaign plot"')
        self.assertContains(response, 'name="reset_visibility"')
        self.assertTrue(response.context["form"]["reset_visibility"].initial)

    def test_only_the_staff_game_master_may_master_a_plot(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.master_url()).status_code, 403)

        self.client.force_login(self.plain_game_master)
        response = self.client.get(self.master_url(self.plain_plot))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Plot.objects.templates().exists())

    def test_creating_a_master_publishes_it(self):
        self.client.force_login(self.game_master)

        response = self.client.post(
            self.master_url(),
            {"name": "My master", "reset_visibility": "on"},
            follow=True,
            HTTP_ACCEPT_LANGUAGE="en",
        )

        master = Plot.objects.templates().get()
        self.assertEqual(master.name, "My master")
        self.assertFalse(master.is_homebrew)
        self.assertEqual(master.created_by, self.game_master)
        self.assertFalse(master.plotelement_set.get().is_visible)
        self.assertContains(response, "Master created and published")
        self.assertContains(
            response, reverse("curators_desk:master_plot", kwargs={"pk": master.pk})
        )
        self.assertContains(response, "My master")
        self.assertContains(
            response, reverse("plots:toggle_master_published", kwargs={"pk": master.pk})
        )

    def test_master_form_renders_its_success_page(self):
        self.client.force_login(self.game_master)

        response = self.client.get(self.master_url())

        self.assertContains(response, 'data-fetch-form-follow-redirect="true"')

    def test_success_page_highlights_the_new_master(self):
        older = self.plot.make_master(self.game_master, name="Older master")
        self.client.force_login(self.game_master)

        response = self.client.post(
            self.master_url(),
            {"name": "New master", "reset_visibility": "on"},
            follow=True,
            HTTP_ACCEPT_LANGUAGE="en",
        )

        master = Plot.objects.templates().exclude(pk=older.pk).get()
        self.assertEqual(response.context["created"], master.pk)
        highlighted = response.content.decode().split("data-created-master")
        self.assertEqual(len(highlighted), 2)
        self.assertIn("New master", highlighted[1].split("list-group-item")[0])
        self.assertContains(response, 'data-bs-dismiss="modal"')
        self.assertNotContains(response, "<form")

    def test_invalid_master_form_shows_the_errors(self):
        self.client.force_login(self.game_master)

        response = self.client.post(
            self.master_url(), {"name": ""}, HTTP_ACCEPT_LANGUAGE="en"
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors["name"])
        self.assertContains(response, "is-invalid")
        self.assertContains(response, 'data-fetch-form="true"')
        self.assertNotContains(response, "Master created")
        self.assertFalse(Plot.objects.templates().exists())

    def test_masters_list_highlights_nothing_without_a_created_master(self):
        self.plot.make_master(self.game_master)
        self.client.force_login(self.game_master)
        url = reverse("plots:plot_masters", kwargs={"pk": self.plot.pk})

        for query in ("", "?created=abc"):
            with self.subTest(query=query):
                response = self.client.get(url + query)
                self.assertNotContains(response, "data-created-master")
                self.assertNotContains(response, "alert-success")

    def test_unchecked_reset_keeps_the_visibility(self):
        self.client.force_login(self.game_master)

        self.client.post(self.master_url(), {"name": "Open master"})

        master = Plot.objects.templates().get()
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
        cls.handout = Handout.objects.create(name="Letter", description="")
        cls.location = Location.objects.create(name="Inn", description="")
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
        cls.other_handout = Handout.objects.create(name="Other letter", description="")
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
        # Unlinked from its last part, the handout is kept in the holding element.
        self.assertTrue(
            self.plot.get_or_create_holding_element()
            .handouts.filter(pk=self.handout.pk)
            .exists()
        )

    def test_other_users_are_forbidden(self):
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

    def test_anonymous_users_are_sent_to_the_login_page(self):
        for method, url_name, kwargs, data, _status in self.cases():
            with self.subTest(url_name):
                response = self.request(method, url_name, kwargs, data)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(
                    response["Location"].startswith(str(settings.LOGIN_URL))
                )

        self.assertEqual(self.plot.plotelement_set.count(), 2)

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

    def test_template_plots_stay_staff_only(self):
        url = reverse(
            "plots:quick_create_plot_element", kwargs={"plot_pk": self.template.pk}
        )

        self.client.force_login(self.game_master)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(url).status_code, 200)


class BinaryVisibilityMigrationTests(MigratedBackTestCase):
    """plots/0029: the G/P/A section flags become binary part and link flags."""

    migrate_to = [("plots", "0028_remove_foundry_export")]
    migrated = [("plots", "0029_binary_plot_visibility")]
    add_missing_columns = False

    def setUp(self):
        super().setUp()
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Foe, FoeType, Lineage

        OldPlot = self.old_apps.get_model("plots", "Plot")
        OldPlotElement = self.old_apps.get_model("plots", "PlotElement")
        OldHandout = self.old_apps.get_model("plots", "Handout")
        OldLocation = self.old_apps.get_model("plots", "Location")

        gm = User.objects.create_user("binary-gm")
        epoch = Extension.objects.create(name_de="Epoch", identifier="b-e", type="e")
        world = Extension.objects.create(name_de="World", identifier="b-w", type="w")
        plot = OldPlot.objects.create(
            name="Plot",
            player_abstract="",
            gm_description="",
            created_by_id=gm.pk,
            world_extension_id=world.pk,
            epoch_extension_id=epoch.pk,
        )
        self.npc = Character.objects.create(
            name="Innkeeper",
            created_by=gm,
            lineage=Lineage.objects.create(name_de="Human"),
            pronoun=Pronoun.objects.create(nominative_de="they", dative_de="them"),
            currency_map=CurrencyMap.objects.create(name="Coins"),
        )
        self.foe = Foe.objects.create(
            name_de="Wolf", type=FoeType.objects.create(name_de="Beasts")
        )
        self.handout = OldHandout.objects.create(name="Letter", description="-")
        self.location = OldLocation.objects.create(name="Cellar", description="-")

        def element(name, **visibility):
            created = OldPlotElement.objects.create(plot=plot, name=name, **visibility)
            created.npc.add(self.npc.pk)
            created.foes.add(self.foe.pk)
            created.handouts.add(self.handout)
            created.locations.add(self.location)
            return created.pk

        self.hidden = element("Hidden", gm_notes_visibility="A")
        self.players = element(
            "For players",
            player_summary_visibility="P",
            npc_visibility="P",
            locations_visibility="A",
        )
        self.everyone = element(
            "For everyone",
            player_summary_visibility="A",
            foes_visibility="A",
            handouts_visibility="P",
        )

    def migrate(self, targets):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def visible_links(self, apps, element_id):
        return {
            kind
            for kind, model_name in (
                ("npc", "PlotElementNpc"),
                ("foe", "PlotElementFoe"),
                ("handout", "PlotElementHandout"),
                ("location", "PlotElementLocation"),
            )
            if apps.get_model("plots", model_name)
            .objects.get(plotelement_id=element_id)
            .is_visible
        }

    def test_forwards_keeps_the_links_and_reveals_what_players_saw(self):
        apps = self.migrate(self.migrated)

        PlotElement = apps.get_model("plots", "PlotElement")
        self.assertEqual(
            dict(PlotElement.objects.values_list("id", "is_visible")),
            {self.hidden: False, self.players: True, self.everyone: True},
        )
        self.assertEqual(self.visible_links(apps, self.hidden), set())
        self.assertEqual(self.visible_links(apps, self.players), {"npc", "location"})
        self.assertEqual(self.visible_links(apps, self.everyone), {"foe", "handout"})
        self.assertEqual(apps.get_model("plots", "PlotElementNpc").objects.count(), 3)

    def test_backwards_turns_visible_links_into_public_sections(self):
        self.migrate(self.migrated)

        apps = self.migrate(self.migrate_to)

        rows = {
            row["id"]: row
            for row in apps.get_model("plots", "PlotElement").objects.values()
        }
        self.assertEqual(rows[self.hidden]["player_summary_visibility"], "G")
        self.assertEqual(rows[self.hidden]["gm_notes_visibility"], "G")
        self.assertEqual(
            {
                field: rows[self.players][field]
                for field in (
                    "player_summary_visibility",
                    "npc_visibility",
                    "foes_visibility",
                    "handouts_visibility",
                    "locations_visibility",
                )
            },
            {
                "player_summary_visibility": "A",
                "npc_visibility": "A",
                "foes_visibility": "G",
                "handouts_visibility": "G",
                "locations_visibility": "A",
            },
        )
        self.assertEqual(rows[self.everyone]["foes_visibility"], "A")
        self.assertEqual(rows[self.everyone]["handouts_visibility"], "A")
        element = apps.get_model("plots", "PlotElement").objects.get(pk=self.players)
        self.assertEqual(list(element.npc.values_list("pk", flat=True)), [self.npc.pk])


class CampaignNpcsAndFoesIntoPlotsMigrationTests(MigratedBackTestCase):
    """plots/0027: campaign NPCs and foes move into the campaign plot.

    It runs on the schema that still has ``Character.npc_campaign``.
    """

    migrate_to = [
        ("characters", "0040_backfill_plot_npc_campaign"),
        ("plots", "0027_campaign_npcs_and_foes_into_plots"),
        ("campaigns", "0035_remove_scene_and_handout"),
    ]

    def setUp(self):
        super().setUp()
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Foe, FoeType, Lineage

        self.gm = User.objects.create_user("migration-gm")
        epoch = Extension.objects.create(
            name_de="Epoch", identifier="m-epoch", type="e"
        )
        world = Extension.objects.create(
            name_de="World", identifier="m-world", type="w"
        )
        self.extra = Extension.objects.create(
            name_de="Extra", identifier="m-extra", type="x"
        )
        currency_map = CurrencyMap.objects.create(name="Coins")
        campaign_fields = {
            "created_by": self.gm,
            "world_extension": world,
            "epoch_extension": epoch,
            "currency_map": currency_map,
        }
        self.unplotted = Campaign.objects.create(name="No plot", **campaign_fields)
        self.unplotted.extensions.add(self.extra)
        self.plotted = Campaign.objects.create(name="With plot", **campaign_fields)
        self.empty = Campaign.objects.create(name="Empty", **campaign_fields)
        self.plot = Plot.objects.create(
            name="Existing plot",
            player_abstract="",
            gm_description="",
            created_by=self.gm,
            campaign=self.plotted,
            world_extension=world,
            epoch_extension=epoch,
        )
        self.scene = PlotElement.objects.create(
            plot=self.plot, name="Scene", ordering=3
        )

        lineage = Lineage.objects.create(name_de="Human")
        pronoun = Pronoun.objects.create(nominative_de="they", dative_de="them")

        OldCharacter = self.old_apps.get_model("characters", "Character")

        def character(name, npc_campaign=None, **fields):
            created = Character.objects.create(
                name=name,
                created_by=self.gm,
                lineage=lineage,
                pronoun=pronoun,
                currency_map=currency_map,
                **fields,
            )
            OldCharacter.objects.filter(pk=created.pk).update(
                npc_campaign_id=npc_campaign.pk if npc_campaign else None
            )
            return created

        self.innkeeper = character("Innkeeper", npc_campaign=self.unplotted)
        self.guard = character("Guard", npc_campaign=self.unplotted)
        self.pc_and_npc = character(
            "Baba", campaign=self.unplotted, npc_campaign=self.unplotted
        )
        self.player = character("Player", campaign=self.unplotted)
        self.ghost = character("Ghost", npc_campaign=self.plotted, plot=self.plot)
        self.scene.npc.add(self.ghost)
        self.ghost_copy = character("Ghost", npc_campaign=self.plotted)
        self.lantern = character("Lantern", npc_campaign=self.plotted)

        beasts = FoeType.objects.create(name_de="Beasts")
        CampaignFoe = self.old_apps.get_model("campaigns", "CampaignFoe")
        self.wolf = Foe.objects.create(name_de="Wolf", type=beasts)
        self.bat = Foe.objects.create(name_de="Bat", type=beasts)
        self.scene.foes.add(self.bat)
        for campaign, foe in (
            (self.unplotted, self.wolf),
            (self.unplotted, self.wolf),
            (self.plotted, self.bat),
            (self.plotted, self.wolf),
        ):
            CampaignFoe.objects.create(campaign_id=campaign.pk, foe_id=foe.pk)

    def run_migration(self, direction):
        import importlib

        migration = importlib.import_module(
            "apps.plots.migrations.0027_campaign_npcs_and_foes_into_plots"
        )
        if direction == "forwards":
            migration.move_campaign_npcs_and_foes_into_plots(self.old_apps, None)
        else:
            migration.remove_holding_elements_and_stub_plots(self.old_apps, None)
        return migration

    def holding_element(self, plot):
        return plot.plotelement_set.get(name="NPCs and foes", parent=None)

    def test_campaign_without_plot_gets_a_stub_plot_with_its_npcs_and_foes(self):
        migration = self.run_migration("forwards")

        stub = Plot.objects.get(campaign=self.unplotted)
        self.assertEqual(stub.name, "No plot")
        self.assertEqual(stub.language, "de")
        self.assertEqual(stub.gm_description, migration.STUB_PLOT_MARKER)
        self.assertEqual(stub.created_by, self.gm)
        self.assertEqual(list(stub.extensions.all()), [self.extra])
        element = self.holding_element(stub)
        self.assertEqual(element.ordering, 0)
        self.assertFalse(element.is_visible)
        self.assertEqual(
            set(element.npc.all()), {self.innkeeper, self.guard, self.pc_and_npc}
        )
        self.assertEqual(list(element.foes.all()), [self.wolf])
        for npc in element.npc.all():
            self.assertEqual(npc.plot, stub)
        self.assertFalse(Plot.objects.filter(campaign=self.empty).exists())

    def test_character_that_is_pc_and_npc_becomes_a_plot_npc(self):
        self.run_migration("forwards")

        self.pc_and_npc.refresh_from_db()
        self.player.refresh_from_db()
        self.assertIsNone(self.pc_and_npc.campaign)
        self.assertEqual(self.pc_and_npc.npc_campaign, self.unplotted)
        self.assertEqual(self.player.campaign, self.unplotted)
        self.assertIsNone(self.player.plot)

    def test_existing_plot_gets_a_holding_element_and_loses_clone_duplicates(self):
        from apps.characters.models import Character

        self.run_migration("forwards")

        self.assertEqual(Plot.objects.filter(campaign=self.plotted).count(), 1)
        element = self.holding_element(self.plot)
        self.assertEqual(element.ordering, 4)
        self.assertEqual(list(element.npc.all()), [self.lantern])
        self.assertEqual(list(element.foes.all()), [self.wolf])
        self.lantern.refresh_from_db()
        self.assertEqual(self.lantern.plot, self.plot)
        self.assertFalse(Character.objects.filter(pk=self.ghost_copy.pk).exists())
        self.assertEqual(list(self.scene.npc.all()), [self.ghost])

    def test_running_it_again_changes_nothing(self):
        Character = self.old_apps.get_model("characters", "Character")

        self.run_migration("forwards")
        state = (
            list(Plot.objects.values_list("id", "campaign_id")),
            list(PlotElement.objects.values_list("id", "plot_id", "ordering")),
            list(
                PlotElement.npc.through.objects.values_list("plotelement", "character")
            ),
            list(PlotElement.foes.through.objects.values_list("plotelement", "foe")),
            list(
                Character.objects.values_list("id", "campaign", "npc_campaign", "plot")
            ),
        )
        self.run_migration("forwards")

        self.assertEqual(
            state,
            (
                list(Plot.objects.values_list("id", "campaign_id")),
                list(PlotElement.objects.values_list("id", "plot_id", "ordering")),
                list(
                    PlotElement.npc.through.objects.values_list(
                        "plotelement", "character"
                    )
                ),
                list(
                    PlotElement.foes.through.objects.values_list("plotelement", "foe")
                ),
                list(
                    Character.objects.values_list(
                        "id", "campaign", "npc_campaign", "plot"
                    )
                ),
            ),
        )

    def test_reverse_removes_holding_elements_and_stub_plots(self):
        self.run_migration("forwards")
        self.run_migration("backwards")

        self.assertFalse(Plot.objects.filter(campaign=self.unplotted).exists())
        self.assertEqual(list(self.plot.plotelement_set.all()), [self.scene])
        self.assertEqual(list(self.scene.npc.all()), [self.ghost])
        for npc in (self.innkeeper, self.lantern, self.pc_and_npc):
            npc.refresh_from_db()
            self.assertIsNone(npc.plot)
        self.ghost.refresh_from_db()
        self.assertEqual(self.ghost.plot, self.plot)
        self.assertIsNone(self.pc_and_npc.campaign)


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
        cls.location = Location.objects.create(name="Old mill", description="-")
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

    def test_game_master_toggles_a_part(self):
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

    def test_only_the_game_master_changes_visibility(self):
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

    def test_game_master_toggles_one_link(self):
        self.client.force_login(self.game_master)
        url = self.link_url(
            "plots:plot_element_link_visibility", "location", self.location.pk
        )

        response = self.client.post(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["is_visible"], True)
        self.assertTrue(self.chapter.plotelementlocation_set.get().is_visible)
        self.assertContains(self.register(self.player), "Old mill")
        self.client.force_login(self.game_master)
        self.assertFalse(self.client.post(url).json()["is_visible"])
        self.assertNotContains(self.register(self.player), "Old mill")

    def test_links_are_looked_up_through_the_part(self):
        self.client.force_login(self.game_master)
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

    def test_a_visible_link_shows_its_hidden_part_as_title_only_context(self):
        self.secret.plotelementnpc_set.update(is_visible=True)
        self.secret.player_summary = "Not for players"
        self.secret.save()

        response = self.plot_view(self.player)

        self.assertContains(response, "Secret scene")
        self.assertContains(response, "Hidden informant")
        self.assertNotContains(response, "Not for players")
        self.assertNotContains(response, "Shh")

    def test_hidden_ancestors_of_a_shown_part_stay_as_context(self):
        from apps.plots.visibility import campaign_plot_context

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
        self.assertContains(response, "Open chapter")
        self.assertNotContains(response, "Everyone reads this.")
        self.assertContains(response, "A torn map")
        self.assertNotContains(response, "Hidden informant")
        self.assertNotContains(response, "Shh")

    def test_game_master_notes_are_never_shown_to_players(self):
        PlotElement.objects.filter(pk=self.secret.pk).update(is_visible=True)

        self.assertContains(self.plot_view(self.game_master), "Shh")
        self.assertNotContains(self.plot_view(self.player), "Shh")
        self.assertNotContains(self.plot_view(self.game_master, as_player=True), "Shh")

    def test_removing_a_link_here_keeps_it_elsewhere_in_the_plot(self):
        self.secret.locations.add(self.location)

        response = self.remove_link("location", self.location.pk, "here")

        self.assertEqual(response.json(), {"status": "ok", "scope": "here"})
        self.assertFalse(self.chapter.locations.exists())
        self.assertEqual(self.secret.locations.get(), self.location)

    def test_removing_the_last_link_keeps_material_in_the_holding_element(self):
        self.remove_link("location", self.location.pk, "here")

        self.assertFalse(self.chapter.locations.exists())
        holding = self.plot.get_or_create_holding_element()
        link = holding.plotelementlocation_set.get()
        self.assertEqual(link.location, self.location)
        self.assertFalse(link.is_visible)

    def test_removing_a_link_from_the_plot_unlinks_every_part(self):
        from apps.characters.models import Character

        self.chapter.npc.add(self.npc)
        self.secret.foes.add(self.foe)
        self.chapter.foes.add(self.foe)

        self.remove_link("foe", self.foe.pk, "plot")

        self.assertFalse(self.chapter.foes.exists())
        self.assertFalse(self.secret.foes.exists())
        self.assertTrue(type(self.foe).objects.filter(pk=self.foe.pk).exists())

        self.remove_link("npc", self.npc.pk, "plot")

        self.assertFalse(self.chapter.npc.exists())
        self.assertFalse(self.secret.npc.exists())
        # An unlinked plot NPC stays in the plot, unassigned.
        self.assertEqual(Character.objects.get(pk=self.npc.pk).plot, self.plot)
        self.assertEqual(list(self.plot.unassigned_npcs()), [self.npc])

    def test_removing_from_the_plot_keeps_links_of_other_plots(self):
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

        self.remove_link("location", self.location.pk, "plot")

        self.assertFalse(self.chapter.locations.exists())
        self.assertEqual(other.locations.get(), self.location)

    def test_deleting_a_link_deletes_the_object(self):
        from apps.characters.models import Character

        handout = Handout.objects.create(name="Note", description="-")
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

    def test_foes_and_foreign_npcs_cannot_be_deleted(self):
        from apps.characters.models import Character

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

    def test_material_another_plot_uses_cannot_be_deleted(self):
        PlotElement.objects.create(
            plot=Plot.objects.create(
                name="Other plot",
                epoch_extension=self.plot.epoch_extension,
                world_extension=self.plot.world_extension,
                created_by=self.game_master,
            ),
            name="Elsewhere",
        ).locations.add(self.location)

        response = self.remove_link("location", self.location.pk, "delete")

        self.assertEqual(response.status_code, 403)
        self.assertTrue(Location.objects.filter(pk=self.location.pk).exists())

    def test_unknown_remove_scopes_are_rejected(self):
        response = self.remove_link("location", self.location.pk, "everywhere")

        self.assertEqual(response.status_code, 400)
        self.assertTrue(self.chapter.locations.exists())

    def test_node_offers_link_tools_to_the_game_master(self):
        self.client.force_login(self.game_master)

        response = self.node()

        self.assertEqual(response.status_code, 200)
        link = {
            "pk": self.chapter.pk,
            "kind": "location",
            "object_pk": self.location.pk,
        }
        for name, kwargs in (
            # Kinds without links are offered in the part's link menu ...
            ("plots:select_plot_npc", {"pk": self.chapter.pk}),
            ("plots:select_plot_foe", {"pk": self.chapter.pk}),
            ("plots:create_handout", {"plot_element_pk": self.chapter.pk}),
            # ... a linked kind gets a "+" after its chips.
            ("plots:create_location", {"plot_element_pk": self.chapter.pk}),
            (
                "plots:update_location",
                {"plot_element_pk": self.chapter.pk, "pk": self.location.pk},
            ),
            ("plots:plot_element_link_visibility", link),
            ("plots:remove_plot_element_link_modal", link),
            (
                "plots:plot_element_visibility",
                {"pk": self.chapter.pk, "action": "toggle"},
            ),
        ):
            with self.subTest(url=name):
                self.assertContains(response, reverse(name, kwargs=kwargs))

    def test_slot_endpoints_update_the_node_and_register(self):
        self.client.force_login(self.game_master)

        assign = self.client.post(
            reverse(
                "plots:assign_plot_foe",
                kwargs={"pk": self.chapter.pk, "foe_pk": self.foe.pk},
            )
        )
        self.assertEqual(assign.status_code, 200)
        self.assertContains(self.node(), "Marsh troll")
        register = self.client.get(
            reverse(
                "plots:xhr_campaign_plot_register",
                kwargs={"campaign_pk": self.campaign.pk, "plot_pk": self.plot.pk},
            )
        )
        self.assertContains(register, "Marsh troll")

        remove = self.client.post(
            reverse(
                "plots:delete_location",
                kwargs={"plot_element_pk": self.chapter.pk, "pk": self.location.pk},
            )
        )
        self.assertEqual(remove.status_code, 200)
        self.assertNotContains(self.node(), "Old mill")

    def test_node_keeps_hidden_elements_from_players(self):
        self.assertContains(self.node(self.player), "Everyone reads this.")
        self.assertEqual(self.node(self.player, self.secret).content, b"")
        self.assertContains(self.node(self.game_master, self.secret), "Secret scene")

    def test_game_master_gets_inline_controls_without_an_edit_mode(self):
        response = self.plot_view(self.game_master)

        self.assertContains(response, "spine-node-controls")
        self.assertContains(response, "Secret scene")
        self.assertContains(response, gettext("Player preview"))
        self.assertNotContains(response, "data-plot-mode-toggle")
        self.assertContains(
            response,
            reverse(
                "plots:quick_create_plot_element", kwargs={"plot_pk": self.plot.pk}
            ),
        )

    def test_view_as_player_hides_veiled_content_and_controls(self):
        response = self.plot_view(self.game_master, as_player=True)

        self.assertContains(response, "Everyone reads this.")
        self.assertContains(response, gettext("Player preview"))
        self.assertNotContains(response, "Secret scene")
        self.assertNotContains(response, "spine-node-controls")
        self.assertNotContains(response, "is-veiled")

    def test_nodes_can_collapse_and_tell_what_they_hide(self):
        response = self.plot_view(self.game_master)

        self.assertContains(response, "data-spine-collapse", count=2)
        self.assertContains(
            response,
            ngettext("%(counter)s part", "%(counter)s parts", 1) % {"counter": 1},
        )
        location_label = ngettext(
            "%(counter)s location", "%(counter)s locations", 1
        ) % {"counter": 1}
        self.assertContains(response, f'title="{location_label}"')
        # Every collapsible node has one slot per content type, filled or empty.
        self.assertContains(response, 'class="spine-meta-slot', count=10)

        # The player sees no parts below the open chapter, only its text.
        response = self.plot_view(self.player)
        self.assertContains(response, "data-spine-collapse", count=1)
        self.assertNotContains(
            response,
            ngettext("%(counter)s part", "%(counter)s parts", 1) % {"counter": 1},
        )

    def test_long_register_groups_offer_show_all(self):
        for number in range(10):
            location = Location.objects.create(name=f"Place {number}", description="-")
            self.chapter.locations.add(location)

        response = self.plot_view(self.game_master)

        self.assertContains(response, "data-register-more", count=1)
        self.assertContains(response, 'class="is-overflow"', count=3)
        self.assertNotContains(response, "data-register-filter")

    def register(self, user, as_player=False):
        self.client.force_login(user)
        url = reverse(
            "plots:xhr_campaign_plot_register",
            kwargs={"campaign_pk": self.campaign.pk, "plot_pk": self.plot.pk},
        )
        return self.client.get(f"{url}?as_player=1" if as_player else url)

    def test_parts_with_content_start_collapsed(self):
        response = self.plot_view(self.game_master)

        # Both parts with content render collapsed; the script opens stored ones.
        self.assertContains(response, ' is-collapsed"', count=2)
        self.assertNotContains(response, 'aria-expanded="true"')

    def test_player_preview_survives_a_node_refresh(self):
        PlotElement.objects.filter(pk=self.chapter.pk).update(gm_notes="GM only note")
        self.client.force_login(self.game_master)
        url = reverse(
            "plots:xhr_campaign_plot_element",
            kwargs={"campaign_pk": self.campaign.pk, "pk": self.chapter.pk},
        )

        self.assertContains(self.client.get(url), "GM only note")
        response = self.client.get(f"{url}?as_player=1")
        self.assertContains(response, "Everyone reads this.")
        self.assertNotContains(response, "GM only note")
        self.assertNotContains(response, "spine-node-controls")
        self.assertNotContains(response, "is-veiled")
        hidden = reverse(
            "plots:xhr_campaign_plot_element",
            kwargs={"campaign_pk": self.campaign.pk, "pk": self.secret.pk},
        )
        self.assertEqual(self.client.get(f"{hidden}?as_player=1").content, b"")

    def test_player_preview_survives_a_register_refresh(self):
        self.assertContains(self.register(self.game_master), "Hidden informant")

        response = self.register(self.game_master, as_player=True)

        self.assertNotContains(response, "Hidden informant")
        self.assertNotContains(response, "Old mill")
        self.assertNotContains(response, "is-veiled")
        self.assertNotContains(response, "hx-get")

    def test_preview_chips_open_preview_sidebars(self):
        self.chapter.plotelementlocation_set.update(is_visible=True)
        sidebar_url = reverse(
            "campaigns:xhr_location_sidebar",
            kwargs={"campaign_pk": self.campaign.pk, "pk": self.location.pk},
        )

        self.assertContains(
            self.plot_view(self.game_master, as_player=True),
            f'data-sidebar-right-url="{sidebar_url}?as_player=1"',
        )
        self.assertContains(
            self.plot_view(self.game_master),
            f'data-sidebar-right-url="{sidebar_url}"',
        )
        self.assertNotContains(self.plot_view(self.player), "?as_player=1")

    def test_player_preview_sidebars_hide_veiled_content(self):
        self.client.force_login(self.game_master)
        sidebars = {
            "location": reverse(
                "campaigns:xhr_location_sidebar",
                kwargs={"campaign_pk": self.campaign.pk, "pk": self.location.pk},
            ),
            "npc": reverse(
                "campaigns:xhr_character_sidebar",
                kwargs={"pk": self.npc.pk, "sidebar_template": "character"},
            ),
        }
        for name, url in sidebars.items():
            with self.subTest(sidebar=name):
                self.assertEqual(self.client.get(url).status_code, 200)
                self.assertIn(
                    self.client.get(f"{url}?as_player=1").status_code, (403, 404)
                )

    def test_player_preview_sidebars_offer_no_game_master_controls(self):
        self.chapter.plotelementlocation_set.update(is_visible=True)
        self.client.force_login(self.game_master)
        url = reverse(
            "campaigns:xhr_location_sidebar",
            kwargs={"campaign_pk": self.campaign.pk, "pk": self.location.pk},
        )

        self.assertTrue(self.client.get(url).context["may_edit"])
        response = self.client.get(f"{url}?as_player=1")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["may_edit"])

    def test_the_preview_flag_widens_nothing_for_other_users(self):
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.assertNotContains(self.register(user, as_player=True), "Old mill")
                self.client.force_login(user)
                url = reverse(
                    "campaigns:xhr_location_sidebar",
                    kwargs={"campaign_pk": self.campaign.pk, "pk": self.location.pk},
                )
                self.assertEqual(self.client.get(f"{url}?as_player=1").status_code, 404)

    def test_gm_toolbar_keeps_rare_actions_in_one_menu(self):
        response = self.plot_view(self.game_master)

        self.assertNotContains(response, "dramaturgy-plot-details")
        self.assertNotContains(response, gettext("Edit plot details"))
        self.assertContains(response, "dramaturgy-gm-menu", count=1)
        self.assertContains(
            response,
            reverse("campaigns:xhr_remove_plot_modal", kwargs={"pk": self.campaign.pk}),
        )
        preview = self.plot_view(self.game_master, as_player=True)
        self.assertContains(preview, gettext("Player preview"))
        self.assertNotContains(preview, "dramaturgy-gm-menu")

    def test_game_master_edits_every_text_in_place(self):
        response = self.plot_view(self.game_master)

        plot_url = reverse("plots:inline_plot_field", kwargs={"pk": self.plot.pk})
        self.assertContains(response, f'data-inline-edit-url="{plot_url}"', count=3)
        for element in (self.chapter, self.secret):
            with self.subTest(element=element.name):
                element_url = reverse(
                    "plots:inline_plot_element_field", kwargs={"pk": element.pk}
                )
                self.assertContains(
                    response, f'data-inline-edit-url="{element_url}"', count=3
                )
        for field in (
            "name",
            "player_abstract",
            "gm_description",
            "player_summary",
            "gm_notes",
        ):
            with self.subTest(field=field):
                self.assertContains(response, f'data-inline-edit-field="{field}"')
        self.assertContains(
            response,
            f'data-inline-edit-event-after="refresh-campaign-plot-element-{self.chapter.pk}"',
        )
        self.assertContains(
            response, "<template data-inline-edit-raw>Everyone reads this.</template>"
        )

    def test_empty_texts_show_placeholders_to_the_game_master(self):
        response = self.plot_view(self.game_master)

        # The secret part has no summary, the chapter no GM notes.
        self.assertContains(
            response,
            f'data-inline-edit-placeholder="{gettext("Add player summary…")}"',
            count=2,
        )
        self.assertContains(
            response, "<template data-inline-edit-raw></template>", count=4
        )
        self.assertContains(response, "<div data-inline-edit-display></div>", count=4)

    def test_parts_have_a_menu_instead_of_an_edit_drawer(self):
        response = self.plot_view(self.game_master)

        self.assertNotContains(response, "data-spine-edit")
        self.assertNotContains(response, "data-spine-drawer")
        self.assertContains(response, "spine-more-menu", count=2)
        self.assertContains(
            response, f'data-spine-move="up" data-spine-move-element="{self.secret.pk}"'
        )
        self.assertContains(
            response,
            f'data-spine-move="down" data-spine-move-element="{self.secret.pk}"',
        )
        self.assertContains(
            response,
            reverse("plots:delete_plot_element", kwargs={"pk": self.secret.pk}),
        )

    def test_player_preview_and_players_get_no_inline_editors(self):
        for user, as_player in ((self.game_master, True), (self.player, False)):
            with self.subTest(user=user.username, as_player=as_player):
                response = self.plot_view(user, as_player=as_player)

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Open chapter")
                self.assertNotContains(response, "data-inline-edit")
                self.assertNotContains(response, "spine-more-menu")

    def test_players_cannot_use_the_player_preview_to_see_controls(self):
        response = self.plot_view(self.player, as_player=True)

        self.assertNotContains(response, gettext("Player preview"))
        self.assertNotContains(response, "spine-node-controls")
        self.assertNotContains(response, "Secret scene")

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
                "fate": "holding",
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

    def test_remove_modal_offers_only_deleting_in_the_holding_element(self):
        holding = self.plot.get_or_create_holding_element()
        handout = Handout.objects.create(name="Waiting note", description="-")
        holding.handouts.add(handout)

        response = self.remove_modal("handout", handout.pk, element=holding)

        # Unlinked from the holding element, it would only come back there.
        self.assertFalse(response.context["offer_here"])
        self.assertNotContains(response, "?scope=here")
        self.assertContains(response, "?scope=delete")

    def test_remove_modal_offers_the_whole_plot_for_shared_foes(self):
        self.chapter.foes.add(self.foe)
        self.secret.foes.add(self.foe)

        response = self.remove_modal("foe", self.foe.pk)

        self.assertEqual(
            self.remove_options(response),
            {
                "fate": None,
                "offer_here": True,
                "offer_plot": True,
                "offer_delete": False,
                "other_parts": 1,
            },
        )
        self.assertContains(response, gettext("Unlink from this part"))
        self.assertContains(response, "?scope=plot")

    def test_remove_modal_offers_deleting_material_used_in_several_parts(self):
        self.secret.locations.add(self.location)

        response = self.remove_modal("location", self.location.pk)

        self.assertEqual(
            self.remove_options(response),
            {
                "fate": "holding",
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

    def test_remove_scope_may_come_in_the_query(self):
        self.chapter.foes.add(self.foe)
        self.secret.foes.add(self.foe)
        self.client.force_login(self.game_master)

        response = self.client.post(
            self.link_url("plots:remove_plot_element_link", "foe", self.foe.pk)
            + "?scope=plot"
        )

        self.assertEqual(response.json()["scope"], "plot")
        self.assertFalse(self.foe.plotelement_set.exists())

    def test_part_toggle_reports_the_part_and_its_ancestors(self):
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

    def test_link_toggle_reports_part_states_and_the_register_entry(self):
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

    def test_eyes_update_in_place_instead_of_refreshing_the_plot(self):
        self.chapter.foes.add(self.foe)

        response = self.plot_view(self.game_master)

        # Two part eyes, three chip eyes (location, foe, NPC).
        self.assertContains(
            response,
            'data-action-trigger-response-event="plot-visibility-toggled"',
            count=5,
        )
        self.assertNotContains(response, "data-spine-refocus")
        # Only the Delete entries of the two parts' menus re-render the plot.
        self.assertContains(
            response, 'data-action-trigger-event-after="refresh-campaign-plot"', count=2
        )
        self.assertContains(response, f'data-part-eye="{self.secret.pk}"')
        self.assertContains(
            response, f'data-plot-link="{self.chapter.pk}-foe-{self.foe.pk}"'
        )
        self.assertContains(
            response, f'data-plot-register-item="location-{self.location.pk}"'
        )
        self.assertContains(response, "data-part-eye-note hidden")

    def test_register_entries_keep_a_hidden_mark_for_visible_content(self):
        self.chapter.plotelementlocation_set.update(is_visible=True)

        response = self.register(self.game_master)

        self.assertContains(
            response,
            'data-visibility-mark title="{}" hidden'.format(
                gettext("Only you can see this")
            ),
        )
        # The player's register has no marks at all.
        self.assertNotContains(self.register(self.player), "data-visibility-mark")

    def test_the_player_summary_carries_no_visibility_mark(self):
        import re

        PlotElement.objects.filter(pk=self.secret.pk).update(player_summary="Psst")

        content = self.plot_view(self.game_master).content.decode()

        summaries = re.findall(
            r'<div class="spine-node-summary[^"]*">(.*?)</div>\s*</div>', content, re.S
        )
        self.assertEqual(len(summaries), 2)
        for summary in summaries:
            self.assertNotIn("dramaturgy-mark", summary)
        self.assertIn("dramaturgy-mark", content.split(gettext("GM notes"), 1)[1])

    def test_part_eye_tells_hidden_visible_and_title_only_parts(self):
        PlotElement.objects.filter(pk=self.chapter.pk).update(is_visible=False)
        PlotElement.objects.filter(pk=self.secret.pk).update(is_visible=True)

        response = self.plot_view(self.game_master)

        self.assertContains(response, 'class="spine-part-eye is-title-only"', count=1)
        self.assertContains(response, 'class="spine-part-eye is-visible"', count=1)
        self.assertContains(response, gettext("Players see only the title"))

    def test_player_preview_has_no_link_or_visibility_tools(self):
        self.chapter.foes.add(self.foe)

        gm_view = self.plot_view(self.game_master)
        preview = self.plot_view(self.game_master, as_player=True)

        for marker in (
            "spine-part-eye",
            "dramaturgy-chip-tool",
            "spine-add-link",
            "spine-add-menu",
        ):
            with self.subTest(marker=marker):
                self.assertContains(gm_view, marker)
                self.assertNotContains(preview, marker)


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
        cls.mill = Location.objects.create(name="Old mill", description="A ruin")
        cls.other.locations.add(cls.mill)
        cls.letter = Handout.objects.create(name="Letter", description="Sealed")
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

    def test_short_lists_have_no_filter(self):
        response = self.client.get(
            reverse(
                "plots:create_location", kwargs={"plot_element_pk": self.chapter.pk}
            )
        )

        self.assertNotContains(response, 'class="plot-picker-search"')

    def test_location_picker_assigns_plot_locations_and_creates_new_ones(self):
        response = self.client.get(
            reverse(
                "plots:create_location", kwargs={"plot_element_pk": self.chapter.pk}
            )
        )

        self.assertTemplateUsed(response, "plots/sidebar/select_material.html")
        self.assertContains(
            response,
            reverse(
                "plots:assign_location",
                kwargs={
                    "plot_element_pk": self.chapter.pk,
                    "location_pk": self.mill.pk,
                },
            ),
        )
        self.assertContains(response, 'data-fetch-form-close="sidebar"')
        self.assertContains(
            response,
            f'data-fetch-form-event-after="refresh-campaign-plot-element-{self.chapter.pk}"',
        )

        response = self.client.post(
            reverse(
                "plots:create_location", kwargs={"plot_element_pk": self.chapter.pk}
            ),
            {"name": "Cave", "description": "Dark"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.chapter.locations.filter(name="Cave").exists())

    def test_handout_picker_leaves_out_handouts_of_this_part(self):
        response = self.client.get(
            reverse("plots:create_handout", kwargs={"plot_element_pk": self.chapter.pk})
        )

        self.assertNotContains(response, "Sealed")
        self.assertEqual(active_picker_tab(response), "create")

    def test_invalid_new_location_stays_in_the_sidebar_with_errors(self):
        response = self.client.post(
            reverse(
                "plots:create_location", kwargs={"plot_element_pk": self.chapter.pk}
            ),
            {"name": "", "description": ""},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "plots/sidebar/select_material.html")
        self.assertContains(response, "is-invalid")

    def test_handout_edit_sidebar_offers_save_and_remove(self):
        response = self.client.get(
            reverse(
                "plots:update_handout",
                kwargs={"plot_element_pk": self.chapter.pk, "pk": self.letter.pk},
            )
        )

        self.assertTemplateUsed(response, "plots/sidebar/edit_material.html")
        self.assertContains(response, 'class="plot-material-sigil"')
        self.assertContains(
            response,
            reverse(
                "plots:delete_handout",
                kwargs={"plot_element_pk": self.chapter.pk, "pk": self.letter.pk},
            ),
        )

    def test_pickers_stay_closed_to_players(self):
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

    def test_node_opens_locations_and_handouts_in_the_sidebar(self):
        response = self.client.get(
            reverse(
                "plots:xhr_campaign_plot_element",
                kwargs={"campaign_pk": self.plot.campaign_id, "pk": self.chapter.pk},
            )
        )

        for name, kwargs in (
            ("plots:create_location", {"plot_element_pk": self.chapter.pk}),
            ("plots:create_handout", {"plot_element_pk": self.chapter.pk}),
            (
                "plots:update_handout",
                {"plot_element_pk": self.chapter.pk, "pk": self.letter.pk},
            ),
        ):
            with self.subTest(url=name):
                self.assertContains(
                    response, f'data-sidebar-right-url="{reverse(name, kwargs=kwargs)}"'
                )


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

    def kickoff_url(self, plot=None):
        return reverse("plots:plot_kickoff", kwargs={"plot_pk": (plot or self.plot).pk})

    def test_game_master_sees_the_wizard_instead_of_the_empty_spine(self):
        response = self.plot_view()

        self.assertContains(response, self.kickoff_url())
        self.assertContains(response, "Set up your plot")
        self.assertContains(response, 'value="Old premise"', count=0)
        self.assertContains(response, "Old premise")
        self.assertContains(response, "Start empty")
        self.assertNotContains(response, "This plot has no chapters yet.")
        self.assertNotContains(response, "dramaturgy-add-chapter")

    def test_players_and_the_player_preview_never_see_the_wizard(self):
        preview = self.plot_view(query="?as_player=1")
        self.client.force_login(self.player)
        player = self.plot_view()

        for response in (preview, player):
            with self.subTest(response=response):
                self.assertNotContains(response, self.kickoff_url())
                self.assertContains(response, "Nothing to read here yet.")

    def test_wizard_ignores_the_holding_element(self):
        holding = self.plot.get_or_create_holding_element()

        self.assertContains(self.plot_view(), self.kickoff_url())

        PlotElement.objects.create(plot=self.plot, name="Act one")
        response = self.plot_view()
        self.assertNotContains(response, self.kickoff_url())
        self.assertContains(response, "dramaturgy-add-chapter")
        self.assertTrue(PlotElement.objects.filter(pk=holding.pk).exists())

    def test_master_plots_keep_the_plain_empty_state(self):
        master = Plot.objects.create(
            name="Empty master",
            player_abstract="",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            created_by=self.staff,
        )
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("plots:xhr_master_plot_view", kwargs={"plot_pk": master.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertContains(response, "This plot has no chapters yet.")
        self.assertNotContains(response, "Set up your plot")
        self.assertEqual(self.kickoff({}, plot=master).status_code, 404)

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

    def test_every_step_may_stay_empty(self):
        response = self.kickoff({})

        self.assertEqual(response.status_code, 302)
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.name, "Moor")
        self.assertEqual(self.plot.player_abstract, "Old premise")
        chapter = self.plot.plotelement_set.get()
        self.assertEqual(chapter.name, "Chapter one")
        self.assertFalse(chapter.locations.exists())
        self.assertFalse(chapter.npc.exists())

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

    def test_only_the_game_master_may_kick_off(self):
        for user, status in ((self.player, 403), (self.stranger, 403)):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.kickoff({}).status_code, status)
        self.client.logout()
        self.assertEqual(self.kickoff({}).status_code, 302)
        self.assertFalse(self.plot.plotelement_set.exists())

    def test_a_plot_with_chapters_is_not_kicked_off_again(self):
        PlotElement.objects.create(plot=self.plot, name="Act one")

        self.assertEqual(self.kickoff({}).status_code, 409)
        self.assertEqual(self.plot.plotelement_set.count(), 1)

    def test_new_chapters_come_before_the_holding_element(self):
        holding = self.plot.get_or_create_holding_element()

        self.kickoff({"structure": "three_acts"})

        names = list(
            self.plot.plotelement_set.filter(parent=None)
            .order_by("ordering")
            .values_list("name", flat=True)
        )
        self.assertEqual(names, ["Setup", "Confrontation", "Finale", holding.name])

    def test_writing_an_own_plot_adds_no_hint_element(self):
        campaign = self.Campaign.objects.create(
            name="No plot yet",
            created_by=self.game_master,
            world_extension=self.world,
            epoch_extension=self.epoch,
            currency_map=self.currency,
        )

        response = self.client.post(
            reverse("plots:create_own_plot", kwargs={"campaign_pk": campaign.pk})
        )

        self.assertEqual(response.status_code, 200)
        campaign.refresh_from_db()
        self.assertFalse(campaign.plot.plotelement_set.exists())

    def test_an_own_plot_takes_the_campaign_name_epoch_and_extensions(self):
        from apps.rules.models import Extension

        extension = Extension.objects.create(
            name_de="Own plot extension", identifier="own_plot_ext", type="x"
        )
        campaign = self.Campaign.objects.create(
            name="Scoped campaign",
            created_by=self.game_master,
            world_extension=self.world,
            epoch_extension=self.epoch,
            currency_map=self.currency,
        )
        campaign.extensions.add(extension)

        self.client.post(
            reverse("plots:create_own_plot", kwargs={"campaign_pk": campaign.pk})
        )

        plot = Plot.objects.get(campaign=campaign)
        self.assertEqual(plot.name, "Scoped campaign")
        self.assertEqual(plot.epoch_extension, self.epoch)
        self.assertEqual(plot.world_extension, self.world)
        self.assertEqual(list(plot.extensions.all()), [extension])

    def test_only_the_game_master_creates_an_own_plot_and_only_once(self):
        campaign = self.Campaign.objects.create(
            name="Guarded campaign",
            created_by=self.game_master,
            world_extension=self.world,
            epoch_extension=self.epoch,
            currency_map=self.currency,
        )
        url = reverse("plots:create_own_plot", kwargs={"campaign_pk": campaign.pk})
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertFalse(Plot.objects.filter(campaign=campaign).exists())

        self.client.force_login(self.game_master)
        self.client.post(url)
        self.assertEqual(self.client.post(url).status_code, 409)
        self.assertEqual(Plot.objects.filter(campaign=campaign).count(), 1)

    def test_quick_npc_belongs_to_the_plot_and_its_game_master(self):
        from apps.characters.models import CharacterSkill
        from apps.plots.npcs import create_quick_npc
        from apps.rules.models import Skill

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

    def test_quick_npc_defaults_to_a_playable_lineage(self):
        from apps.plots.npcs import create_quick_npc
        from apps.rules.models import Lineage

        lizard = Lineage.objects.create(name_en="Lizard Folk", npc_only=True)
        elf = Lineage.objects.create(name_en="Elf")
        for lineage in (lizard, elf):
            lineage.extensions.add(self.world)

        npc = create_quick_npc(self.plot, self.game_master, "Innkeeper")
        lizard_npc = create_quick_npc(
            self.plot, self.game_master, "Scaled one", lineage=lizard
        )

        self.assertEqual(npc.lineage, elf)
        self.assertEqual(lizard_npc.lineage, lizard)


class PlotLinkDiscoveryTests(OwnPlotTestCase):
    """Parts show how to link content, and the NPC sidebar creates quick NPCs."""

    def setUp(self):
        super().setUp()
        self.element = PlotElement.objects.create(plot=self.plot, name="Arrival")

    def add_urls(self, element=None):
        element = element or self.element
        return {
            "npc": reverse("plots:select_plot_npc", kwargs={"pk": element.pk}),
            "foe": reverse("plots:select_plot_foe", kwargs={"pk": element.pk}),
            "location": reverse(
                "plots:create_location", kwargs={"plot_element_pk": element.pk}
            ),
            "handout": reverse(
                "plots:create_handout", kwargs={"plot_element_pk": element.pk}
            ),
        }

    def create_npc(self, data, element=None):
        element = element or self.element
        return self.client.post(
            reverse("plots:create_plot_npc", kwargs={"pk": element.pk}),
            data,
            HTTP_ACCEPT_LANGUAGE="en",
        )

    def test_part_without_links_shows_the_link_row(self):
        response = self.plot_view()

        self.assertContains(response, 'class="spine-link-row"', count=1)
        for kind, url in self.add_urls().items():
            with self.subTest(kind=kind):
                self.assertContains(
                    response,
                    f'class="spine-link-row-action"\n          data-sidebar-right-url="{url}"',
                )

    def test_players_and_the_preview_see_no_link_tools(self):
        self.element.is_visible = True
        self.element.save()
        preview = self.plot_view(query="?as_player=1")
        self.client.force_login(self.player)
        player = self.plot_view()

        for response in (preview, player):
            with self.subTest(response=response):
                self.assertContains(response, "Arrival")
                self.assertNotContains(response, "spine-link-row")
                self.assertNotContains(response, "spine-add-link")
                for url in self.add_urls().values():
                    self.assertNotContains(response, url)

    def test_linked_part_offers_the_kinds_it_has_no_link_of(self):
        Location.objects.create(name="Mill", description=".")
        self.element.locations.add(Location.objects.get(name="Mill"))

        response = self.plot_view()

        self.assertNotContains(response, 'class="spine-link-row"')
        urls = self.add_urls()
        self.assertContains(response, "spine-add-link spine-add-link-kind", count=3)
        for kind in ("npc", "handout", "foe"):
            with self.subTest(kind=kind):
                self.assertContains(
                    response,
                    f'class="spine-add-link spine-add-link-kind"\n          data-sidebar-right-url="{urls[kind]}"',
                )
        # The location keeps its plain "+" after its chip.
        self.assertContains(
            response,
            f'class="spine-add-link"\n          data-sidebar-right-url="{urls["location"]}"',
        )

    def test_npc_sidebar_offers_an_inline_form_instead_of_a_new_tab(self):
        response = self.client.get(self.add_urls()["npc"], HTTP_ACCEPT_LANGUAGE="en")

        self.assertContains(
            response, reverse("plots:create_plot_npc", kwargs={"pk": self.element.pk})
        )
        self.assertContains(response, 'list="plot-npc-roles"')
        self.assertEqual(active_picker_tab(response), "create")
        self.assertNotContains(response, 'target="_blank"')
        self.assertNotContains(
            response,
            reverse(
                "characters:create_character_data",
                kwargs={"world_pk": self.world.pk, "epoch_pk": self.epoch.pk},
            ),
        )

    def test_creating_an_npc_links_it_to_the_part(self):
        response = self.create_npc(
            {"name": "Ferryman", "role": "Informant", "note": "Knows the river."}
        )

        self.assertRedirects(
            response, self.campaign.get_absolute_url(), fetch_redirect_response=False
        )
        link = self.element.plotelementnpc_set.get()
        self.assertFalse(link.is_visible)
        npc = link.character
        self.assertEqual(npc.name, "Ferryman")
        self.assertEqual(npc.plot, self.plot)
        self.assertEqual(npc.npc_campaign, self.campaign)
        self.assertEqual(npc.created_by, self.game_master)
        self.assertEqual(npc.description, "**Informant**\n\nKnows the river.")

        element_view = self.client.get(
            reverse(
                "plots:xhr_campaign_plot_element",
                kwargs={"campaign_pk": self.campaign.pk, "pk": self.element.pk},
            )
        )
        self.assertContains(element_view, "Ferryman")
        self.assertNotContains(element_view, 'class="spine-link-row"')

    def test_the_npc_sidebar_offers_npc_only_lineages(self):
        from apps.rules.models import Lineage

        lizard = Lineage.objects.create(
            name_de="Echsen", name_en="Lizard Folk", npc_only=True
        )
        lizard.extensions.add(self.world)

        sidebar = self.client.get(self.add_urls()["npc"], HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(
            sidebar, f'<option value="{lizard.pk}">Lizard Folk</option>'
        )
        self.create_npc({"name": "Scaled scout", "lineage": lizard.pk})

        self.assertEqual(self.element.npc.get().lineage, lizard)

    def test_an_npc_needs_a_name(self):
        characters = self.Character.objects.count()

        response = self.create_npc({"role": "Ally"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "is-invalid")
        self.assertEqual(active_picker_tab(response), "create")
        self.assertEqual(self.Character.objects.count(), characters)

    def test_only_the_game_master_creates_npcs(self):
        for user in (self.player, self.stranger):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.create_npc({"name": "Spy"}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.create_npc({"name": "Spy"}).status_code, 302)
        self.assertFalse(self.element.npc.exists())

    def test_staff_create_npcs_in_a_master(self):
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

    def test_something_to_choose_opens_choose(self):
        self.other.locations.add(Location.objects.create(name="Cave", description="."))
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

        location = self.location_picker()
        npc = self.npc_picker()

        self.assertEqual(active_picker_tab(location), "choose")
        self.assertEqual(active_picker_tab(npc), "choose")
        self.assertContains(location, "Cave")
        # The tab counts what there is to choose.
        self.assertContains(
            location, '<span class="badge plot-picker-tab-count">1</span>'
        )
        self.assertContains(npc, '<span class="badge plot-picker-tab-count">1</span>')

    def test_form_errors_open_create_new_even_with_choices(self):
        self.other.locations.add(Location.objects.create(name="Cave", description="."))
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

    def test_tab_ids_are_unique_per_picker(self):
        response = self.npc_picker()

        prefix = f"picker-npc-{self.element.pk}"
        for tab in ("choose", "create"):
            self.assertContains(response, f'id="{prefix}-{tab}-tab"', count=1)
            self.assertContains(response, f'id="{prefix}-{tab}"', count=1)
            self.assertContains(response, f'aria-controls="{prefix}-{tab}"', count=1)

    def test_foe_picker_links_to_the_homebrew_editor(self):
        world_foe = self.make_foe("Wolf")
        world_foe.extensions.add(self.world)
        homebrew = self.make_foe(
            "Moor hag", is_homebrew=True, homebrew_campaign=self.campaign
        )

        response = self.foe_picker()

        self.assertEqual(active_picker_tab(response), "choose")
        self.assertContains(response, "Wolf")
        # The campaign's own homebrew foes can be chosen, whatever their extensions.
        self.assertContains(response, "Moor hag")
        self.assertContains(
            response,
            reverse("characters:xhr_character_objects", kwargs={"object_type": "foe"})
            + f"?campaign_pk={self.campaign.pk}",
        )
        self.assertContains(response, 'data-modal-event-show="sidebar-right-hide"')
        self.element.foes.add(world_foe, homebrew)
        self.assertEqual(active_picker_tab(self.foe_picker()), "create")

    def test_master_foe_picker_creates_plot_lore_not_campaign_homebrew(self):
        master = self.plot.make_master(self.game_master)
        element = master.plotelement_set.first()
        self.client.force_login(self.staff)

        response = self.foe_picker(element)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'role="tablist"')
        create_url = reverse(
            "curators_desk:create_master_plot_lore",
            kwargs={"pk": master.pk, "object_type": "foe"},
        )
        self.assertContains(response, f"{create_url}?element={element.pk}")
        self.assertNotContains(
            response,
            reverse("characters:xhr_character_objects", kwargs={"object_type": "foe"}),
        )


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
        return set(response.context["foes"])

    def assign(self, element, foe):
        return self.client.post(
            reverse(
                "plots:assign_plot_foe", kwargs={"pk": element.pk, "foe_pk": foe.pk}
            )
        )

    def test_the_picker_lists_canon_own_and_linked_foes_only(self):
        self.assertEqual(
            self.picker(self.element),
            {*self.canon, self.own_homebrew, self.linked_homebrew},
        )

    def test_foes_in_scope_may_be_assigned(self):
        allowed = [*self.canon, self.own_homebrew, self.linked_homebrew]

        for foe in allowed:
            with self.subTest(foe=foe.name):
                self.assertEqual(self.assign(self.element, foe).status_code, 200)

        self.assertEqual(set(self.element.foes.all()), set(allowed))

    def test_foreign_homebrew_is_refused_by_id(self):
        self.assertEqual(
            self.assign(self.element, self.foreign_homebrew).status_code, 404
        )

        self.assertFalse(self.element.foes.exists())

    def test_canon_foes_out_of_scope_are_not_offered_but_assigned(self):
        self.assertFalse(self.picker(self.element) & set(self.aliens))

        for foe in self.aliens:
            with self.subTest(foe=foe.name):
                self.assertEqual(self.assign(self.element, foe).status_code, 200)

        self.assertEqual(set(self.element.foes.all()), set(self.aliens))

    def test_a_master_plot_has_no_campaign_homebrew_but_keeps_its_links(self):
        self.client.force_login(self.staff)
        element = PlotElement.objects.create(plot=self.master, name="Arrival")
        # The master plot has no extensions, so the Ghost is out of its scope.
        canon = {foe for foe in self.canon if foe.name != "Ghost"}

        self.assertEqual(self.picker(element), {*canon, self.own_homebrew})
        for foe in (self.foreign_homebrew, self.linked_homebrew):
            with self.subTest(foe=foe.name):
                self.assertEqual(self.assign(element, foe).status_code, 404)
        self.assertEqual(self.assign(element, self.own_homebrew).status_code, 200)


class PlotInlineFieldTests(TestCase):
    """One field at a time, saved by ``inline_edit.js`` from the plot editors."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.armory.models import CurrencyMap
        from apps.campaigns.models import Campaign
        from apps.characters.models import Character, Pronoun
        from apps.rules.models import Extension, Lineage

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

    def test_game_master_saves_a_plot_text_field_and_gets_its_markup(self):
        response = self.save_plot_field(self.plot, "player_abstract", "A **dark** inn")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["value"], "A **dark** inn")
        self.assertIn("<strong>dark</strong>", response.json()["html"])
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.player_abstract, "A **dark** inn")
        self.assertEqual(self.plot.gm_description, "Old description")

    def test_saving_one_field_leaves_the_others_alone(self):
        stale = Plot.objects.get(pk=self.plot.pk)
        Plot.objects.filter(pk=self.plot.pk).update(gm_description="Changed meanwhile")

        self.save_plot_field(stale, "player_abstract", "New abstract")

        self.plot.refresh_from_db()
        self.assertEqual(self.plot.gm_description, "Changed meanwhile")

    def test_plot_text_fields_may_be_emptied(self):
        response = self.save_plot_field(self.plot, "gm_description", "")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"value": "", "html": ""})
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.gm_description, "")

    def test_plot_name_is_answered_escaped(self):
        response = self.save_plot_field(self.plot, "name", "Fire & <b>ice</b>")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "value": "Fire & <b>ice</b>",
                "html": "Fire &amp; &lt;b&gt;ice&lt;/b&gt;",
            },
        )

    def test_empty_name_is_rejected(self):
        for value in ("", "   "):
            with self.subTest(value=value):
                response = self.save_plot_field(self.plot, "name", value)

                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.json()["error"])
        response = self.save_element_field(self.element, "name", "")
        self.assertEqual(response.status_code, 400)
        self.plot.refresh_from_db()
        self.element.refresh_from_db()
        self.assertEqual(self.plot.name, "Field plot")
        self.assertEqual(self.element.name, "Start")

    def test_missing_or_unknown_field_is_rejected(self):
        for field in ("", "campaign", "created_by", "is_homebrew", "world_extension"):
            with self.subTest(field=field):
                response = self.save_plot_field(
                    self.plot, field, str(self.other_world.pk)
                )

                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        response = self.save_element_field(self.element, "plot", str(self.master.pk))
        self.assertEqual(response.status_code, 400)
        self.plot.refresh_from_db()
        self.element.refresh_from_db()
        self.assertEqual(self.plot.world_extension, self.world)
        self.assertEqual(self.element.plot, self.plot)

    def test_game_master_saves_element_fields(self):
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

    def test_element_texts_may_be_emptied(self):
        response = self.save_element_field(self.element, "player_summary", "")

        self.assertEqual(response.status_code, 200)
        self.element.refresh_from_db()
        self.assertEqual(self.element.player_summary, "")

    def test_players_and_other_game_masters_may_not_save(self):
        self.client.force_login(self.player)

        self.assertEqual(
            self.save_plot_field(self.plot, "name", "Taken").status_code, 403
        )
        self.assertEqual(
            self.save_element_field(self.element, "name", "Taken").status_code, 403
        )
        self.plot.refresh_from_db()
        self.element.refresh_from_db()
        self.assertEqual(self.plot.name, "Field plot")
        self.assertEqual(self.element.name, "Start")

    def test_game_master_may_not_save_another_campaigns_element_or_a_master(self):
        responses = [
            self.save_element_field(self.other_element, "name", "Taken"),
            self.save_element_field(self.master_element, "name", "Taken"),
            self.save_plot_field(self.master, "name", "Taken"),
        ]

        self.assertEqual([response.status_code for response in responses], [403] * 3)
        self.other_element.refresh_from_db()
        self.assertEqual(self.other_element.name, "Other")

    def test_visitors_are_sent_to_the_login(self):
        self.client.logout()

        response = self.save_plot_field(self.plot, "name", "Taken")

        self.assertEqual(response.status_code, 302)
        self.plot.refresh_from_db()
        self.assertEqual(self.plot.name, "Field plot")

    def test_unknown_ids_are_not_found(self):
        response = self.client.post(
            reverse("plots:inline_plot_field", kwargs={"pk": 0}),
            {"field": "name", "value": "x"},
        )

        self.assertEqual(response.status_code, 404)

    def test_campaign_plot_has_no_master_fields(self):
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

    def test_staff_save_master_metadata(self):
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

        from apps.table.tests.utils import image_bytes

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

    def test_a_broken_image_is_rejected(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.client.force_login(self.staff)
        broken = SimpleUploadedFile("cover.png", b"not an image", "image/png")

        response = self.save_plot_field(self.master, "image", broken)

        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()["error"])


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

    def holding_link(self, kind, item):
        holding = self.plot.get_or_create_holding_element()
        return getattr(holding, f"plotelement{kind}_set").get(**{kind: item})


class KeepUnlinkedMaterialTests(PlotNpcTestCase):
    """Unlinking never deletes: NPCs stay unassigned, material moves to the
    holding element. Only removing with ``scope=delete`` deletes."""

    def test_unlinking_the_last_link_keeps_everything(self):
        handout = Handout.objects.create(name="Letter", description="-")
        location = Location.objects.create(name="Mill", description="-")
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
        self.assertFalse(self.holding_link("handout", handout).is_visible)
        self.assertFalse(self.holding_link("location", location).is_visible)

    def test_material_another_plot_links_is_not_moved(self):
        _campaign, other_plot = self.make_campaign("Fen")
        other = PlotElement.objects.create(plot=other_plot, name="Elsewhere")
        location = Location.objects.create(name="Mill", description="-")
        self.element.locations.add(location)
        other.locations.add(location)

        self.remove_link("location", location.pk, "here")

        self.assertEqual(list(location.plotelement_set.all()), [other])

    def test_deleting_a_part_keeps_its_material(self):
        handout = Handout.objects.create(name="Letter", description="-")
        location = Location.objects.create(name="Mill", description="-")
        self.element.handouts.add(handout)
        self.element.locations.add(location)

        response = self.client.post(
            reverse("plots:delete_plot_element", kwargs={"pk": self.element.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(PlotElement.objects.filter(pk=self.element.pk).exists())
        self.assertEqual(list(self.plot.unassigned_npcs()), [self.npc])
        self.holding_link("handout", handout)
        self.holding_link("location", location)

    def test_the_old_delete_views_only_unlink(self):
        handout = Handout.objects.create(name="Letter", description="-")
        location = Location.objects.create(name="Mill", description="-")
        self.element.handouts.add(handout)
        self.element.locations.add(location)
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
        self.holding_link("handout", handout)
        self.holding_link("location", location)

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

    def test_the_npc_picker_links_unassigned_npcs_again(self):
        ghost = self.make_npc("Ghost of the moor")
        assign_url = reverse(
            "plots:assign_plot_npc",
            kwargs={"pk": self.element.pk, "character_pk": ghost.pk},
        )

        response = self.client.get(
            reverse("plots:select_plot_npc", kwargs={"pk": self.element.pk}),
            HTTP_ACCEPT_LANGUAGE="en",
        )

        self.assertEqual(response.context["unassigned_characters"], [ghost])
        self.assertNotIn(ghost, response.context["characters"])
        self.assertContains(response, assign_url)
        self.assertNotContains(
            response,
            reverse(
                "plots:add_plot_npc",
                kwargs={"pk": self.element.pk, "character_pk": ghost.pk},
            ),
        )
        count = self.Character.objects.count()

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
        self.assertIn("Unassigned", response.context["form"].errors["name"][0])

        response = self.create_npc({"name": "Ferryman", "create_anyway": "on"})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.element.npc.filter(name="Ferryman").count(), 2)

    def test_a_new_npc_name_needs_no_confirmation(self):
        response = self.create_npc({"name": "Lighthouse keeper"})

        self.assertEqual(response.status_code, 302)
        self.assertNotContains(
            self.client.get(
                reverse("plots:select_plot_npc", kwargs={"pk": self.element.pk})
            ),
            'type="checkbox" name="create_anyway"',
        )

    def test_create_views_send_the_new_object_id(self):
        element = {"plot_element_pk": self.element.pk}
        cases = (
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
            (
                reverse("plots:create_plot_npc", kwargs={"pk": self.element.pk}),
                {"name": "Lighthouse keeper"},
                self.Character,
            ),
        )
        for url, data, model in cases:
            with self.subTest(model=model.__name__):
                response = self.client.post(url, data)
                self.assertEqual(response.status_code, 302)
                created = model.objects.get(name=data["name"])
                self.assertEqual(response["X-Object-Id"], str(created.pk))

    def test_a_copy_of_the_plot_keeps_unassigned_npcs(self):
        self.make_npc("Ghost of the moor")

        copy = self.plot.clone(campaign=None, owner=self.game_master)

        self.assertEqual(
            sorted(copy.plot_npc_set.values_list("name", flat=True)),
            ["Ferryman", "Ghost of the moor"],
        )
        self.assertEqual(
            [npc.name for npc in copy.unassigned_npcs()], ["Ghost of the moor"]
        )
        self.assertEqual(self.plot.plot_npc_set.count(), 2)


class DeleteUnassignedNpcTests(PlotNpcTestCase):
    """The game master deletes unassigned NPCs from the register, after a
    confirmation, under the rules of ``scope=delete``."""

    def setUp(self):
        super().setUp()
        self.ghost = self.make_npc("Ghost of the moor")

    def urls(self, npc=None):
        kwargs = {"plot_pk": self.plot.pk, "pk": (npc or self.ghost).pk}
        return (
            reverse("plots:delete_unassigned_npc_modal", kwargs=kwargs),
            reverse("plots:delete_unassigned_npc", kwargs=kwargs),
        )

    def test_the_register_offers_deleting_unassigned_npcs_only(self):
        modal_url, _delete_url = self.urls()

        response = self.register()

        self.assertContains(response, f'data-modal-url="{modal_url}"', count=1)
        self.assertContains(response, "/unassigned_npc/", count=1)
        self.client.force_login(self.player)
        self.assertNotContains(self.register(), "unassigned_npc")

    def test_game_master_deletes_after_confirming(self):
        modal_url, delete_url = self.urls()

        response = self.client.get(modal_url, HTTP_ACCEPT_LANGUAGE="en")

        self.assertContains(response, "Ghost of the moor")
        self.assertContains(response, f'data-action-trigger-url="{delete_url}"')
        self.assertContains(response, "refresh-plot-register")
        self.assertTrue(self.Character.objects.filter(pk=self.ghost.pk).exists())

        response = self.client.post(delete_url)

        self.assertEqual(response.json(), {"status": "ok"})
        self.assertFalse(self.Character.objects.filter(pk=self.ghost.pk).exists())
        self.assertTrue(self.Character.objects.filter(pk=self.npc.pk).exists())

    def test_others_may_not_delete(self):
        modal_url, delete_url = self.urls()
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

    def test_only_unassigned_npcs_of_the_plot_can_be_deleted(self):
        # A player character with the plot set, linked nowhere.
        self.Character.objects.filter(pk=self.hero.pk).update(plot=self.plot)
        _campaign, other_plot = self.make_campaign("Fen")
        stranger_npc = self.make_npc("Fen witch", plot=other_plot)

        for npc in (self.hero, self.npc, stranger_npc):
            modal_url, delete_url = self.urls(npc)
            with self.subTest(npc=npc.name):
                self.assertEqual(self.client.get(modal_url).status_code, 404)
                self.assertEqual(self.client.post(delete_url).status_code, 404)
                self.assertTrue(self.Character.objects.filter(pk=npc.pk).exists())
        self.hero.refresh_from_db()
        self.assertEqual(self.hero.campaign, self.campaign)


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

    def test_campaign_plot_view_links_the_wiki_and_keeps_the_raw_text(self):
        response = self.plot_view()

        self.assertContains(response, f"{self.link}the city</a>")
        self.assertContains(response, f"{self.link}Asgoran</a>")
        self.assertContains(response, ">Brann der Alte</a>")
        # Unknown slugs and pages of other worlds show their label.
        self.assertContains(response, "and the void.")
        self.assertContains(response, "Not a foreign page.")
        self.assertNotContains(response, "/fremd")
        # The inline editors keep the raw text.
        self.assertContains(
            response,
            "<template data-inline-edit-raw>Ride to [[asgoran|the city]] and "
            "[[nowhere|the void]].</template>",
        )
        self.assertContains(
            response,
            "<template data-inline-edit-raw>The gate of [[asgoran|Asgoran]].</template>",
        )

    def test_inactive_pages_show_their_label(self):
        self.plot.player_abstract = "See [[entwurf|the draft]] and [[entwurf]]."
        self.plot.save()

        response = self.plot_view()

        self.assertContains(response, "See the draft and entwurf.")
        self.assertNotContains(response, "/entwurf")

    def test_player_view_links_the_wiki(self):
        self.client.force_login(self.player)

        response = self.plot_view()

        self.assertContains(response, f"{self.link}Asgoran</a>")
        self.assertNotContains(response, "[[asgoran")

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

    def test_master_plot_editor_links_the_wiki(self):
        master = Plot.objects.create(
            name="Master",
            player_abstract="See [[asgoran|Asgoran]].",
            gm_description="",
            epoch_extension=self.epoch,
            world_extension=self.world,
            created_by=self.staff,
        )
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("plots:xhr_master_plot_view", kwargs={"plot_pk": master.pk})
        )

        self.assertContains(response, f"{self.link}Asgoran</a>")
        self.assertContains(
            response,
            "<template data-inline-edit-raw>See [[asgoran|Asgoran]].</template>",
        )

    def test_without_a_world_links_show_their_label(self):
        from apps.rules.models import Extension

        lonely = Extension.objects.create(
            name_en="Lonely", identifier="wiki-lonely", type="w"
        )
        campaign, plot = self.make_campaign("Lonely")
        campaign.world_extension = lonely
        campaign.save()
        plot.world_extension = lonely
        plot.player_abstract = "Ride to [[asgoran|the city]] and [[asgoran]]."
        plot.save()

        response = self.plot_view(plot)

        self.assertContains(response, "Ride to the city and asgoran.")
        self.assertNotContains(response, self.link)

    def test_html_in_a_label_stays_escaped(self):
        self.plot.player_abstract = (
            "[[asgoran|<script>alert(1)</script>]] [[nowhere|<iframe>x</iframe>]] "
            '[[asgoran|x" onclick="alert(1)]]'
        )
        self.plot.save()

        response = self.plot_view()

        self.assertContains(
            response, f"{self.link}&lt;script&gt;alert(1)&lt;/script&gt;</a>"
        )
        self.assertContains(response, "&lt;iframe&gt;x&lt;/iframe&gt;")
        # A quote in the label stays text; it never reaches the link's attributes.
        self.assertContains(response, f'{self.link}x" onclick="alert(1)</a>')
        self.assertNotContains(response, "<script>alert(1)")
        self.assertNotContains(response, "<iframe>")

    def test_the_wiki_pages_are_loaded_once_however_many_links(self):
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
        self.assertEqual(sum("worlds_wikipage" in sql for sql in many), 1)

    def test_inline_save_answers_linked_html_and_stores_the_raw_text(self):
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

    def test_handout_and_location_sidebars_link_the_wiki(self):
        handout = Handout.objects.create(
            name="Letter", description="Come to [[asgoran|Asgoran]]."
        )
        location = Location.objects.create(
            name="Inn", description="An inn in [[asgoran|Asgoran]]."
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
