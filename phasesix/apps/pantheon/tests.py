from django.contrib.auth.models import AnonymousUser, User
from django.template import Context
from django.template.loader import get_template
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import translation

from apps.characters.views import CreateCharacterInfoView
from apps.knowledge.tests.utils import create_campaign
from apps.pantheon.models import Entity, EntityCategory
from apps.rules.models import Extension
from apps.worlds.models import World
from phasesix.test_utils import illustrated_wiki_page


class EntityShowsItsWikiPageTests(TestCase):
    """An entity without a text or image of its own (``apps.worlds.shown``)."""

    @classmethod
    def setUpTestData(cls):
        cls.extension = Extension.objects.create(
            name_de="Welt", identifier="pantheon-w", type="w"
        )
        cls.world = World.objects.create(
            name_de="Welt",
            brand_name_de="Welt",
            slug="pantheon-w",
            extension=cls.extension,
            is_core=True,
        )
        cls.page = illustrated_wiki_page(cls.world, "ismene")
        cls.category = EntityCategory.objects.create(name_de="Götter")
        cls.entity = Entity.objects.create(
            name_de="Ismene", category=cls.category, wiki_page=cls.page
        )
        cls.entity.extensions.add(cls.extension)

    def test_the_creation_help_shows_the_page(self):
        request = RequestFactory().get("/", {"extensions": self.extension.pk})
        request.user = AnonymousUser()
        view = CreateCharacterInfoView()
        view.setup(request, world_pk=self.extension.pk, epoch_pk=self.extension.pk)
        info = view.entity_info(str(self.entity.pk))
        self.assertEqual(info["description"], "Der Wikieinstieg über das Tier.")
        self.assertEqual(info["image"], self.page.image)

    def test_the_sheet_shows_the_pages_image_and_opens_without_any(self):
        user = User.objects.create_user("priest")
        character = create_campaign("Gods", user, players=[user]).character_set.get()
        character.entity = self.entity
        for image in (self.page.image.url, None):
            if image is None:
                self.page.image = None
                self.page.save()
                self.entity.wiki_page.refresh_from_db()
            for name in (
                "characters/fragments/pantheon.html",
                "characters/sidebar/grace.html",
            ):
                with self.subTest(template=name, image=image):
                    html = get_template(name).template.render(
                        Context(
                            {
                                "object": character,
                                "user": AnonymousUser(),
                                "may_edit": False,
                            }
                        )
                    )
                    self.assertIn("Ismene", html)
                    if image:
                        self.assertIn(f'src="{image}"', html)
                    else:
                        self.assertNotIn("<img", html)

    def test_the_export_has_the_opening_of_pages_anyone_may_read(self):
        def exported():
            return self.category.as_dict()["objects"][0]["description"]

        self.assertEqual(exported(), "Der Wikieinstieg über [[ismene|das Tier]].")
        with translation.override("en"):
            self.assertEqual(exported(), "The wiki opening about [[ismene|the beast]].")
        World.objects.filter(pk=self.world.pk).update(
            is_core=False, visibility=World.Visibility.PRIVATE
        )
        self.assertIsNone(exported())

    def test_the_admin_form_keeps_the_own_empty_text(self):
        self.client.force_login(User.objects.create_superuser("pantheon-admin"))
        response = self.client.get(
            reverse("admin:pantheon_entity_change", args=[self.entity.pk])
        )
        form = response.context["adminform"].form
        self.assertFalse(form["description_de"].value())
        self.assertFalse(form["image"].value())
