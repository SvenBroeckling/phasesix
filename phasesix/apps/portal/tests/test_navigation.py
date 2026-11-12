from django.contrib.auth.models import AnonymousUser, User
from django.template import Context, Template, TemplateSyntaxError
from django.test import RequestFactory, TestCase
from django.urls import resolve, reverse

from apps.portal.navigation import MAIN_NAV_SECTIONS, main_nav_section


class MainNavSectionTests(TestCase):
    """Every page marks the main navigation item of its section."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("navigator")
        cls.other = User.objects.create_user("stranger")

    def request(self, url, user=None):
        request = RequestFactory().get(url)
        request.resolver_match = resolve(url)
        request.user = user or AnonymousUser()
        return request

    def test_each_page_belongs_to_its_section(self):
        world = {"world_slug": "vell"}
        for section, urls in (
            ("home", [reverse("index")]),
            (
                "worlds",
                [
                    reverse("world:list"),
                    reverse("world:detail", kwargs={"slug": "vell"}),
                    reverse("world:wiki_page", kwargs={**world, "slug": "harbour"}),
                    reverse("world:chronicle", kwargs={**world, "pk": 1}),
                ],
            ),
            (
                "rules",
                [reverse("rulebook:download"), reverse("rulebook:detail", args=[1])],
            ),
            (
                "material",
                [
                    reverse("rules:foe_list"),
                    reverse("rules:foe_detail", kwargs={"slug": "wolf"}),
                    reverse("rules:template_detail", args=[1]),
                    reverse("armory:item_detail", args=[1]),
                    reverse("magic:basespell_detail", args=[1]),
                    reverse("body_modifications:body_modification_type_list"),
                    reverse("plots:library"),
                    reverse("plots:library_plot", args=[1]),
                ],
            ),
            (
                "forum",
                [
                    reverse("forum:board_detail", args=[3]),
                    reverse("forum:thread_detail", args=[1]),
                ],
            ),
            (
                "create_character",
                [
                    reverse("characters:create_character"),
                    reverse("characters:create_character_epoch", args=[1]),
                ],
            ),
            ("search", [reverse("search:results")]),
            (
                "sign_up",
                [
                    reverse("django_registration_register"),
                    reverse("django_registration_complete"),
                ],
            ),
            (None, [reverse("contact"), reverse("campaigns:create_world")]),
        ):
            for url in urls:
                with self.subTest(section=section, url=url):
                    self.assertEqual(main_nav_section(self.request(url)), section)

    def test_the_user_menu_marks_only_the_own_profile_and_account(self):
        own = reverse("portal:profile", kwargs={"slug": self.user.profile.slug})
        other = reverse("portal:profile", kwargs={"slug": self.other.profile.slug})
        for url, user, section in (
            (own, self.user, "account"),
            (other, self.user, None),
            (own, None, None),
            (reverse("password_change"), self.user, "account"),
        ):
            with self.subTest(url=url, user=user):
                self.assertEqual(main_nav_section(self.request(url, user)), section)

    def test_the_tag_marks_the_pages_section(self):
        request = self.request(reverse("armory:item_detail", args=[1]))
        for section in MAIN_NAV_SECTIONS:
            with self.subTest(section=section):
                rendered = Template(
                    "{% load portal_extras %}"
                    f'{{% main_nav_active "{section}" as active %}}{{{{ active }}}}'
                ).render(Context({"request": request}))
                self.assertEqual(rendered, "active" if section == "material" else "")
        with self.assertRaises(TemplateSyntaxError):
            Template(
                '{% load portal_extras %}{% main_nav_active "armory" as active %}'
            ).render(Context({"request": request}))
