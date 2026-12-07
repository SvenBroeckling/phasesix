"""``PhaseSixHost``: roles, capabilities and the table page's config."""

import json
import re

from django.contrib.auth.models import AnonymousUser
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.test import TestCase, override_settings
from django.urls import reverse
from taflor_protocol import validator
from taflor_server.host import ROLE_DENIED, ROLE_GM, ROLE_PLAYER, ROLE_VIEWER

from apps.table_phasesix import bridge
from apps.table_phasesix.host import MASTER_DROPS, PhaseSixHost
from apps.table_phasesix.tests.utils import create_table_world

PAGE_CONFIG = validator("page-config/v1.json")

#: The skin of a request without a world (phasesix.org).
SKIN = "skin-phasesix:phasesix"


def page_config(response):
    """The config as the page renders it, checked against the schema."""
    config = json.loads(
        response.content.decode()
        .split('<script id="table-config" type="application/json">')[1]
        .split("</script>")[0]
    )
    PAGE_CONFIG.validate(config)
    return config


class HostTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        self.host = PhaseSixHost()

    def test_the_page_head_loads_the_sites_font_awesome_and_favicon(self):
        """The status effects on tokens are Font Awesome icons: the table page loads the
        site's webfont build, as ``base.html`` does, with the fonts it names."""
        head = self.host.page_head(None, self.table)
        self.assertEqual(
            [(link["rel"], link["href"]) for link in head],
            [
                ("stylesheet", static("vendor/fontawesome/css/all.min.css")),
                ("icon", static("favicon/favicon-32x32.png")),
            ],
        )
        stylesheet = finders.find("vendor/fontawesome/css/all.min.css")
        with open(stylesheet, encoding="utf-8") as css:
            fonts = set(re.findall(r"url\(\.\./(webfonts/[^)?#]+)", css.read()))
        self.assertTrue(fonts)
        for font in fonts:
            with self.subTest(font=font):
                self.assertTrue(finders.find(f"vendor/fontawesome/{font}"))
        self.client.force_login(self.gm)
        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        )
        self.assertContains(response, static("vendor/fontawesome/css/all.min.css"))

    def test_roles_follow_the_campaign_and_the_master_plot(self):
        Visibility = self.campaign.Visibility
        cases = [
            (self.table, self.gm, ROLE_GM),
            (self.table, self.player, ROLE_PLAYER),
            (self.table, self.stranger, ROLE_DENIED),
            (self.table, AnonymousUser(), ROLE_DENIED),
            (self.master_table, self.staff, ROLE_GM),
            (self.master_table, self.gm, ROLE_DENIED),
            (self.master_table, AnonymousUser(), ROLE_DENIED),
        ]
        for table, user, role in cases:
            with self.subTest(table=table.name, user=str(user)):
                self.assertEqual(self.host.role_for(table, user), role)
        self.campaign.visibility = Visibility.PUBLIC
        self.campaign.save()
        for user in (self.stranger, AnonymousUser()):
            with self.subTest(public=str(user)):
                self.assertEqual(self.host.role_for(self.table, user), ROLE_VIEWER)
        # A connected viewer is asked again: the same table instance sees the change.
        self.campaign.visibility = Visibility.PARTICIPANTS
        self.campaign.save()
        self.assertEqual(
            self.host.recheck_role(self.table, self.stranger, ROLE_VIEWER), ROLE_DENIED
        )

        # A campaign's plot copy has tables nobody plays at (design-DL §6).
        from apps.plots.models import Plot
        from apps.table_phasesix.tests.utils import make_table

        copy = Plot.objects.create(
            name="Plot copy",
            created_by=self.gm,
            campaign=self.campaign,
            cloned_from=self.master,
            world_extension_id=self.master.world_extension_id,
            epoch_extension_id=self.master.epoch_extension_id,
        )
        copy_table = make_table(copy, "Copy")
        for user in (self.gm, self.player, self.staff, AnonymousUser()):
            with self.subTest(copy=str(user)):
                self.assertEqual(self.host.role_for(copy_table, user), ROLE_DENIED)

    def test_master_tables_drop_players_combat_and_view_pull(self):
        campaign = self.host.table_capabilities(self.table)
        master = self.host.table_capabilities(self.master_table)
        self.assertTrue(MASTER_DROPS <= campaign)
        self.assertFalse(MASTER_DROPS & master)
        # Only a campaign keeps a roll log (rolls).
        self.assertEqual(campaign - master, MASTER_DROPS | {"rolls"})

    def test_members_are_the_gm_and_the_players(self):
        members = self.host.members(self.table)
        self.assertEqual(
            [(m.user_id, m.name, m.role) for m in members],
            [
                (self.gm.pk, "table-gm", ROLE_GM),
                (self.player.pk, "table-player (Player character)", ROLE_PLAYER),
            ],
        )
        self.assertEqual(self.host.gm_user_ids(self.table), [self.gm.pk])
        self.assertEqual(self.host.members(self.master_table), [])

    def test_the_page_config_leads_back_and_names_the_sheets(self):
        self.client.force_login(self.player)
        config = page_config(
            self.client.get(reverse("table:detail", kwargs={"pk": self.table.pk}))
        )
        identity, host = config["identity"], config["host"]
        self.assertEqual(config["host_id"], "phasesix")
        self.assertEqual(identity["backUrl"], self.campaign.get_absolute_url())
        self.assertEqual(
            [actor["id"] for actor in identity["myActors"]], [self.character.pk]
        )
        self.assertNotIn("locked", identity["me"])
        self.assertEqual(host["theme"], {"skin": SKIN})
        self.assertEqual(host["sheets"]["character"], "/table/character/{id}/")
        self.assertEqual(host["sheets"]["foe"], "/table/foe/{id}/")

        # A master plot's staff edit its table on the curators desk (test_pages).
        self.client.force_login(self.staff)
        config = page_config(
            self.client.get(
                reverse(
                    "curators_desk:master_table",
                    kwargs={"pk": self.master.pk, "table_pk": self.master_table.pk},
                )
            )
        )
        self.assertIs(config["identity"]["me"]["locked"], True)
        self.assertEqual(config["identity"]["myActors"], [])

        # A viewer of a public campaign gets neither characters nor sheets.
        self.campaign.visibility = self.campaign.Visibility.PUBLIC
        self.campaign.save()
        self.client.force_login(self.stranger)
        config = page_config(
            self.client.get(reverse("table:detail", kwargs={"pk": self.table.pk}))
        )
        self.assertEqual(config["identity"]["myActors"], [])
        self.assertNotIn("sheets", config["host"])
        self.assertEqual(config["host"]["theme"], {"skin": SKIN})

    @override_settings(ALLOWED_HOSTS=["testserver", ".example.org"])
    def test_the_skin_follows_the_brand_of_the_domain(self):
        from apps.rules.models import Extension
        from apps.worlds.models import World

        self.client.force_login(self.player)
        url = reverse("table:detail", kwargs={"pk": self.table.pk})
        for brand in ("phasesix", "nexus", "tirakan", "sternlos"):
            host = f"{brand}.example.org"
            World.objects.create(
                name_de=brand,
                brand_name_de=brand,
                slug=f"{brand}-world",
                extension=Extension.objects.create(
                    name_de=brand, identifier=f"{brand}-world", type="w"
                ),
                dns_domain_name=host,
                brand_logo=f"brand_logos/{brand}.png",
                scss_file=f"theme/{brand}.scss",
            )
            with self.subTest(brand=brand):
                config = page_config(self.client.get(url, headers={"host": host}))
                self.assertEqual(
                    config["host"]["theme"], {"skin": f"skin-phasesix:{brand}"}
                )
        # No world for the domain: PhaseSix's own look.
        config = page_config(self.client.get(url))
        self.assertEqual(config["host"]["theme"], {"skin": SKIN})

    def test_a_deleted_campaign_or_plot_takes_its_game_tables_and_objects(self):
        from apps.campaigns.deletion import delete_campaign
        from apps.campaigns.models import Campaign
        from apps.table_phasesix.tests.utils import (
            Table,
            TableObject,
            make_table,
            make_token,
        )

        Game = bridge.table_model()._meta.get_field("game").related_model
        token = make_token(self.table, "Hero", character=self.character)
        games = {
            "campaign": self.table.game_id,
            "master": self.master_table.game_id,
        }
        # A bulk delete of a campaign's tables keeps its game for the next table.
        bridge.tables_of(self.campaign).delete()
        self.assertFalse(TableObject.objects.filter(pk=token.pk).exists())
        self.assertEqual(make_table(self.campaign).game_id, games["campaign"])

        delete_campaign(self.campaign)
        self.master.delete_with_content()
        other = Campaign.objects.create(
            name="Other",
            created_by=self.gm,
            world_extension_id=self.campaign.world_extension_id,
            epoch_extension_id=self.campaign.epoch_extension_id,
            currency_map_id=self.campaign.currency_map_id,
        )
        games["bulk"] = make_table(other).game_id
        Campaign.objects.filter(pk=other.pk).delete()
        for scope, game_id in games.items():
            with self.subTest(scope=scope):
                self.assertFalse(Game.objects.filter(pk=game_id).exists())
                self.assertFalse(Table.objects.filter(game_id=game_id).exists())

    def test_the_host_urls_take_no_name_of_taflors(self):
        from taflor_server import urls as taflor_urls

        from apps.table_phasesix.urls import host_urlpatterns

        host = {pattern.name for pattern in host_urlpatterns}
        taflor = {pattern.name for pattern in taflor_urls.urlpatterns}
        self.assertFalse(host & taflor)

    def test_extend_object_merges_the_parts_that_exist(self):
        from unittest.mock import patch

        token = self.table.tableobject_set.model(table=self.table, kind="token")
        parts = (
            "apps.table_phasesix.tests.test_host.foe_part",
            "apps.table_phasesix.tests.test_host.item_part",
            "apps.table_phasesix.providers.not_written_yet.extend_object",
        )
        with patch("apps.table_phasesix.host.EXTENDERS", parts):
            self.assertEqual(
                self.host.extend_object(token, for_gm=True),
                {"foe": {"tier": 2}, "plot_item": {"name": "Letter"}},
            )
            self.assertEqual(
                self.host.extend_object(token, for_gm=False), {"foe": {"tier": 2}}
            )

    def test_a_campaigns_tables_and_newest_table(self):
        self.assertEqual(list(bridge.tables_of(self.campaign)), [self.table])
        self.assertEqual(bridge.newest_table(self.master), self.master_table)
        self.assertEqual(bridge.game_for(self.campaign), self.table.game)
        self.assertTrue(bridge.scope_of(self.master_table).is_master)


def foe_part(obj, for_gm):
    return {"foe": {"tier": 2}}


def item_part(obj, for_gm):
    return {"plot_item": {"name": "Letter"}} if for_gm else {}
