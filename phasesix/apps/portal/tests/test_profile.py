from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.characters.models import Character, CharacterTemplate, Pronoun
from apps.characters.templatetags.characters_extras import template_category_string
from apps.knowledge.tests.utils import (
    create_campaign,
    create_plot,
    create_user,
    image_bytes,
)
from apps.rules.models import Extension, Lineage, Template, TemplateCategory


class ProfilePageQueryTests(TestCase):
    """The profile lists every character and campaign of its user, so its
    query count must not grow with them."""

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

    def profile_queries(self):
        self.client.force_login(self.user)
        url = reverse("portal:profile", kwargs={"slug": self.user.profile.slug})
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response, len(queries)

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
