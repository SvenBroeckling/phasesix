import re

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.rules.models import Extension, Lineage
from apps.table import importmap
from apps.table.models import Table


class CharacterPanelFixtures(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gm = User.objects.create_user("gm")
        cls.anna = User.objects.create_user("anna")
        cls.bert = User.objects.create_user("bert")
        cls.outsider = User.objects.create_user("outsider")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.campaign = cls.create_campaign("Sunken Crypt", cls.gm)
        cls.other_campaign = cls.create_campaign("Elsewhere", cls.outsider)
        cls.pronoun = Pronoun.objects.create(
            nominative_de="sie",
            dative_de="ihr",
            possessive_de="ihr",
            copula_verb_de="ist",
        )
        cls.lineage = Lineage.objects.create(name_de="Mensch")

        cls.zed = cls.character(cls.anna, "Zed", campaign=cls.campaign)
        cls.abel = cls.character(cls.anna, "Abel", campaign=cls.campaign)
        cls.wren = cls.character(cls.bert, "Wren", campaign=cls.campaign)
        cls.ferryman = cls.character(
            cls.bert, "Ferryman", plot=cls.campaign.get_or_create_plot()
        )
        cls.stranger = cls.character(
            cls.outsider, "Stranger", campaign=cls.other_campaign
        )
        cls.loner = cls.character(cls.anna, "Loner")
        cls.table = Table.objects.create(campaign=cls.campaign, name="Crypt")

    @classmethod
    def create_campaign(cls, name, gm):
        return Campaign.objects.create(
            name=name,
            created_by=gm,
            world_extension=Extension.objects.create(
                name_de=f"World {name}", identifier=f"world-{name}", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de=f"Epoch {name}", identifier=f"epoch-{name}", type="e"
            ),
            currency_map=cls.currency,
        )

    @classmethod
    def character(cls, user, name, **campaigns):
        return Character.objects.create(
            name=name,
            created_by=user,
            lineage=cls.lineage,
            pronoun=cls.pronoun,
            currency_map=cls.currency,
            **campaigns,
        )


class CharacterPanelTest(CharacterPanelFixtures):
    """The compact sheet in the table's character fly-in: the character's editors and the
    GM of its campaign's tables only."""

    def get_panel(self, character, user=None):
        if user is not None:
            self.client.force_login(user)
        return self.client.get(
            reverse("table:character_panel", kwargs={"pk": character.pk})
        )

    def test_gm_opens_player_characters_and_npcs_of_the_campaign(self):
        for character in (self.zed, self.wren, self.ferryman):
            with self.subTest(character=character.name):
                self.assertEqual(self.get_panel(character, self.gm).status_code, 200)

    def test_owner_opens_own_characters(self):
        for character in (self.zed, self.abel, self.loner):
            with self.subTest(character=character.name):
                self.assertEqual(self.get_panel(character, self.anna).status_code, 200)

    def test_embed_script_is_cache_busted(self):
        url = importmap.asset_url("table/js/panel_embed.js")
        self.assertIn("?v=", url)
        self.assertContains(self.get_panel(self.zed, self.anna), f'src="{url}"')

    def test_other_player_is_refused(self):
        self.assertEqual(self.get_panel(self.zed, self.bert).status_code, 403)

    def test_gm_is_refused_outside_the_campaign(self):
        for character in (self.stranger, self.loner):
            with self.subTest(character=character.name):
                self.assertEqual(self.get_panel(character, self.gm).status_code, 403)

    def test_outsider_is_refused(self):
        self.assertEqual(self.get_panel(self.zed, self.outsider).status_code, 403)

    def test_anonymous_is_refused(self):
        self.assertEqual(self.get_panel(self.zed).status_code, 403)

    def test_anonymous_is_refused_for_a_character_without_owner(self):
        # Such characters are editable by everyone on the normal sheet.
        orphan = Character.objects.create(
            name="Orphan",
            lineage=self.lineage,
            pronoun=self.pronoun,
            currency_map=self.currency,
            campaign=self.campaign,
        )
        self.assertEqual(self.get_panel(orphan).status_code, 403)

    def test_unknown_character_is_not_found(self):
        self.client.force_login(self.gm)
        response = self.client.get(
            reverse("table:character_panel", kwargs={"pk": 999999})
        )
        self.assertEqual(response.status_code, 404)

    def test_page_is_a_frameable_compact_sheet_on_the_campaign_socket(self):
        response = self.get_panel(self.zed, self.anna)
        self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
        self.assertTrue(response.context["may_edit"])
        html = response.content.decode()
        self.assertNotIn('class="navbar', html)
        self.assertNotIn("<footer", html)
        self.assertIn(
            f'<div class="d-none" id="room-url">ws://testserver/ws/campaign/'
            f"{self.zed.ws_room_name}/</div>",
            html,
        )
        self.assertIn("js/campaign_socket.js", html)
        for fragment in ("status", "character", "combat", "gear", "notes"):
            with self.subTest(fragment=fragment):
                self.assertIn(
                    reverse(
                        "characters:xhr_detail_fragment",
                        kwargs={"pk": self.zed.pk, "fragment_template": fragment},
                    ),
                    html,
                )

    def test_panel_shows_its_own_roll_toasts_only_on_request(self):
        # The table and the campaign page show the rolls; the curators desk can't.
        self.assertContains(
            self.get_panel(self.zed, self.anna), 'data-embedded="table"'
        )
        response = self.client.get(
            reverse("table:character_panel", kwargs={"pk": self.zed.pk}) + "?toasts=1"
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "data-embedded")

    def test_sections_start_collapsed_and_load_when_first_opened(self):
        html = self.get_panel(self.zed, self.anna).content.decode()

        sections = re.findall(r"<details[^>]*>", html)
        self.assertGreaterEqual(len(sections), 4)
        self.assertFalse([tag for tag in sections if " open" in tag])
        self.assertEqual(html.count("<summary"), len(sections))
        # Each section's fragment waits for its first opening; the status stays loaded.
        self.assertEqual(
            html.count('hx-trigger="toggle once from:closest details,'), len(sections)
        )
        self.assertIn('hx-trigger="load, refresh-fragments', html)


class CharacterPanelConfigTest(CharacterPanelFixtures):
    """The table config tells the client where the panel lives and which characters are the
    user's own."""

    def config_for(self, user):
        self.client.force_login(user)
        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        )
        self.assertEqual(response.status_code, 200)
        return response.context["config"]

    def test_panel_url_template_resolves_to_the_panel(self):
        url = self.config_for(self.gm)["character_panel_url"]
        self.assertEqual(
            url.replace("{id}", str(self.zed.pk)),
            reverse("table:character_panel", kwargs={"pk": self.zed.pk}),
        )

    def test_my_characters_are_the_users_own_player_characters_here(self):
        self.assertEqual(
            self.config_for(self.anna)["my_characters"],
            [
                {"id": self.abel.pk, "name": "Abel", "image_url": None},
                {"id": self.zed.pk, "name": "Zed", "image_url": None},
            ],
        )
        # Only player characters: an NPC the player created gets no "my character" button.
        self.assertEqual(
            self.config_for(self.bert)["my_characters"],
            [{"id": self.wren.pk, "name": "Wren", "image_url": None}],
        )
        self.assertEqual(self.config_for(self.gm)["my_characters"], [])
