from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.color import no_style
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.campaigns.models import Campaign
from apps.characters.models import Character, CharacterTemplate, Pronoun
from apps.characters.templatetags.characters_extras import template_category_string
from apps.knowledge.tests.utils import (
    create_campaign,
    create_plot,
    create_user,
    image_bytes,
)
from apps.rules.models import Extension, Lineage, Template, TemplateCategory

ANONYMOUS = object()


class ProfileTestCase(TestCase):
    """A profile owner with a campaign, its plot and template categories."""

    @classmethod
    def setUpTestData(cls):
        cls.user = create_user("player")
        cls.campaign = create_campaign("Saga", gm=cls.user)
        cls.plot = create_plot("Saga plot", cls.user, campaign=cls.campaign)
        # Campaign widgets fall back to the epoch's image as their backdrop.
        cls.campaign.epoch_extension.image = SimpleUploadedFile(
            "epoch.png", image_bytes(), content_type="image/png"
        )
        cls.campaign.epoch_extension.save()
        cls.lineage = Lineage.objects.create(name_de="Elf")
        cls.pronoun = Pronoun.objects.create(
            nominative_de="sie",
            dative_de="ihr",
            possessive_de="ihr",
            copula_verb_de="ist",
        )
        # template_category_string shows category 3 on the list widget.
        cls.category, _ = TemplateCategory.objects.update_or_create(
            pk=3, defaults={"name_de": "Herkunft", "name_en": "Background"}
        )
        # The explicit pk leaves the id sequence behind; later creates would
        # collide with it.
        with connection.cursor() as cursor:
            for sql in connection.ops.sequence_reset_sql(
                no_style(), [TemplateCategory]
            ):
                cursor.execute(sql)
        cls.other_category = TemplateCategory.objects.create(name_de="Andere")

    def setUp(self):
        self.counter = 0

    def add_character(self, **kwargs):
        self.counter += 1
        character = Character.objects.create(
            name=f"Character {self.counter}",
            created_by=self.user,
            lineage=self.lineage,
            pronoun=self.pronoun,
            currency_map=self.campaign.currency_map,
            **kwargs,
        )
        character.extensions.add(
            self.campaign.epoch_extension, self.campaign.world_extension
        )
        for cost, category in ((2, self.category), (1, self.other_category)):
            template = Template.objects.create(
                name_de=f"Template {self.counter}-{cost}", category=category, cost=cost
            )
            CharacterTemplate.objects.create(character=character, template=template)
        return character

    def add_content(self):
        self.add_character()
        self.add_character(plot=self.plot)
        campaign = create_campaign(f"Campaign {self.counter}", gm=self.user)
        # Same extensions and so the same, already rendered thumbnails.
        campaign.epoch_extension = self.campaign.epoch_extension
        campaign.world_extension = self.campaign.world_extension
        campaign.save()
        self.add_character(campaign=campaign)

    def profile_queries(self, viewer=None):
        """The owner's profile as ``viewer`` (default: the owner) sees it;
        ``ANONYMOUS`` views it logged out."""
        viewer = viewer or self.user
        self.client.logout()
        if viewer is not ANONYMOUS:
            self.client.force_login(viewer)
        url = reverse("portal:profile", kwargs={"slug": self.user.profile.slug})
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response, len(queries)


class ProfilePageQueryTests(ProfileTestCase):
    """The profile lists every character and campaign of its user, so its
    query count must not grow with them."""

    def test_query_count_does_not_grow_with_characters_and_campaigns(self):
        self.add_content()
        self.profile_queries()  # renders the thumbnails
        _response, few = self.profile_queries()
        for _ in range(3):
            self.add_content()
        response, many = self.profile_queries()

        self.assertEqual(few, many)
        self.assertEqual(len(response.context["pcs"]), 8)
        self.assertEqual(len(response.context["npcs"]), 4)

    def test_query_count_for_other_viewers_does_not_grow_either(self):
        gm = create_user("other-gm")
        foreign_plot = create_plot(
            "Foreign plot", gm, campaign=create_campaign("Foreign", gm=gm)
        )
        self.add_content()
        self.add_character(plot=foreign_plot)
        self.profile_queries(gm)  # renders the thumbnails
        _response, few = self.profile_queries(gm)
        for _ in range(3):
            self.add_content()
            self.add_character(plot=foreign_plot)
        response, many = self.profile_queries(gm)

        self.assertEqual(few, many)
        self.assertEqual(len(response.context["npcs"]), 4)

    def test_widgets_show_the_cheapest_templates_of_the_category(self):
        character = self.add_character()
        for cost in (5, 3, 4):
            template = Template.objects.create(
                name_de=f"Costs {cost}", category=self.category, cost=cost
            )
            CharacterTemplate.objects.create(character=character, template=template)

        response, _count = self.profile_queries()

        self.assertContains(
            response, f"<span>Template {self.counter}-2, Costs 3, Costs 4</span>"
        )
        self.assertNotContains(response, "Costs 5")
        self.assertNotContains(response, f"Template {self.counter}-1")


