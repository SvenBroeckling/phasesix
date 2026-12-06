"""``PhaseSixHost``: roles, capabilities and the table page's config."""

import json
from unittest import skip

from django.contrib.auth.models import AnonymousUser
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

        self.client.force_login(self.staff)
        config = page_config(
            self.client.get(
                reverse("table:detail", kwargs={"pk": self.master_table.pk})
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


class NotPortedTests(TestCase):
    """What the retired ``apps.table`` did and the host does not do yet, one test per
    area; each names its TODO marker."""

    @skip("TODO(SW-tokens): the token source provider and meta.phasesix")
    def test_token_sources(self):
        """Picker kinds and filters, resolve (footprints, mirrored keys, owners), private
        portraits, pet health write-back, data-key policies, plot item and foe meta."""

    @skip("TODO(SW-library): the adventure and world libraries")
    def test_libraries(self):
        """Plot elements and scene foes, keep as handout or location, wiki pages."""

    @skip("TODO(SW-defaults): table_created seeds the default layout")
    def test_default_layout(self):
        """A new campaign table gets the default layout."""

    @skip("TODO(SW-pages): sandbox, table list, open/create, master table, preview")
    def test_host_pages(self):
        """The pages around the table page answer 501 until they are ported."""

    @skip("TODO(SW-panels): character, foe, pet and vehicle panels and their actions")
    def test_panels(self):
        """The sheet URLs of the page config answer 501 until the panels are ported."""

    @skip("TODO(SW-signals): signals and sync_character_tokens over api.sync_source")
    def test_source_sync(self):
        """Characters, pets, vehicles and foes keep their tokens in step; deleting one
        calls api.source_removed."""

    @skip("TODO(SW-mcp): the virtual tables as MCP documents on the Taflor docs layer")
    def test_mcp_table_documents(self):
        """/tables/..., the table prompt, table_upload_url and the "Virtual tables"
        lines of campaign and plot documents. The retired modules to recover from main
        9736df88 (before SW2): apps/knowledge/kinds/tables.py, table_creators.py,
        table_files.py, table_notes.py, table_placement.py, table_source_creators.py,
        table_sources.py and their tests apps/knowledge/tests/test_tables.py,
        test_table_files.py, test_table_source_creators.py, test_table_writes.py."""
