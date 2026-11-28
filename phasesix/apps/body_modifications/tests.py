from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from apps.armory.tests import WORLD_HOST, MaterialWorldMixin
from apps.body_modifications.models import BodyModification, BodyModificationType
from apps.body_modifications.templatetags.body_modification_extras import (
    bio_strain_display,
    energy_display,
)
from apps.rules.models import Extension
from apps.search.providers.content import BodyModificationProvider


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
        # Body modifications are material only on brands with bodymod.
        self.bodymod = Extension.objects.create(
            name_de="Körpermods", name_en="Body mods", identifier="bodymod", type="x"
        )
        self.world_extension.fixed_extensions.add(self.bodymod)

    def test_a_brand_without_bodymod_has_no_body_modifications(self):
        self.world_extension.fixed_extensions.remove(self.bodymod)
        list_url = reverse("body_modifications:body_modification_type_list")
        for url in (list_url, self.body_modification.get_absolute_url()):
            with self.subTest(url=url):
                self.assertEqual(self.get_world(url).status_code, 404)
        self.assertNotContains(
            self.get_world(reverse("armory:weapon_list")), f'href="{list_url}"'
        )
        provider = BodyModificationProvider()
        self.assertFalse(provider.visible(None, self.world).exists())
        # The generic site keeps them.
        self.assertTrue(provider.visible(None, None).exists())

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

    def test_list_page_links_cards_to_detail_pages(self):
        response = self.client.get(
            reverse("body_modifications:body_modification_type_list"),
            HTTP_HOST=WORLD_HOST,
        )

        self.assertContains(
            response, f'href="{self.body_modification.get_absolute_url()}"'
        )
        # The Material tabs link the list on this brand, too (rules pages).
        self.assertContains(
            self.get_world(reverse("armory:weapon_list")),
            f'href="{reverse("body_modifications:body_modification_type_list")}"',
        )


class BiostrainAndEnergyDisplayTests(SimpleTestCase):
    def test_amounts_are_translated(self):
        with translation.override("de"):
            self.assertEqual(bio_strain_display(2), "Verursacht 2 Biolast")
            self.assertEqual(bio_strain_display(-3), "Senkt die Biolast um 3")
            self.assertEqual(energy_display(2), "Verbraucht 2 mA Energie")
            self.assertEqual(energy_display(-4), "Erzeugt 4 mA Energie")
        with translation.override("en"):
            self.assertEqual(bio_strain_display(2), "Causes 2 biostrain")
            self.assertEqual(energy_display(-4), "Produces 4 mA energy")