class ProfileVisibilityTests(ProfileTestCase):
    """Visitors see the profile's plot NPCs and participants-only campaigns
    only where they may open them (``Character.may_view_sheet``,
    ``Campaign.may_view``), and never the owner's settings."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.member = create_user("member")
        cls.other = create_user("other")
        cls.staff = create_user("staff", is_staff=True, is_superuser=True)
        cls.other_gm = create_user("other-gm")
        cls.secret = create_campaign("Secret", gm=cls.user, players=[cls.member])
        cls.secret.visibility = Campaign.Visibility.PARTICIPANTS
        cls.secret.epoch_extension = cls.campaign.epoch_extension
        cls.secret.save()
        foreign = create_campaign("Foreign", gm=cls.other_gm, players=[cls.member])
        foreign.visibility = Campaign.Visibility.PARTICIPANTS
        foreign.save()
        cls.foreign_plot = create_plot("Foreign plot", cls.other_gm, campaign=foreign)

    def setUp(self):
        super().setUp()
        self.own_npc = self.add_character(plot=self.plot)
        self.own_npc.name = "Own plot NPC"
        self.own_npc.save()
        self.foreign_npc = self.add_character(plot=self.foreign_plot)
        self.foreign_npc.name = "Foreign plot NPC"
        self.foreign_npc.save()
        for name, campaign in (("Spy", self.secret), ("Bard", self.campaign)):
            pc = self.add_character(campaign=campaign)
            pc.name = name
            pc.save()

    def seen(self, viewer):
        response, _count = self.profile_queries(viewer)
        return {
            "settings": 'id="settings-tab-pane"' in response.content.decode(),
            "form": "form" in response.context,
            "npcs": {npc.name for npc in response.context["npcs"]},
            "campaigns": {c.name for c in response.context["campaigns"]},
        }

    def test_each_viewer_sees_what_the_existing_rules_allow(self):
        everyone = {"Saga"}
        expected = {
            "owner": (
                self.user,
                True,
                {"Own plot NPC", "Foreign plot NPC"},
                everyone | {"Secret"},
            ),
            "other user": (self.other, False, set(), everyone),
            "anonymous": (ANONYMOUS, False, set(), everyone),
            "staff": (self.staff, False, set(), everyone),
            "campaign member": (self.member, False, set(), everyone | {"Secret"}),
            "gm of the npc's campaign": (
                self.other_gm,
                False,
                {"Foreign plot NPC"},
                everyone,
            ),
        }
        for label, (viewer, settings, npcs, campaigns) in expected.items():
            with self.subTest(viewer=label):
                seen = self.seen(viewer)
                self.assertEqual(seen["settings"], settings)
                self.assertEqual(seen["form"], settings)
                self.assertEqual(seen["npcs"], npcs)
                self.assertEqual(seen["campaigns"], campaigns)

    def test_hidden_npcs_and_campaigns_are_not_rendered(self):
        response, _count = self.profile_queries(self.other)

        self.assertContains(response, "Saga")
        self.assertNotContains(response, "Secret")
        self.assertNotContains(response, "Own plot NPC")
        self.assertNotContains(response, "Foreign plot NPC")
        self.assertNotContains(response, "Profile Settings")

    def test_cards_name_participants_only_campaigns_only_to_who_may_view_them(self):
        # The owner created the foreign NPC but takes no part in its campaign.
        expected = {
            "owner": (self.user, True, False),
            "other user": (self.other, False, False),
            "anonymous": (ANONYMOUS, False, False),
            "staff": (self.staff, False, False),
            "campaign member": (self.member, True, False),
            "gm of the npc's campaign": (self.other_gm, False, True),
        }
        for label, (viewer, secret, foreign) in expected.items():
            with self.subTest(viewer=label):
                response, _count = self.profile_queries(viewer)
                self.assertContains(response, "Spy")
                self.assertContains(response, "<small>Saga</small>", html=True)
                self.assertContains(
                    response, "<small>Secret</small>", count=int(secret), html=True
                )
                # "NPC" is translated, so match the campaign part.
                self.assertContains(response, ": Foreign</small>", count=int(foreign))

    def search(self, viewer, query):
        self.client.logout()
        if viewer is not ANONYMOUS:
            self.client.force_login(viewer)
        response = self.client.get(
            reverse("portal:xhr_search_results"),
            {"q": query, "search_descriptions": "on"},
        )
        self.assertEqual(response.status_code, 200)
        return (
            {c.name for c in response.context["characters"]},
            {c.name for c in response.context["campaigns"]},
        )

    def test_search_lists_what_the_viewer_may_open(self):
        expected = {
            "owner": (self.user, True),
            "other user": (self.other, False),
            "anonymous": (ANONYMOUS, False),
            "staff": (self.staff, False),
            "campaign member": (self.member, True),
            "gm of the npc's campaign": (self.other_gm, False),
        }
        for label, (viewer, secret) in expected.items():
            with self.subTest(viewer=label):
                self.assertEqual(
                    self.search(viewer, "Secret")[1], {"Secret"} if secret else set()
                )
                self.assertEqual(self.search(viewer, "Saga")[1], {"Saga"})
                # PC sheets are public, plot NPC sheets never searchable.
                self.assertEqual(self.search(viewer, "Spy")[0], {"Spy"})
                self.assertEqual(self.search(viewer, "plot NPC")[0], set())
                self.assertEqual(
                    self.search(viewer, "Foreign")[1],
                    {"Foreign"}
                    if label in ("campaign member", "gm of the npc's campaign")
                    else set(),
                )


class CharacterListWidgetHelperTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = create_user("player")
        cls.campaign = create_campaign("Saga", gm=cls.user, players=[cls.user])
        cls.character = cls.campaign.character_set.get()
        cls.later_epoch = Extension.objects.create(
            name_de="Later epoch", identifier="later-epoch", type="e"
        )
        cls.core = Extension.objects.create(
            name_de="Core", identifier="core-epoch", type="e", is_mandatory=True
        )
        cls.character.extensions.add(
            cls.core,
            cls.later_epoch,
            cls.campaign.epoch_extension,
            cls.campaign.world_extension,
        )

    def test_get_epoch_and_world_read_prefetched_extensions(self):
        character = Character.objects.for_list_widget().get(pk=self.character.pk)
        with self.assertNumQueries(0):
            self.assertEqual(character.get_epoch(), self.campaign.epoch_extension)
            self.assertEqual(character.world, self.campaign.world_extension)
        self.assertEqual(self.character.get_epoch(), self.campaign.epoch_extension)
        self.assertEqual(self.character.world, self.campaign.world_extension)

    def test_get_epoch_without_epoch_raises_with_and_without_prefetch(self):
        self.character.extensions.remove(
            self.later_epoch, self.campaign.epoch_extension
        )
        for character in (
            Character.objects.get(pk=self.character.pk),
            Character.objects.for_list_widget().get(pk=self.character.pk),
        ):
            with self.assertRaises(Extension.DoesNotExist):
                character.get_epoch()

    def test_template_category_string_escapes_template_names(self):
        category = TemplateCategory.objects.create(name_de="Kategorie")
        template = Template.objects.create(
            name_de="<b>Bold</b>", category=category, cost=1
        )
        CharacterTemplate.objects.create(character=self.character, template=template)

        html = template_category_string(self.character, category.pk)

        self.assertEqual(
            html, "<small><span>&lt;b&gt;Bold&lt;/b&gt;</span></small><br>"
        )

    def test_template_category_string_breaks_cost_ties_by_template(self):
        category = TemplateCategory.objects.create(name_de="Kategorie")
        for name in ("Zeta", "Ypsilon", "Xi", "Omega"):
            template = Template.objects.create(name_de=name, category=category, cost=10)
            CharacterTemplate.objects.create(
                character=self.character, template=template
            )
        expected = "<small><span>Zeta, Ypsilon, Xi</span></small><br>"

        prefetched = Character.objects.for_list_widget(category.pk).get(
            pk=self.character.pk
        )
        self.assertEqual(template_category_string(prefetched, category.pk), expected)
        self.assertEqual(
            template_category_string(self.character, category.pk), expected
        )
