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

    def test_the_prompt_is_the_mcp_plot_prompt_with_connection_and_campaign(self):
        text = plot_prompt(self.plot, self.user)

        self.assertIn(PROMPTS["plot"].render(plot=self.plot.pk), text)
        self.assertIn(f"/plots/{self.plot.pk}.md", text)
        self.assertIn(f"/campaigns/{self.campaign.slug}.md", text)
        self.assertIn(f"{settings.BASE_URL.rstrip('/')}/llm/mcp", text)
        self.assertIn(
            f"{self.user.profile.get_absolute_url()}#settings",
            text,
        )
        self.assertNotIn(self.token, text)

    def test_the_prompt_names_the_world_only_when_readable(self):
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

    def test_the_prompt_explains_the_wiki_only_to_the_worlds_editors(self):
        world = World.objects.create(
            is_core=True,
            name_de="Bernwelt",
            brand_name_de="Bernwelt",
            slug="bernwelt",
            extension=self.campaign.world_extension,
        )
        notes = PROMPTS["world"].notes.strip().replace("<world>", "bernwelt")
        text = plot_prompt(self.plot, self.user)
        self.assertNotIn("You may also edit this wiki.", text)
        self.assertNotIn(notes, text)

        world.created_by = self.user
        world.save()
        text = plot_prompt(self.plot, self.user)
        self.assertIn("You may also edit this wiki.", text)
        self.assertIn(notes, text)

    def test_the_prompt_of_a_master_plot_names_no_campaign(self):
        text = plot_prompt(self.master, self.staff)

        self.assertIn(f"/plots/{self.master.pk}.md", text)
        self.assertNotIn("The plot belongs to the campaign", text)
        self.assertIn(f"/plots/{self.master.pk}/tables/index.md", text)

    def test_the_prompt_lists_the_campaign_tables(self):
        text = plot_prompt(self.plot, self.user)
        self.assertIn(
            f"Its virtual tables are listed at /campaigns/{self.campaign.slug}"
            "/tables/index.md.",
            text,
        )

    def test_the_game_master_copies_the_prompt_from_the_plot_menu(self):
        page = self.plot_html(self.user)

        self.assertIn("Copy LLM prompt", page)
        self.assertEqual(self.copied_prompt(page), plot_prompt(self.plot, self.user))
        self.assertNotIn(self.token, page)
        self.assertNotIn(AccessToken.objects.get(user=self.user).digest, page)

    def test_the_item_needs_ai_access(self):
        page = self.plot_html(self.no_ai, self.plain_plot, self.plain_campaign)

        self.assertIn("dramaturgy-gm-menu", page)
        self.assertNotIn("Copy LLM prompt", page)
        self.assertNotIn("/llm/mcp", page)

    def test_players_and_the_player_preview_get_no_prompt(self):
        self.assertNotIn("Copy LLM prompt", self.plot_html(self.player))
        self.assertNotIn("Copy LLM prompt", self.plot_html(self.user, as_player=True))

    def test_anonymous_users_get_no_prompt(self):
        url = reverse(
            "plots:xhr_campaign_plot_view",
            kwargs={"campaign_pk": self.campaign.pk, "plot_pk": self.plot.pk},
        )
        self.assertNotIn("Copy LLM prompt", self.client.get(url).content.decode())

    def test_a_master_plot_menu_offers_the_prompt_to_staff_with_ai_access(self):
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse("plots:xhr_master_plot_view", kwargs={"plot_pk": self.master.pk})
        )
        self.assertEqual(response.status_code, 200)
        page = response.content.decode()
        self.assertEqual(self.copied_prompt(page), plot_prompt(self.master, self.staff))
