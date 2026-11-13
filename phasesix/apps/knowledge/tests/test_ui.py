import hashlib
import html
import re

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.urls import reverse

from apps.knowledge.models import AccessToken
from apps.knowledge.prompts import PROMPTS, plot_prompt
from apps.knowledge.tests.utils import (
    KnowledgeTestCase,
    create_campaign,
    create_plot,
    create_user,
)
from apps.worlds.models import World

CARD_URL = reverse("knowledge:access_card")
CREATE_URL = reverse("knowledge:token_create")


def revoke_url(access_token):
    return reverse("knowledge:token_revoke", args=[access_token.pk])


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

    def test_the_card_endpoints_need_ai_access(self):
        self.assertIn(CARD_URL, self.profile_html(self.user, self.user))
        self.assertNotIn(CARD_URL, self.profile_html(self.other, self.user))
        self.assertNotIn(CARD_URL, self.profile_html(self.no_ai, self.no_ai))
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

    def test_generating_shows_the_new_token_once_in_the_snippets(self):
        self.client.force_login(self.other)
        response = self.client.get(CARD_URL)
        self.assertEqual(response.context["access_tokens"], [])
        self.assertNotIn("snippets", response.context)

        response = self.client.post(CREATE_URL, {"name": "  Claude Desktop "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"].count("no-store"), 1)
        token = response.context["token"]
        self.assertTrue(token.startswith("p6_"))
        access_token = AccessToken.objects.get(user=self.other)
        self.assertEqual(response.context["new_token"], access_token)
        self.assertEqual(access_token.name, "Claude Desktop")
        self.assertEqual(
            access_token.digest, hashlib.sha256(token.encode()).hexdigest()
        )
        html = response.content.decode()
        self.assertIn(f'data-clipboard-value="{token}"', html)
        self.assertIn(f"--header &quot;Authorization: Bearer {token}&quot;", html)
        self.assertIn(f"Bearer: {token}", html)
        self.assertIn("/plots/&lt;id&gt;.md", html)

        response = self.client.get(CARD_URL)
        self.assertIsNone(response.context["token"])
        self.assertEqual(response.context["access_tokens"], [access_token])
        card = response.content.decode()
        self.assertNotIn(token, card)
        self.assertIn(access_token.prefix, card)
        self.assertIn("Bearer: &lt;your token&gt;", card)

    def test_a_user_holds_up_to_ten_named_tokens(self):
        self.client.force_login(self.other)
        for name in ("", " ", "x" * 61):
            with self.subTest(name=name):
                response = self.client.post(CREATE_URL, {"name": name})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertFalse(AccessToken.objects.filter(user=self.other).exists())

        first = self.client.post(CREATE_URL, {"name": "Claude"}).context["token"]
        for number in range(2, 11):
            response = self.client.post(CREATE_URL, {"name": f"LLM {number}"})
            self.assertIsNotNone(response.context["token"])
        self.assertFalse(response.context["may_add"])
        self.assertEqual(self.mirror("index.md", token=first).status_code, 200)

        response = self.client.post(CREATE_URL, {"name": "LLM 11"})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["token"])
        self.assertIn("You already have 10 tokens.", response.content.decode())
        self.assertEqual(AccessToken.objects.filter(user=self.other).count(), 10)

    def test_revoking_deletes_only_that_token(self):
        second = AccessToken.issue(self.user, "Codex")
        access_token = AccessToken.objects.get(user=self.user, name="")
        self.client.force_login(self.other)
        AccessToken.issue(self.other)
        # Another user's token is not found.
        self.assertEqual(self.client.post(revoke_url(access_token)).status_code, 404)

        self.client.force_login(self.user)
        self.assertEqual(self.client.get(CREATE_URL).status_code, 405)
        self.assertEqual(self.client.get(revoke_url(access_token)).status_code, 405)
        response = self.client.post(revoke_url(access_token))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([t.name for t in response.context["access_tokens"]], ["Codex"])
        self.assertEqual(self.client.post(revoke_url(access_token)).status_code, 404)
        self.assertEqual(AccessToken.objects.filter(user=self.other).count(), 1)
        self.client.logout()
        self.assertEqual(self.mirror("index.md").status_code, 401)
        self.assertEqual(self.mirror("index.md", token=second).status_code, 200)


class PlotPromptTest(KnowledgeTestCase):
    """The game master copies a filled-in plot prompt from the plot menu."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.player = create_user("player")
        cls.no_ai = create_user("no-ai-gm", may_use_ai=False)
        cls.campaign = create_campaign("Bernstedt", cls.user, players=[cls.player])
        cls.plot = create_plot("Amber road", cls.user, campaign=cls.campaign)
        cls.plain_campaign = create_campaign("Plain", cls.no_ai)
        cls.plain_plot = create_plot(
            "Plain road", cls.no_ai, campaign=cls.plain_campaign
        )
        cls.staff = create_user("curator", is_staff=True)
        cls.master = create_plot("Master road", cls.staff, extensions_from=cls.campaign)

    def setUp(self):
        super().setUp()
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"

    def plot_html(self, user, plot=None, campaign=None, as_player=False):
        plot = plot or self.plot
        url = reverse(
            "plots:xhr_campaign_plot_view",
            kwargs={"campaign_pk": (campaign or self.campaign).pk, "plot_pk": plot.pk},
        )
        if user:
            self.client.force_login(user)
        response = self.client.get(f"{url}?as_player=1" if as_player else url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def copied_prompt(self, page):
        """The text the "Copy LLM prompt" item puts on the clipboard."""
        match = re.search(
            r'data-clipboard-value="([^"]*)"\s*data-clipboard-title="LLM prompt copied"',
            page,
        )
        self.assertIsNotNone(match, "no LLM prompt item")
        return html.unescape(match.group(1))

    def test_the_prompt_explains_the_wiki_only_to_the_worlds_editors(self):
        world = World.objects.create(
            is_core=True,
            name_de="Bernwelt",
            brand_name_de="Bernwelt",
            slug="bernwelt",
            extension=self.campaign.world_extension,
            is_active=False,
        )
        self.assertNotIn("The plot is set in", plot_prompt(self.plot, self.user))
        world.is_active = True
        world.save()
        text = plot_prompt(self.plot, self.user)
        self.assertIn("The plot is set in the world at /worlds/bernwelt.md.", text)
        self.assertIn('search(query, path="/worlds/bernwelt")', text)

        notes = PROMPTS["world"].notes.strip().replace("<world>", "bernwelt")
        text = plot_prompt(self.plot, self.user)
        self.assertNotIn("You may also edit this wiki.", text)
        self.assertNotIn(notes, text)

        # Core worlds are edited by staff.
        self.user.is_staff = True
        self.user.save()
        text = plot_prompt(self.plot, self.user)
        self.assertIn("You may also edit this wiki.", text)
        self.assertIn(notes, text)

    def test_the_game_master_copies_the_prompt_from_the_plot_menu(self):
        page = self.plot_html(self.user)

        self.assertIn("Copy LLM prompt", page)
        text = self.copied_prompt(page)
        self.assertEqual(text, plot_prompt(self.plot, self.user))
        self.assertNotIn(self.token, page)
        self.assertNotIn(AccessToken.objects.get(user=self.user).digest, page)
        # The MCP plot prompt with the connection and the campaign.
        self.assertIn(PROMPTS["plot"].render(plot=self.plot.pk), text)
        self.assertIn(f"/campaigns/{self.campaign.slug}.md", text)
        self.assertIn(
            f"Its virtual tables are listed at /campaigns/{self.campaign.slug}"
            "/tables/index.md.",
            text,
        )
        self.assertIn("goes on a table as GM info, not as hidden notes", text)
        self.assertIn(f"{settings.BASE_URL.rstrip('/')}/llm/mcp", text)
        self.assertIn(f"{self.user.profile.get_absolute_url()}#settings", text)

        # Not for players, the player preview, without AI or anonymous users.
        self.assertNotIn("Copy LLM prompt", self.plot_html(self.player))
        self.assertNotIn("Copy LLM prompt", self.plot_html(self.user, as_player=True))
        page = self.plot_html(self.no_ai, self.plain_plot, self.plain_campaign)
        self.assertIn("dramaturgy-gm-menu", page)
        self.assertNotIn("Copy LLM prompt", page)

        # A master's editor offers it to staff with AI access in its page
        # menu; the plot itself has no menu of its own there.
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk})
        )
        self.assertEqual(response.status_code, 200)
        page = response.content.decode()
        self.assertNotIn("dramaturgy-gm-menu", page)
        menu = page[page.index('id="master-plot-actions"') :]
        text = self.copied_prompt(menu)
        self.assertEqual(text, plot_prompt(self.master, self.staff))
        self.assertNotIn("The plot belongs to the campaign", text)
        self.assertIn(f"/plots/{self.master.pk}/tables/index.md", text)

        self.client.logout()  # This drops the language cookie, too.
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"
        self.assertNotIn("Copy LLM prompt", self.plot_html(None))
