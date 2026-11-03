import re

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

ENGLISH = {"accept-language": "en"}


def section(response, start, end):
    """The part of the page from the first ``start`` to the next ``end``."""
    content = response.content.decode()
    first = content.index(start)
    return content[first : content.index(end, first)]


def navigation(response):
    return section(response, 'class="container atmospheric-main-navigation"', "</nav>")


class NavigationTests(TestCase):
    def test_sign_up_is_a_nav_link_marked_active_on_the_registration_page(self):
        register = reverse("django_registration_register")
        for url, active in ((reverse("contact"), False), (register, True)):
            with self.subTest(url=url):
                nav = navigation(self.client.get(url, headers=ENGLISH))

                link = re.search(
                    rf'<a href="{re.escape(register)}"\s+class="([^"]*)">(.*?)</a>',
                    nav,
                    re.DOTALL,
                )
                classes = link.group(1).split()
                self.assertIn("nav-link", classes)
                self.assertIn("main-nav-signup", classes)
                self.assertNotIn("btn", classes)
                self.assertEqual("active" in classes, active)
                self.assertIn(
                    'class="fas fa-id-card mb-0" aria-hidden="true"', link.group(2)
                )
                self.assertIn("<span>Sign up</span>", link.group(2))


class ActivationCompleteTests(TestCase):
    url = reverse("django_registration_activation_complete")

    def setUp(self):
        self.client.force_login(User.objects.create_user("activated"))

    def test_the_page_has_one_heading(self):
        response = self.client.get(self.url, headers=ENGLISH)

        headings = re.findall(
            r"<h1(?! class=\"modal-title)[^>]*>", response.content.decode()
        )
        self.assertEqual(len(headings), 1)
        self.assertContains(response, "Account activated</h1>")


class LoginAndRegistrationCopyTests(TestCase):
    def test_create_account_keeps_only_a_safe_next_url(self):
        register = reverse("django_registration_register")
        target = "/campaigns/some-campaign/invite/abc?tab=1&x=2"

        response = self.client.get(reverse("login"), {"next": target})

        self.assertEqual(response.context["next"], target)
        self.assertContains(
            response,
            f'href="{register}?next=/campaigns/some-campaign/invite/abc%3Ftab%3D1%26x%3D2"',
        )
        response = self.client.get(reverse("login"), {"next": "https://evil.example/"})
        self.assertEqual(response.context["next"], "")
