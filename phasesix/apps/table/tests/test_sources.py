import io
import json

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
from apps.plots.models import Plot, PlotElement
from apps.rules.models import Extension, Foe, FoeType, Lineage
from apps.table.models import Table
from apps.table.sources import (
    get_source,
    resolve_source,
    token_defaults,
    token_sources,
)


def png_file(name="token.png"):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class TokenSourceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.game_master = User.objects.create_user("game-master")
        cls.player = User.objects.create_user("player")
        cls.other_player = User.objects.create_user("other-player")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(name_de="Epoch", identifier="epoch", type="e")
        world = Extension.objects.create(name_de="World", identifier="world", type="w")
        cls.campaign = Campaign.objects.create(
            name="Campaign",
            created_by=cls.game_master,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=cls.currency,
        )
        cls.other_campaign = Campaign.objects.create(
            name="Other campaign",
            created_by=cls.other_player,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=cls.currency,
        )
        cls.pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        cls.lineage = Lineage.objects.create(name_de="Human", base_max_health=8)
        cls.foe_type = FoeType.objects.create(name_en="Beasts")

        cls.zora = cls.create_character("Zora", campaign=cls.campaign, user=cls.player)
        cls.anton = cls.create_character(
            "anton", campaign=cls.campaign, user=cls.other_player
        )
        cls.innkeeper = cls.create_character(
            "Innkeeper", npc_campaign=cls.campaign, user=cls.game_master
        )
        cls.stranger = cls.create_character(
            "Stranger", campaign=cls.other_campaign, user=cls.other_player
        )
        cls.stranger_npc = cls.create_character(
            "Stranger NPC", npc_campaign=cls.other_campaign, user=cls.other_player
        )
        cls.wolf = Foe.objects.create(name_en="Wolf", name_de="Wolf", type=cls.foe_type)
        cls.bear = Foe.objects.create(name_en="Bear", name_de="Bär", type=cls.foe_type)
        cls.bear.health = 12
        cls.bear.save()
        # The foes of the campaign plot are the foe sources; the rat stands in
        # another campaign's plot only.
        cls.rat = Foe.objects.create(name_en="Rat", name_de="Ratte", type=cls.foe_type)
        cls.element = cls.create_plot(cls.campaign)
        cls.element.foes.set([cls.wolf, cls.bear])
        cls.create_plot(cls.other_campaign).foes.set([cls.rat])
        cls.stranger_user = User.objects.create_user("stranger")
        cls.table = Table.objects.create(campaign=cls.campaign, name="Ruins")
        cls.sources_url = reverse("table:sources", kwargs={"pk": cls.table.pk})

    @classmethod
    def create_plot(cls, campaign):
        """A plot of ``campaign`` and its one element."""
        plot = Plot.objects.create(
            name="Plot",
            player_abstract="",
            gm_description="",
            epoch_extension=campaign.epoch_extension,
            world_extension=campaign.world_extension,
            created_by=campaign.created_by,
            campaign=campaign,
        )
        return PlotElement.objects.create(plot=plot, name="Scene")

    @classmethod
    def create_character(cls, name, user, campaign=None, npc_campaign=None):
        return Character.objects.create(
            name=name,
            pronoun=cls.pronoun,
            lineage=cls.lineage,
            currency_map=cls.currency,
            created_by=user,
            campaign=campaign,
            npc_campaign=npc_campaign,
            health=5,
        )

    def test_token_sources_lists_campaign_sources_sorted_by_kind_and_name(self):
        sources = token_sources(self.campaign)

        self.assertEqual(
            [(s["kind"], s["id"]) for s in sources],
            [
                ("character", self.anton.id),
                ("character", self.zora.id),
                ("npc", self.innkeeper.id),
                ("plot_foe", self.bear.id),
                ("plot_foe", self.wolf.id),
            ],
        )

    def test_token_sources_entries_follow_contract(self):
        by_key = {(s["kind"], s["id"]): s for s in token_sources(self.campaign)}

        self.assertEqual(
            by_key[("character", self.zora.id)],
            {
                "kind": "character",
                "id": self.zora.id,
                "name": "Zora",
                "image_url": None,
                "owner_user_id": self.player.id,
                "health": None,
            },
        )
        self.assertIsNone(by_key[("npc", self.innkeeper.id)]["owner_user_id"])
        self.assertEqual(
            by_key[("plot_foe", self.wolf.id)],
            {
                "kind": "plot_foe",
                "id": self.wolf.id,
                "name": "Wolf",
                "image_url": None,
                "owner_user_id": None,
                "health": {"value": 6, "max": 6},
            },
        )

    def test_token_sources_query_count_does_not_grow_with_sources(self):
        # PCs, NPCs, pets and plot foes: one query each.
        with self.assertNumQueries(4):
            token_sources(self.campaign)

        for i in range(3):
            self.create_character(f"PC {i}", campaign=self.campaign, user=self.player)
            self.create_character(
                f"NPC {i}", npc_campaign=self.campaign, user=self.game_master
            )
            self.element.foes.add(
                Foe.objects.create(name_en=f"Foe {i}", type=self.foe_type)
            )

        with self.assertNumQueries(4):
            self.assertEqual(len(token_sources(self.campaign)), 14)

    def test_token_sources_returns_thumbnail_url_for_images(self):
        self.zora.image = png_file()
        self.zora.save()
        self.wolf.image = png_file("wolf.png")
        self.wolf.save()

        by_key = {(s["kind"], s["id"]): s for s in token_sources(self.campaign)}

        for key in (("character", self.zora.id), ("plot_foe", self.wolf.id)):
            self.assertTrue(
                by_key[key]["image_url"].startswith(settings.MEDIA_URL), key
            )

    def red_share_of_token_image(self, focal_x=None):
        """Share of red pixels in the token thumbnail of a red|blue image."""
        image = Image.new("RGB", (600, 300), "blue")
        image.paste((255, 0, 0), (0, 0, 300, 300))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        self.zora.image = SimpleUploadedFile(
            f"split-{focal_x}.png", buffer.getvalue(), content_type="image/png"
        )
        if focal_x is not None:
            self.zora.image_focal_x = focal_x
        self.zora.save()

        url = token_defaults("character", self.zora)["url"]
        self.assertTrue(url.startswith(settings.MEDIA_URL))
        with default_storage.open(url.removeprefix(settings.MEDIA_URL)) as stored:
            thumbnail = Image.open(stored).convert("RGB")
        self.assertEqual(thumbnail.size, (256, 256))
        pixels = list(thumbnail.getdata())
        red = sum(1 for r, _g, b in pixels if r > 128 and b < 128)
        return red / len(pixels)

    def test_token_image_is_cropped_around_the_focal_point(self):
        self.assertGreater(self.red_share_of_token_image(focal_x=10), 0.8)
        self.assertLess(self.red_share_of_token_image(focal_x=90), 0.2)

    def test_token_image_without_focal_point_is_cropped_centred(self):
        self.assertAlmostEqual(self.red_share_of_token_image(), 0.5, delta=0.05)

    def test_get_source_finds_campaign_sources(self):
        self.assertEqual(
            get_source(self.campaign, "character", self.zora.id), self.zora
        )
        self.assertEqual(
            get_source(self.campaign, "npc", str(self.innkeeper.id)), self.innkeeper
        )
        self.assertEqual(get_source(self.campaign, "plot_foe", self.wolf.id), self.wolf)

    def test_get_source_rejects_foreign_wrong_kind_unknown_and_malformed(self):
        for kind, source_id in (
            ("character", self.stranger.id),
            ("npc", self.stranger_npc.id),
            ("plot_foe", self.rat.id),
            ("npc", self.zora.id),
            ("character", self.innkeeper.id),
            ("plot_foe", self.rat.id + 1000),
            ("character", 999999),
            ("character", "abc"),
            ("plot_foe", None),
            ("foe", self.wolf.id),
            ("dragon", self.zora.id),
        ):
            with (
                self.subTest(kind=kind, source_id=source_id),
                self.assertRaises(LookupError),
            ):
                get_source(self.campaign, kind, source_id)

    def test_resolve_source_finds_campaign_sources(self):
        self.assertEqual(
            resolve_source(self.campaign, character_id=self.zora.id),
            ("character", self.zora),
        )
        self.assertEqual(
            resolve_source(self.campaign, character_id=str(self.innkeeper.id)),
            ("npc", self.innkeeper),
        )
        self.assertEqual(
            resolve_source(self.campaign, foe_id=self.wolf.id),
            ("plot_foe", self.wolf),
        )

    def test_resolve_source_rejects_foreign_unknown_and_malformed_ids(self):
        for kwargs in (
            {"character_id": self.stranger.id},
            {"character_id": self.stranger_npc.id},
            {"foe_id": self.rat.id},
            {"character_id": 999999},
            {"character_id": "abc"},
            {"foe_id": [1]},
            {},
            {"character_id": self.zora.id, "foe_id": self.wolf.id},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(LookupError):
                resolve_source(self.campaign, **kwargs)

    def test_token_defaults_for_player_character(self):
        defaults = token_defaults(
            *resolve_source(self.campaign, character_id=self.zora.id)
        )

        self.assertEqual(defaults["kind"], "token")
        self.assertEqual(defaults["layer"], "tokens")
        self.assertEqual(defaults["name"], "Zora")
        self.assertIsNone(defaults["url"])
        self.assertEqual(defaults["controlled_by"], [self.player.id])
        self.assertEqual(defaults["character_id"], self.zora.id)
        self.assertIsNone(defaults["foe_id"])
        self.assertEqual(defaults["data"]["shape"], "round")
        self.assertEqual(defaults["data"]["health"], {"value": 5, "max": 8})
        self.assertEqual(
            set(defaults["data"]["border"]), {"color", "width", "style", "glow"}
        )
        self.assertEqual(defaults["data"]["border"]["style"], "solid")
        self.assertEqual(defaults["data"]["border"]["glow"], 0)

    def test_token_defaults_for_npc_is_not_controlled_by_its_creator(self):
        defaults = token_defaults("npc", self.innkeeper)

        self.assertEqual(defaults["controlled_by"], [])
        self.assertEqual(defaults["character_id"], self.innkeeper.id)

    def test_token_defaults_for_plot_foe(self):
        self.wolf.image = png_file("wolf.png")
        self.wolf.save()

        defaults = token_defaults("plot_foe", self.wolf)

        self.assertEqual(defaults["name"], "Wolf")
        self.assertTrue(defaults["url"].startswith(settings.MEDIA_URL))
        self.assertEqual(defaults["controlled_by"], [])
        self.assertIsNone(defaults["character_id"])
        self.assertEqual(defaults["foe_id"], self.wolf.id)
        self.assertEqual(defaults["data"]["health"], {"value": 6, "max": 6})

    def test_token_defaults_rejects_unknown_kind(self):
        with self.assertRaises(ValueError):
            token_defaults("dragon", self.zora)

    def test_sources_view_is_gm_only(self):
        for name, user, status in (
            ("anonymous", None, 403),
            ("stranger", self.stranger_user, 403),
            ("player", self.player, 403),
            ("gm", self.game_master, 200),
        ):
            with self.subTest(user=name):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                self.assertEqual(self.client.get(self.sources_url).status_code, status)

    def test_sources_view_returns_campaign_sources_as_json(self):
        self.client.force_login(self.game_master)

        response = self.client.get(self.sources_url)

        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(
            response.json(),
            json.loads(json.dumps({"sources": token_sources(self.campaign)})),
        )
        self.assertEqual(
            [s["name"] for s in response.json()["sources"]],
            ["anton", "Zora", "Innkeeper", "Bär", "Wolf"],
        )

    def test_sources_view_rejects_post_and_unknown_tables(self):
        self.client.force_login(self.game_master)

        self.assertEqual(self.client.post(self.sources_url).status_code, 405)
        unknown_url = reverse("table:sources", kwargs={"pk": self.table.pk + 1000})
        self.assertEqual(self.client.get(unknown_url).status_code, 404)

    def test_detail_config_contains_sources_url(self):
        self.client.force_login(self.game_master)

        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        )

        config = json.loads(
            response.content.decode()
            .split('<script id="table-config" type="application/json">')[1]
            .split("</script>")[0]
        )
        self.assertEqual(config["sources_url"], self.sources_url)
