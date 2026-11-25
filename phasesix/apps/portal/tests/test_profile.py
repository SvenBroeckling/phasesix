from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.color import no_style
from django.db import connection
from django.test import TestCase, override_settings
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
from apps.worlds.models import World

ANONYMOUS = object()
BRAND_HOST = "profile-brand.example.org"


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

    def archive_latest(self):
        """Archive the newest PC and campaign of the owner."""
        Character.objects.filter(created_by=self.user).pc().latest("pk").set_archived(
            True
        )
        self.user.campaign_set.latest("pk").set_archived_by(self.user, True)

    def test_query_count_does_not_grow_with_characters_and_campaigns(self):
        gm = create_user("other-gm")
        foreign_plot = create_plot(
            "Foreign plot", gm, campaign=create_campaign("Foreign", gm=gm)
        )
        # Archived items, and the NPCs of the archived Saga, are listed in
        # their own sections, as cheaply.
        self.campaign.set_archived_by(self.user, True)
        for _ in range(2):
            self.add_content()
            self.add_character(plot=foreign_plot)
        self.archive_latest()
        few = {}
        for viewer in (self.user, gm):
            self.profile_queries(viewer)  # renders the thumbnails
            _response, few[viewer] = self.profile_queries(viewer)
        for number in range(2):
            self.add_content()
            self.add_character(plot=foreign_plot)
            if number % 2:
                self.archive_latest()

        for viewer, npcs, archived_npcs in ((self.user, 4, 4), (gm, 4, 0)):
            with self.subTest(viewer=viewer.username):
                response, many = self.profile_queries(viewer)
                self.assertEqual(few[viewer], many)
                counts = {
                    key: len(response.context[key])
                    for key in (
                        "pcs",
                        "archived_pcs",
                        "npcs",
                        "archived_npcs",
                        "campaigns",
                        "archived_campaigns",
                    )
                }
                self.assertEqual(
                    counts,
                    {
                        "pcs": 6,
                        "archived_pcs": 2,
                        "npcs": npcs,
                        "archived_npcs": archived_npcs,
                        "campaigns": 2,
                        "archived_campaigns": 3,
                    },
                )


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

    def test_each_viewer_sees_what_the_existing_rules_allow(self):
        # The owner created the foreign NPC but takes no part in its campaign.
        owner_npcs = {"Own plot NPC", "Foreign plot NPC"}
        expected = {
            "owner": (self.user, True, owner_npcs, True, False),
            "other user": (self.other, False, set(), False, False),
            "anonymous": (ANONYMOUS, False, set(), False, False),
            "staff": (self.staff, False, set(), False, False),
            "campaign member": (self.member, False, set(), True, False),
            "gm of the npc's campaign": (
                self.other_gm,
                False,
                {"Foreign plot NPC"},
                False,
                True,
            ),
        }
        for label, (viewer, owner, npcs, secret, foreign) in expected.items():
            with self.subTest(viewer=label):
                response, _count = self.profile_queries(viewer)
                self.assertEqual(response.context["may_edit"], owner)
                self.assertEqual("form" in response.context, owner)
                self.assertEqual({npc.name for npc in response.context["npcs"]}, npcs)
                self.assertEqual(
                    {c.name for c in response.context["campaigns"]},
                    {"Saga", "Secret"} if secret else {"Saga"},
                )
                # The retired essential characters are gone.
                self.assertFalse(
                    any(key.startswith("essential_") for key in response.context.keys())
                )
                # The cards name participants-only campaigns only to who may
                # view them.
                self.assertContains(response, "Spy")
                self.assertContains(response, "<small>Saga</small>", html=True)
                self.assertContains(
                    response, "<small>Secret</small>", count=int(secret), html=True
                )
                # "NPC" is translated, so match the campaign part.
                self.assertContains(response, ": Foreign</small>", count=int(foreign))

    def test_archived_items_move_to_the_archived_sections(self):
        """What the owner archived moves to collapsed "Archived" sections, for
        every visitor, as far as they may see it; other users' archives
        change nothing."""
        Character.objects.get(name="Bard").set_archived(True)
        # The owner's own campaign takes its plot NPCs along.
        self.campaign.set_archived_by(self.user, True)
        # A player's archive changes nothing on the game master's profile.
        self.secret.set_archived_by(self.member, True)

        def names(response, key):
            return {item.name for item in response.context[key]}

        for label, viewer, npcs, archived_npcs, campaigns in (
            ("owner", self.user, {"Foreign plot NPC"}, {"Own plot NPC"}, {"Secret"}),
            ("other user", self.other, set(), set(), set()),
            ("campaign member", self.member, set(), set(), {"Secret"}),
        ):
            with self.subTest(viewer=label):
                response, _count = self.profile_queries(viewer)
                self.assertEqual(names(response, "pcs"), {"Spy"})
                self.assertEqual(names(response, "archived_pcs"), {"Bard"})
                self.assertEqual(names(response, "npcs"), npcs)
                self.assertEqual(names(response, "archived_npcs"), archived_npcs)
                self.assertEqual(names(response, "campaigns"), campaigns)
                self.assertEqual(names(response, "archived_campaigns"), {"Saga"})

    def test_archive_toggles_swap_the_owners_lists_in_place(self):
        self.client.force_login(self.user)
        bard = Character.objects.get(name="Bard")
        swaps = (
            ("characters:xhr_archive", bard, "1", ["portal/_profile_pcs.html"]),
            (
                "campaigns:xhr_archive",
                self.campaign,
                "1",
                ["portal/_profile_campaigns.html", "portal/_profile_npcs.html"],
            ),
        )
        for url_name, item, archive, templates in swaps:
            with self.subTest(item=item.name):
                response = self.client.post(
                    reverse(url_name, kwargs={"pk": item.pk}),
                    # The open "Archived" section stays open; unknown ids are
                    # dropped.
                    {
                        "archive": archive,
                        "view": "profile",
                        "open": ["archived-characters", "elsewhere"],
                    },
                    HTTP_HX_REQUEST="true",
                )
                self.assertEqual(
                    [t.name for t in response.templates if "_profile_" in t.name],
                    templates,
                )
                self.assertTrue(response.context["oob"])
                self.assertEqual(
                    response.context["open_sections"], {"archived-characters"}
                )
        context = response.context
        self.assertEqual({c.name for c in context["archived_pcs"]}, {"Bard"})
        self.assertEqual({c.name for c in context["archived_campaigns"]}, {"Saga"})
        self.assertEqual({c.name for c in context["archived_npcs"]}, {"Own plot NPC"})


