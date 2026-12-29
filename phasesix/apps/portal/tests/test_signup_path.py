import html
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
    def test_sign_up_is_a_nav_link(self):
        # Which page marks it: apps.portal.tests.test_navigation.
        register = reverse("django_registration_register")
        nav = navigation(self.client.get(reverse("contact"), headers=ENGLISH))

        link = re.search(
            rf'<a href="{re.escape(register)}"\s+class="([^"]*)">(.*?)</a>',
            nav,
            re.DOTALL,
        )
        classes = link.group(1).split()
        self.assertIn("nav-link", classes)
        self.assertIn("main-nav-signup", classes)
        self.assertNotIn("btn", classes)
        self.assertIn('class="fas fa-id-card mb-0" aria-hidden="true"', link.group(2))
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


class LoginReturnsToThePageTests(TestCase):
    def setUp(self):
        User.objects.create_user("returning", password="secret-pass")

    def login_link(self, response):
        return html.unescape(
            re.search(
                rf'<a href="({re.escape(reverse("login"))}[^"]*)"', navigation(response)
            )[1]
        )

    def hidden_next(self, response):
        return html.unescape(
            re.search(r'name="next" value="([^"]*)"', response.content.decode())[1]
        )

    def test_the_nav_link_returns_to_the_visited_page(self):
        page = reverse("contact") + "?tab=1&x=2"
        link = self.login_link(self.client.get(page))
        target = self.hidden_next(self.client.get(link))
        self.assertEqual(target, page)

        # A wrong password keeps the destination.
        data = {"username": "returning", "password": "wrong", "next": target}
        response = self.client.post(reverse("login"), data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.hidden_next(response), page)
        self.assertEqual(self.login_link(response), link)

        data["password"] = "secret-pass"
        response = self.client.post(reverse("login"), data)
        self.assertRedirects(response, page, fetch_redirect_response=False)

    def test_account_pages_are_no_destination(self):
        login = reverse("login")
        self.assertEqual(self.login_link(self.client.get(login)), login)
        register = reverse("django_registration_register")
        response = self.client.get(register, {"next": "/worlds/"})
        self.assertEqual(self.login_link(response), f"{login}?next=/worlds/")

    def test_a_foreign_destination_is_dropped(self):
        data = {
            "username": "returning",
            "password": "secret-pass",
            "next": "https://evil.example/",
        }
        response = self.client.post(reverse("login"), data)
        self.assertRedirects(response, "/", fetch_redirect_response=False)
