import hashlib

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.urls import reverse

from apps.knowledge.models import AccessToken
from apps.knowledge.tests.utils import KnowledgeTestCase, create_user

CARD_URL = reverse("knowledge:access_card")
CREATE_URL = reverse("knowledge:token_create")
REVOKE_URL = reverse("knowledge:token_revoke")


class ProfileCardTest(KnowledgeTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.other = create_user("other")
        cls.no_ai = create_user("no-ai", may_use_ai=False)

    def setUp(self):
        super().setUp()
        # The assertions read the English texts; German is the default.
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"

    def profile_html(self, viewer, owner):
        self.client.force_login(viewer)
        response = self.client.get(owner.profile.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_the_card_is_shown_to_the_owner_with_ai_access(self):
        self.assertIn(CARD_URL, self.profile_html(self.user, self.user))

    def test_the_card_is_hidden_from_others_and_without_ai_access(self):
        self.assertNotIn(CARD_URL, self.profile_html(self.other, self.user))
        self.assertNotIn(CARD_URL, self.profile_html(self.no_ai, self.no_ai))

    def test_the_card_endpoints_need_ai_access(self):
        self.client.force_login(self.no_ai)
        self.assertEqual(self.client.get(CARD_URL).status_code, 403)
        self.assertEqual(self.client.post(CREATE_URL).status_code, 403)
        self.assertFalse(AccessToken.objects.filter(user=self.no_ai).exists())

    def test_the_card_endpoints_need_a_login(self):
        self.assertEqual(self.client.get(CARD_URL).status_code, 302)
        self.assertEqual(self.client.post(CREATE_URL).status_code, 302)

    def test_an_expired_session_sends_htmx_to_the_login_page(self):
        profile_url = "http://testserver/portal/profile/reader#settings"
        response = self.client.post(
            CREATE_URL, headers={"HX-Request": "true", "HX-Current-URL": profile_url}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["HX-Redirect"],
            redirect_to_login(profile_url).url,
        )
        self.assertFalse(AccessToken.objects.filter(user=self.other).exists())

    def test_the_card_shows_the_token_state_but_never_the_token(self):
        self.client.force_login(self.user)
        html = self.client.get(CARD_URL).content.decode()
        self.assertIn("Your LLM acts as you.", html)
        self.assertIn(AccessToken.objects.get(user=self.user).prefix, html)
        self.assertNotIn(self.token, html)
        self.assertIn("Replace &lt;your token&gt; with your token.", html)
        self.assertIn("Bearer &lt;your token&gt;", html)

    def test_generating_shows_the_new_token_once_in_the_snippets(self):
        self.client.force_login(self.other)
        self.assertIn(
            "You have no token yet.", self.client.get(CARD_URL).content.decode()
        )

        response = self.client.post(CREATE_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"].count("no-store"), 1)
        html = response.content.decode()
        token = html.split('data-clipboard-value="', 1)[1].split('"', 1)[0]
        self.assertTrue(token.startswith("p6_"))
        self.assertEqual(
            AccessToken.objects.get(user=self.other).digest,
            hashlib.sha256(token.encode()).hexdigest(),
        )
        self.assertIn(f"--header &quot;Authorization: Bearer {token}&quot;", html)
        self.assertIn(f"Bearer: {token}", html)
        self.assertIn("/plots/&lt;id&gt;.md", html)

        self.assertNotIn(token, self.client.get(CARD_URL).content.decode())

    def test_generating_replaces_the_old_token(self):
        self.client.force_login(self.user)
        self.client.post(CREATE_URL)
        self.assertEqual(AccessToken.objects.filter(user=self.user).count(), 1)
        self.assertEqual(self.mirror("index.md").status_code, 401)

    def test_revoking_deletes_the_token(self):
        self.client.force_login(self.user)
        response = self.client.post(REVOKE_URL)
        self.assertEqual(response.status_code, 200)
        self.assertIn("You have no token yet.", response.content.decode())
        self.assertFalse(AccessToken.objects.filter(user=self.user).exists())
        self.client.logout()
        self.assertEqual(self.mirror("index.md").status_code, 401)

    def test_the_token_forms_swap_the_card_and_codex_has_a_hint(self):
        self.client.force_login(self.user)
        html = self.client.get(CARD_URL).content.decode()
        self.assertIn(f'hx-post="{CREATE_URL}"', html)
        self.assertIn(f'hx-post="{REVOKE_URL}"', html)
        self.assertIn('hx-target="#llm-access-body"', html)
        self.assertNotIn("data-fetch-form", html)
        self.assertIn("experimental_use_rmcp_client", html)

    def test_the_token_views_only_accept_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(CREATE_URL).status_code, 405)
        self.assertEqual(self.client.get(REVOKE_URL).status_code, 405)

    def test_the_card_is_translated(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "de"
        self.client.force_login(self.user)
        html = self.client.get(CARD_URL).content.decode()
        self.assertIn("Dein LLM handelt in deinem Namen.", html)
        self.assertIn("Kopieren", html)