@override_settings(ALLOWED_HOSTS=["testserver", BRAND_HOST])
class PublicProfileNameTests(TestCase):
    """The public profile names its user like the WrapUp does, and every page
    title ends in the brand once."""

    @classmethod
    def setUpTestData(cls):
        cls.user = create_user("ash.rounds@mail.example.org")
        World.objects.create(
            is_core=True,
            name_de="Aschenland",
            name_en="Ashland",
            slug="aschenland",
            brand_name_de="Aschenreiche",
            brand_name_en="Ash Realms",
            dns_domain_name=BRAND_HOST,
            brand_logo="brand_logos/ash.png",
            extension=Extension.objects.create(
                name_de="Aschenland", identifier="profile-ash", type="w"
            ),
        )

    def get(self, url, host="testserver"):
        return self.client.get(url, HTTP_HOST=host, HTTP_ACCEPT_LANGUAGE="en")

    def test_e_mail_username_shows_only_its_local_part(self):
        response = self.get(self.user.profile.get_absolute_url())

        self.assertContains(response, "<title>Ash.rounds - Phase Six</title>")
        self.assertContains(response, '<meta property="og:title" content="Ash.rounds"')
        self.assertContains(response, '<meta name="keywords" content="Ash.rounds"')
        self.assertContains(response, 'alt="Ash.rounds"')
        self.assertNotContains(response, "@mail.example.org")
        self.assertNotContains(response, "Ash.rounds@")

    def test_page_titles_end_in_the_brand_once(self):
        profile_url = self.user.profile.get_absolute_url()
        register_url = reverse("django_registration_register")
        for host, url, title in (
            ("testserver", profile_url, "Ash.rounds - Phase Six"),
            (BRAND_HOST, profile_url, "Ash.rounds - Ash Realms"),
            ("testserver", register_url, "Create an account - Phase Six"),
            (BRAND_HOST, register_url, "Create an account - Ash Realms"),
            (BRAND_HOST, reverse("index"), "Ash Realms"),
        ):
            with self.subTest(host=host, url=url):
                self.assertContains(self.get(url, host), f"<title>{title}</title>")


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

    def test_get_epoch_reads_prefetched_extensions_and_raises_without_one(self):
        character = Character.objects.for_list_widget().get(pk=self.character.pk)
        with self.assertNumQueries(0):
            self.assertEqual(character.get_epoch(), self.campaign.epoch_extension)
            self.assertEqual(character.world, self.campaign.world_extension)
        self.assertEqual(self.character.get_epoch(), self.campaign.epoch_extension)
        self.assertEqual(self.character.world, self.campaign.world_extension)

        self.character.extensions.remove(
            self.later_epoch, self.campaign.epoch_extension
        )
        for character in (
            Character.objects.get(pk=self.character.pk),
            Character.objects.for_list_widget().get(pk=self.character.pk),
        ):
            with self.assertRaises(Extension.DoesNotExist):
                character.get_epoch()

    def test_template_category_string_lists_the_cheapest_templates_escaped(self):
        category = TemplateCategory.objects.create(name_de="Kategorie")
        # Ties in cost keep the template order; the dearest is left out.
        for name, cost in (
            ("Zeta", 10),
            ("Ypsilon", 10),
            ("Xi", 10),
            ("Omega", 10),
            ("<b>Bold</b>", 1),
            ("Dear", 20),
        ):
            template = Template.objects.create(
                name_de=name, category=category, cost=cost
            )
            CharacterTemplate.objects.create(
                character=self.character, template=template
            )
        expected = (
            "<small><span>&lt;b&gt;Bold&lt;/b&gt;, Zeta, Ypsilon</span></small><br>"
        )

        prefetched = Character.objects.for_list_widget(category.pk).get(
            pk=self.character.pk
        )
        self.assertEqual(template_category_string(prefetched, category.pk), expected)
        self.assertEqual(
            template_category_string(self.character, category.pk), expected
        )
