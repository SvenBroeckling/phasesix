from django.test import TestCase, override_settings
from django.urls import reverse

from apps.armory.tests import WORLD_HOST, MaterialWorldMixin
from apps.body_modifications.models import BodyModification, BodyModificationType


@override_settings(ALLOWED_HOSTS=["testserver", WORLD_HOST])
class BodyModificationDetailTests(MaterialWorldMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.body_modification = BodyModification.objects.create(
            name_de="Kunstauge",
            name_en="Cyber eye",
            description_de="Sieht im Dunkeln.",
            rules_de="Ignoriert Abzüge durch Dunkelheit.",
            type=BodyModificationType.objects.create(name_de="Augen", name_en="Eyes"),
            price=500,
        )
        self.body_modification.extensions.add(self.world_extension)

    def test_detail_page_shows_visible_body_modification(self):
        response = self.client.get(
            self.body_modification.get_absolute_url(), HTTP_HOST=WORLD_HOST
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "body_modifications/bodymodification_detail.html"
        )
        self.assertContains(response, "Ignoriert Abzüge durch Dunkelheit.")
        self.assertContains(
            response,
            '<meta property="og:description" content="Sieht im Dunkeln."/>',
            html=False,
        )
        self.assertEqual(response.context["navigation"], "body_modification_type_list")

    def test_body_modification_of_another_world_is_not_found(self):
        self.body_modification.extensions.set([self.foreign_extension])

        response = self.client.get(
            self.body_modification.get_absolute_url(), HTTP_HOST=WORLD_HOST
        )

        self.assertEqual(response.status_code, 404)

    def test_list_page_links_cards_to_detail_pages(self):
        response = self.client.get(
            reverse("body_modifications:body_modification_type_list"),
            HTTP_HOST=WORLD_HOST,
        )

        self.assertContains(
            response, f'href="{self.body_modification.get_absolute_url()}"'
        )
