"""``PhaseSixHost``: roles, capabilities and the table page's config."""

import json
import re

from django.contrib.auth.models import AnonymousUser, User
from django.contrib.staticfiles import finders
from django.db import connection
from django.templatetags.static import static
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation
from taflor_protocol import validator
from taflor_server.host import ROLE_DENIED, ROLE_GM, ROLE_PLAYER, ROLE_VIEWER
from taflor_server.views import host_empty_hints

from apps.table_phasesix import bridge
from apps.table_phasesix.host import MASTER_DROPS, PhaseSixHost, master_plot_url
from apps.table_phasesix.tests.utils import create_table_world
from apps.worlds.models import World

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

    def test_the_skin_the_gm_chose_for_the_game_beats_the_brand(self):
        from taflor_server.models import Game

        game = self.table.game
        game.settings = {**(game.settings or {}), Game.SKIN_KEY: "skin-phasesix:nexus"}
        game.save()
        self.client.force_login(self.player)
        config = page_config(
            self.client.get(reverse("table:detail", kwargs={"pk": self.table.pk}))
        )
        self.assertEqual(config["host"]["theme"], {"skin": "skin-phasesix:nexus"})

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


class ManagePagesTests(TestCase):
    """Taflor's management pages under ``/table/manage/``: superusers see every screen, a
    GM the screens of the games they lead (``led_game_ids``), with the way back to the
    campaign or master plot (``game_url``)."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth.models import User

        from apps.plots.models import Plot
        from apps.table_phasesix.tests.utils import make_table

        create_table_world(cls)
        cls.admin = User.objects.create_superuser("table-admin")
        cls.copy = Plot.objects.create(
            name="Plot copy",
            created_by=cls.gm,
            campaign=cls.campaign,
            cloned_from=cls.master,
            world_extension_id=cls.master.world_extension_id,
            epoch_extension_id=cls.master.epoch_extension_id,
        )
        cls.copy_table = make_table(cls.copy, "Copy")

    def setUp(self):
        self.host = PhaseSixHost()

    def screen(self, table):
        return reverse("manage:game", args=[table.game.key])

    def test_a_gm_leads_the_games_whose_tables_make_them_gm(self):
        for user, games in (
            (self.gm, [self.table.game_id]),
            (self.staff, [self.master_table.game_id]),
            (self.player, []),
            (self.stranger, []),
            (AnonymousUser(), []),
        ):
            with self.subTest(user=str(user)):
                self.assertEqual(self.host.led_game_ids(user), games)

    def test_the_way_back_is_the_campaign_or_the_master_plot(self):
        self.assertEqual(
            self.host.game_url(None, self.table.game),
            self.campaign.get_absolute_url(),
        )
        self.assertEqual(
            self.host.game_url(None, self.master_table.game),
            reverse("curators_desk:master_plot", kwargs={"pk": self.master.pk}),
        )
        self.assertIsNone(self.host.game_url(None, self.copy_table.game))

    def test_superusers_and_the_games_gm_open_its_screens(self):
        self.assertEqual(
            self.screen(self.table), f"/table/manage/games/g/{self.table.game.key}/"
        )
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("manage:index")).status_code, 302)
        for name in ("dashboard", "games", "audit"):
            with self.subTest(admin=name):
                response = self.client.get(reverse(f"manage:{name}"))
                self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(self.screen(self.copy_table)).status_code, 200)

        self.client.force_login(self.gm)
        response = self.client.get(self.screen(self.table))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'href="{self.campaign.get_absolute_url()}"')
        self.assertEqual(self.client.get(reverse("manage:games")).status_code, 200)
        for table in (self.master_table, self.copy_table):
            with self.subTest(gm_of_another=table.name):
                self.assertEqual(self.client.get(self.screen(table)).status_code, 404)
        self.assertEqual(self.client.get(reverse("manage:dashboard")).status_code, 403)

        self.client.force_login(self.staff)
        self.assertEqual(
            self.client.get(self.screen(self.master_table)).status_code, 200
        )

        for user in (self.player, self.stranger):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(
                    self.client.get(self.screen(self.table)).status_code, 403
                )
        self.client.logout()
        self.assertEqual(self.client.get(self.screen(self.table)).status_code, 302)

    def test_the_shipped_plugins_stay_on_in_every_game(self):
        from taflor_server.models import Game

        shipped = ("phasesix", "skin-phasesix", "dystopia-pack", "kanuba")

        def switch(action, plugin):
            return (
                f'<input type="hidden" name="action" value="{action}"><input '
                f'type="hidden" name="plugin" value="{plugin}">'
            )

        self.client.force_login(self.gm)
        response = self.client.get(self.screen(self.table))
        for plugin in shipped:
            with self.subTest(plugin=plugin):
                self.assertNotContains(response, switch("disable", plugin))
                self.assertNotContains(response, switch("enable", plugin))
        self.assertContains(response, switch("disable", "standard"))

        # A screen that doesn't offer it refuses it as well, to a superuser too.
        plugin_url = reverse("manage:game_plugin", args=[self.table.game.key])
        for user in (self.admin, self.gm):
            self.client.force_login(user)
            for plugin in shipped:
                with self.subTest(user=user.username, plugin=plugin):
                    response = self.client.post(
                        plugin_url, {"action": "disable", "plugin": plugin}
                    )
                    self.assertEqual(response.status_code, 409)

        # A game that switched them off before keeps them on.
        game = Game.objects.get(pk=self.table.game_id)
        game.settings = {
            **(game.settings or {}),
            "plugins": {"off": list(shipped), "pins": {}},
        }
        game.save()
        config = page_config(
            self.client.get(reverse("table:detail", kwargs={"pk": self.table.pk}))
        )
        ids = {entry["id"] for entry in config["plugins"]}
        self.assertLessEqual(set(shipped), ids)

    def test_the_gms_table_page_links_the_games_screen(self):
        url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)
        config = page_config(self.client.get(url))
        self.assertEqual(config["host"]["manage"], {"url": self.screen(self.table)})
        self.client.force_login(self.player)
        self.assertNotIn("manage", page_config(self.client.get(url))["host"])


class DisplayNameTests(TestCase):
    """``display_name`` (Taflor 1.1.0): at a table, the name ``members`` gives."""

    @classmethod
    def setUpTestData(cls):
        from apps.characters.models import Character

        create_table_world(cls)
        cls.second = User.objects.create_user("table-second")
        for name in ("Bea", "Ann"):
            Character.objects.create(
                name=name,
                created_by=cls.second,
                campaign=cls.campaign,
                lineage=cls.character.lineage,
                pronoun=cls.character.pronoun,
                currency_map=cls.character.currency_map,
            )

    def setUp(self):
        self.host = PhaseSixHost()

    def fresh_table(self, table=None):
        """A table instance of its own, without the memos of another."""
        return type(self.table).objects.get(pk=(table or self.table).pk)

    def test_players_are_named_with_their_characters(self):
        table = self.fresh_table()
        for user, name in (
            (self.player, "table-player (Player character)"),
            (self.second, "table-second (Ann, Bea)"),
            (self.gm, "table-gm"),
            (self.stranger, "table-stranger"),
        ):
            with self.subTest(user=user.username):
                self.assertEqual(self.host.display_name(user, table), name)
                self.assertEqual(self.host.display_name(user), user.username)
        master = self.fresh_table(self.master_table)
        self.assertEqual(self.host.display_name(self.staff, master), "table-staff")

    def queries(self, users):
        """The queries of naming ``users`` at a fresh instance of the table."""
        table = self.fresh_table()
        with CaptureQueriesContext(connection) as queries:
            for user in users:
                self.host.display_name(user, table)
        return len(queries)

    def test_the_names_cost_the_same_queries_for_one_member_or_many(self):
        one = self.queries([self.player])
        self.assertGreater(one, 0)
        many = (self.player, self.second, self.gm, self.stranger) * 3
        self.assertEqual(self.queries(many), one)


class EmptyHintsTests(TestCase):
    """``empty_hints`` (Taflor 1.1.0): the GM's empty pickers say where things come
    from and link the GM's pages. Players never open a picker and get none."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        self.host = PhaseSixHost()

    def hints(self, user, table=None, role=ROLE_GM):
        request = RequestFactory().get("/")
        request.user = user
        with translation.override("en"):
            # Taflor's own check of the hints' shape.
            return host_empty_hints(self.host, request, table or self.table, role)

    @staticmethod
    def links(hint):
        return [(link["url"], link["label"]) for link in hint.get("links", [])]

    def test_only_the_gm_gets_hints(self):
        for role in (ROLE_PLAYER, ROLE_VIEWER):
            with self.subTest(role=role):
                self.assertEqual(self.hints(self.player, role=role), {})

    def test_a_campaign_table_leads_the_gm_to_the_campaign(self):
        hints = self.hints(self.gm)
        campaign = [(self.campaign.get_absolute_url(), "Campaign")]
        self.assertIn("player characters", hints["tokens"]["text"])
        self.assertEqual(self.links(hints["tokens"]), campaign)
        self.assertEqual(self.links(hints["tokenKinds"]["character"]), campaign)
        adventure = hints["libraries"]["adventure"]
        self.assertEqual(adventure["text"], "This campaign has no plot yet.")
        self.assertEqual(self.links(adventure), campaign)
        plot = self.campaign.get_or_create_plot()
        adventure = self.hints(self.gm)["libraries"]["adventure"]
        self.assertIn("no scenes", adventure["text"])
        self.assertEqual(self.links(adventure), [(plot.get_editor_url(), "Plot")])

    def test_a_master_table_leads_its_gm_to_the_master_plot(self):
        hints = self.hints(self.staff, self.master_table)
        master = [(master_plot_url(self.master), "Master plot")]
        self.assertIn("predefined characters", hints["tokens"]["text"])
        for hint in (
            hints["tokens"],
            hints["tokenKinds"]["character"],
            hints["libraries"]["adventure"],
        ):
            with self.subTest(hint=hint["text"]):
                self.assertEqual(self.links(hint), master)

    def test_the_world_wiki_is_linked_for_whoever_may_edit_the_world(self):
        self.assertEqual(
            self.hints(self.gm)["libraries"]["world"],
            {"text": "There is no world wiki for this table."},
        )
        world = World.objects.create(
            name_en="Tirakan",
            slug="tirakan",
            extension=self.campaign.world_extension,
            created_by=self.gm,
        )
        hint = self.hints(self.gm)["libraries"]["world"]
        self.assertIn("Tirakan", hint["text"])
        self.assertEqual(self.links(hint), [(world.get_absolute_url(), "Tirakan")])
        World.objects.filter(pk=world.pk).update(created_by=self.staff)
        self.assertNotIn("links", self.hints(self.gm)["libraries"]["world"])

    def test_the_props_admin_is_linked_for_staff(self):
        self.assertNotIn("links", self.hints(self.gm)["props"])
        props = self.hints(self.staff, self.master_table)["props"]
        self.assertEqual(
            self.links(props),
            [(reverse("admin:table_tableprop_changelist"), "3D objects")],
        )

    def test_the_gms_page_carries_the_hints_and_the_players_none(self):
        url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)
        self.assertIn("tokens", page_config(self.client.get(url))["host"]["hints"])
        self.client.force_login(self.player)
        self.assertNotIn("hints", page_config(self.client.get(url))["host"])
