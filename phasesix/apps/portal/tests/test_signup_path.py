import re
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import NoReverseMatch, reverse

ENGLISH = {"accept-language": "en"}


def sandbox_reverse(exists):
    """``reverse`` for the ``{% url %}`` tag, with or without ``table:sandbox``.

    The sandbox is built in another task; the pages must render either way.
    """

    def fake_reverse(viewname, *args, **kwargs):
        if viewname == "table:sandbox":
            if exists:
                return "/table/try/"
            raise NoReverseMatch(viewname)
        return reverse(viewname, *args, **kwargs)

    # The tag imports ``reverse`` when it renders.
    return patch("django.urls.reverse", fake_reverse)


def section(response, start, end):
    """The part of the page from the first ``start`` to the next ``end``."""
    content = response.content.decode()
    first = content.index(start)
    return content[first : content.index(end, first)]


def navigation(response):
    return section(response, 'class="container atmospheric-main-navigation"', "</nav>")


def footer(response):
    return section(response, "<footer", "</footer>")


class NavigationAndFooterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("signup-user")

    def test_visitors_get_create_character_and_sign_up_in_the_navigation(self):
        response = self.client.get(reverse("contact"), headers=ENGLISH)

        nav = navigation(response)
        self.assertIn(f'href="{reverse("django_registration_register")}"', nav)
        self.assertIn("main-nav-signup", nav)
        self.assertIn("Sign up", nav)
        self.assertIn(f'href="{reverse("characters:create_character")}"', nav)
        self.assertIn(f'href="{reverse("login")}"', nav)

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

    def test_users_get_neither_in_the_navigation(self):
        self.client.force_login(self.user)

        nav = navigation(self.client.get(reverse("contact"), headers=ENGLISH))

        self.assertNotIn("main-nav-signup", nav)
        self.assertNotIn(reverse("django_registration_register"), nav)
        self.assertNotIn(f'href="{reverse("login")}"', nav)

    def test_the_footer_offers_sign_up_to_visitors_only(self):
        signup = f'href="{reverse("django_registration_register")}"'

        self.assertIn(signup, footer(self.client.get(reverse("contact"))))
        self.client.force_login(self.user)
        self.assertNotIn(signup, footer(self.client.get(reverse("contact"))))

    def test_the_footer_links_the_table_sandbox_once_it_exists(self):
        for exists in (False, True):
            with self.subTest(exists=exists), sandbox_reverse(exists):
                html = footer(self.client.get(reverse("contact"), headers=ENGLISH))

                self.assertEqual('href="/table/try/"' in html, exists)
                self.assertEqual("Try the table" in html, exists)


class ActivationCompleteTests(TestCase):
    url = reverse("django_registration_activation_complete")

    def setUp(self):
        self.client.force_login(User.objects.create_user("activated"))

    def test_the_next_steps_are_catalog_cards(self):
        with sandbox_reverse(False):
            response = self.client.get(self.url, headers=ENGLISH)

        self.assertEqual(response.status_code, 200)
        content = section(response, "activation-complete-page", "</main>")
        self.assertEqual(content.count('class="catalog-card index-card'), 3)
        self.assertIn(f'href="{reverse("characters:create_character")}"', content)
        self.assertIn(f'href="{reverse("campaigns:create")}"', content)
        self.assertIn("Join via an invite link", content)
        self.assertNotIn("Try the table", content)
        self.assertNotIn("style=", content)

    def test_the_table_sandbox_card_appears_once_it_exists(self):
        with sandbox_reverse(True):
            response = self.client.get(self.url, headers=ENGLISH)

        content = section(response, "activation-complete-page", "</main>")
        self.assertEqual(content.count('class="catalog-card index-card'), 4)
        self.assertIn('href="/table/try/"', content)
        self.assertIn("row-cols-xl-4", content)

    def test_the_page_has_one_heading(self):
        response = self.client.get(self.url, headers=ENGLISH)

        headings = re.findall(
            r"<h1(?! class=\"modal-title)[^>]*>", response.content.decode()
        )
        self.assertEqual(len(headings), 1)
        self.assertContains(response, "Account activated</h1>")


class LoginAndRegistrationCopyTests(TestCase):
    def test_the_login_heading_is_translated(self):
        response = self.client.get(reverse("login"), headers={"accept-language": "de"})

        self.assertContains(response, "<h1>Anmelden</h1>", html=True)
        self.assertNotContains(response, "<h1>Login</h1>")

    def test_create_account_keeps_a_safe_next_url(self):
        register = reverse("django_registration_register")
        target = "/campaigns/some-campaign/invite/abc?tab=1&x=2"

        response = self.client.get(reverse("login"), {"next": target})

        self.assertContains(
            response,
            f'href="{register}?next=/campaigns/some-campaign/invite/abc%3Ftab%3D1%26x%3D2"',
        )

    def test_create_account_drops_an_unsafe_next_url(self):
        register = reverse("django_registration_register")

        response = self.client.get(f"{reverse('login')}?next=https://evil.example/")

        self.assertContains(response, f'href="{register}"')
        self.assertNotContains(response, f"{register}?next=")

    def test_the_registration_copy_is_current(self):
        response = self.client.get(
            reverse("django_registration_register"), headers=ENGLISH
        )

        self.assertNotContains(response, "(some day)")
        self.assertContains(response, "run or join campaigns")
        self.assertContains(
            response,
            "Create a free account to keep your characters, run or join campaigns "
            "and play at the virtual table.",
        )
