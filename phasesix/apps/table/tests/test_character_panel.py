from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign
from apps.characters.models import Character, Pronoun
from apps.rules.models import Extension, Lineage
from apps.table.models import Table
from apps.table.tests.utils import image_bytes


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

    def test_only_editors_and_the_campaigns_gm_open_the_panel(self):
        cases = [
            (self.gm, self.zed, 200),
            (self.gm, self.wren, 200),
            (self.gm, self.ferryman, 200),
            (self.anna, self.zed, 200),
            (self.anna, self.abel, 200),
            (self.anna, self.loner, 200),
            (self.gm, self.stranger, 403),
            (self.gm, self.loner, 403),
            (self.bert, self.zed, 403),
            (self.outsider, self.zed, 403),
        ]
        for user, character, status in cases:
            with self.subTest(user=user.username, character=character.name):
                response = self.get_panel(character, user)
                self.assertEqual(response.status_code, status)
                if status == 200:
                    self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
                    self.assertTrue(response.context["may_edit"])

        self.client.force_login(self.gm)
        response = self.client.get(
            reverse("table:character_panel", kwargs={"pk": 999999})
        )
        self.assertEqual(response.status_code, 404)

    def test_anonymous_is_refused(self):
        self.assertEqual(self.get_panel(self.zed).status_code, 403)
        # A character without owner is editable by everyone on the normal sheet.
        orphan = Character.objects.create(
            name="Orphan",
            lineage=self.lineage,
            pronoun=self.pronoun,
            currency_map=self.currency,
            campaign=self.campaign,
        )
        self.assertEqual(self.get_panel(orphan).status_code, 403)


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

    def test_my_characters_are_the_users_own_player_characters_with_whole_portraits(
        self,
    ):
        url = self.config_for(self.gm)["character_panel_url"]
        self.assertEqual(
            url.replace("{id}", str(self.zed.pk)),
            reverse("table:character_panel", kwargs={"pk": self.zed.pk}),
        )
        self.zed.image.save(
            "zed.png",
            SimpleUploadedFile("zed.png", image_bytes((300, 100)), "image/png"),
        )
        # Only player characters: an NPC the player created gets no "my character" button.
        for user, expected in (
            (self.anna, [(self.abel.pk, "Abel"), (self.zed.pk, "Zed")]),
            (self.bert, [(self.wren.pk, "Wren")]),
            (self.gm, []),
        ):
            with self.subTest(user=user.username):
                mine = self.config_for(user)["my_characters"]
                self.assertEqual(
                    [(character["id"], character["name"]) for character in mine],
                    expected,
                )
        abel, zed = self.config_for(self.anna)["my_characters"]
        self.assertEqual((abel["image_url"], abel["full_image_url"]), (None, None))
        # The own character's portrait is the whole image, not the token crop.
        self.assertNotEqual(zed["full_image_url"], zed["image_url"])
        path = zed["full_image_url"].removeprefix(settings.MEDIA_URL)
        with default_storage.open(path) as stored, Image.open(stored) as image:
            self.assertEqual(image.size, (300, 100))
