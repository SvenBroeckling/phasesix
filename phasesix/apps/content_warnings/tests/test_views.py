import uuid

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.campaigns.access import INVITES_SESSION_KEY
from apps.campaigns.models import Campaign
from apps.content_warnings import lists
from apps.content_warnings.limits import LINE, VEIL, combined_limits, own_limits
from apps.content_warnings.lists import (
    add_campaign_warning,
    campaign_warnings,
    get_or_add_topic,
    target_value,
)
from apps.content_warnings.tests.utils import ContentWarningFixtures
from apps.worlds.models import World

HTMX = {"HX-Request": "true"}


def names(campaign):
    return [str(entry.name) for entry in campaign_warnings(campaign)]


class CampaignWidgetTests(ContentWarningFixtures, TestCase):
    """The campaign widget's endpoints: who gets which part, who may change
    what, and that nobody's marks reach anybody else."""

    @classmethod
    def setUpTestData(cls):
        cls.create_fixtures()
        cls.staff = User.objects.create_user("cw-staff", is_staff=True)
        cls.former_player = User.objects.create_user("cw-former")
        cls.create_character(cls.former_player).delete()
        add_campaign_warning(cls.campaign, cls.krakens)

    def url(self, name, campaign=None):
        campaign = campaign or self.campaign
        return reverse(f"content_warnings:{name}", kwargs={"pk": campaign.pk})

    def as_user(self, user):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)

    def widget(self, user, query=""):
        self.as_user(user)
        return self.client.get(self.url("campaign") + query, headers=HTMX)

    def post(self, user, name, data=None, campaign=None):
        self.as_user(user)
        return self.client.post(self.url(name, campaign), data or {}, headers=HTMX)

    def test_each_role_gets_only_its_part_of_the_widget(self):
        # role: (may_edit, may_mark)
        roles = {
            "game master": (self.game_master, True, True),
            "player": (self.player, False, True),
            "former player": (self.former_player, False, False),
            "visitor of a public campaign": (self.outsider, False, False),
            "staff who takes no part": (self.staff, False, False),
            "anonymous": (None, False, False),
        }
        for role, (user, may_edit, may_mark) in roles.items():
            with self.subTest(role):
                context = self.widget(user).context
                self.assertEqual(
                    [topic.target for topic in context["warnings"]], [self.krakens]
                )
                self.assertEqual(context["may_edit"], may_edit)
                self.assertEqual(context["may_mark"], may_mark)
                self.assertEqual("add_groups" in context, may_edit)
                for key in ("mark_groups", "lines", "veils"):
                    self.assertEqual(key in context, may_mark)

        # The player preview shows the game master what a player sees.
        context = self.widget(self.game_master, "?as_player=1").context
        self.assertFalse(context["may_edit"])
        self.assertTrue(context["may_mark"])
        self.assertEqual(context["preview_query"], "?as_player=1")
        # The flag widens nothing for anybody else.
        self.assertFalse(self.widget(self.player, "?as_player=1").context["as_player"])

        # A participants-only campaign: invite holders see the labels only,
        # others nothing.
        Campaign.objects.filter(pk=self.campaign.pk).update(
            visibility=Campaign.Visibility.PARTICIPANTS
        )
        self.campaign.refresh_from_db()
        self.assertEqual(self.widget(self.outsider).status_code, 403)
        self.assertEqual(self.widget(None).status_code, 403)
        session = self.client.session
        session[INVITES_SESSION_KEY] = {
            str(self.campaign.pk): self.campaign.campaign_hash
        }
        session.save()
        context = self.client.get(self.url("campaign"), headers=HTMX).context
        self.assertEqual(len(context["warnings"]), 1)
        self.assertFalse(context["may_mark"])
        response = self.client.post(
            self.url("set_limit"),
            {"value": target_value(self.krakens), "level": LINE},
            headers=HTMX,
        )
        self.assertEqual(response.status_code, 403)

    def test_nobody_gets_another_users_marks_or_a_count(self):
        self.post(
            self.player,
            "set_limit",
            {"value": target_value(self.krakens), "level": LINE},
        )
        self.post(
            self.other_player,
            "set_limit",
            {"value": target_value(self.krakens), "level": VEIL},
        )
        response = self.post(self.player, "add_limit", {"name": "Moths", "level": VEIL})
        moths = get_or_add_topic(self.campaign, "Moths")

        for user in (self.other_player, self.game_master):
            with self.subTest(user=user.username):
                context = self.widget(user).context
                levels = {
                    topic.value: topic.level
                    for group in context["mark_groups"]
                    for topic in group.topics
                }
                # Only the viewer's own mark, not the player's.
                expected = VEIL if user == self.other_player else None
                self.assertEqual(levels[target_value(self.krakens)], expected)
                self.assertIsNone(levels[target_value(moths)])
                # The combined list: a line beats a veil, no names, no counts.
                self.assertEqual(
                    [entry.target for entry in context["lines"]], [self.krakens]
                )
                self.assertEqual([entry.target for entry in context["veils"]], [moths])
                self.assertNotIn(
                    self.player.username, self.widget(user).content.decode()
                )
        # The player gets their own marks back.
        levels = {
            topic.value: topic.level
            for group in response.context["mark_groups"]
            for topic in group.topics
        }
        self.assertEqual(levels[target_value(self.krakens)], LINE)
        self.assertEqual(levels[target_value(moths)], VEIL)

    def test_only_the_game_master_edits_and_only_participants_mark(self):
        value = {"value": target_value(self.glass_eyes)}
        game_master_endpoints = {
            "add_warning": value,
            "add_warning_topic": {"name": "Moths"},
            "remove_warning": value,
            "move_warning": {**value, "direction": "up"},
            "order_warnings": value,
        }
        mark_endpoints = {
            "set_limit": {**value, "level": LINE},
            "add_limit": {"name": "Moths", "level": LINE},
        }
        allowed = {
            self.game_master: set(game_master_endpoints) | set(mark_endpoints),
            self.player: set(mark_endpoints),
            self.former_player: set(),
            self.outsider: set(),
            self.staff: set(),
            None: set(),
        }
        for user, may in allowed.items():
            for name, data in (game_master_endpoints | mark_endpoints).items():
                with self.subTest(user=user and user.username, endpoint=name):
                    response = self.post(user, name, data)
                    self.assertEqual(response.status_code, 200 if name in may else 403)
        self.assertEqual(self.widget(self.game_master).status_code, 200)
        # The GET-only widget takes no POST, the actions no GET.
        self.assertEqual(self.post(self.game_master, "campaign").status_code, 405)
        self.as_user(self.game_master)
        self.assertEqual(self.client.get(self.url("set_limit")).status_code, 405)

    def test_malformed_unknown_and_foreign_values_are_refused_alike(self):
        other = self.create_campaign("Other campaign")
        foreign = get_or_add_topic(other, "Foreign topic")
        own = get_or_add_topic(self.campaign, "Moths")
        lists.add_campaign_warning(self.campaign, own)
        bad_values = {
            "malformed": "warning:many",
            "nothing": "",
            "unknown warning": "warning:999999999",
            "unknown topic": f"topic:{uuid.uuid4()}",
            "another campaign's topic": target_value(foreign),
        }
        for label, value in bad_values.items():
            for name, user, extra in (
                ("set_limit", self.player, {"level": LINE}),
                ("remove_warning", self.game_master, {}),
                ("rename_topic", self.game_master, {"name": "Butterflies"}),
            ):
                with self.subTest(label, endpoint=name):
                    response = self.post(user, name, {"value": value, **extra})
                    self.assertEqual(response.status_code, 400)
        # The other campaign's topic is untouched, a catalogue topic cannot be
        # renamed or deleted here, and levels and directions are checked.
        foreign.refresh_from_db()
        self.assertEqual(foreign.name, "Foreign topic")
        krakens = {"value": target_value(self.krakens)}
        for name, user, data in (
            ("rename_topic", self.game_master, {**krakens, "name": "Squid"}),
            ("remove_topic", self.game_master, krakens),
            ("set_limit", self.player, {**krakens, "level": "maybe"}),
            ("add_limit", self.player, {"name": "Moths", "level": ""}),
            ("move_warning", self.game_master, {**krakens, "direction": "left"}),
        ):
            with self.subTest(name, data=data):
                self.assertEqual(self.post(user, name, data).status_code, 400)
        self.assertEqual(own_limits(self.campaign, self.player).warnings, {})

    def test_game_master_orders_and_extends_the_content_warnings(self):
        gm = self.game_master
        self.post(gm, "add_warning", {"value": target_value(self.time_loops)})
        # A catalogue name in either language finds the catalogue topic.
        self.post(gm, "add_warning_topic", {"name": "glasaugen"})
        response = self.post(gm, "add_warning_topic", {"name": "  Moths   at night "})
        self.assertEqual(
            names(self.campaign),
            ["Tiefseekraken", "Zeitschleifen", "Glasaugen", "Moths at night"],
        )
        self.assertEqual(response.context["opened"], "editor")
        moths = response.context["own_topics"][0]
        self.assertEqual(moths.name, "Moths at night")

        self.post(gm, "move_warning", {"value": moths.value, "direction": "up"})
        self.post(
            gm,
            "move_warning",
            {"value": target_value(self.krakens), "direction": "up"},
        )
        self.assertEqual(
            names(self.campaign),
            ["Tiefseekraken", "Zeitschleifen", "Moths at night", "Glasaugen"],
        )
        # A drag and drop order: the given ones first; it adds and drops nothing.
        self.post(
            gm,
            "order_warnings",
            {"value": [target_value(self.glass_eyes), moths.value]},
        )
        self.assertEqual(
            names(self.campaign),
            ["Glasaugen", "Moths at night", "Tiefseekraken", "Zeitschleifen"],
        )

        # Rejected input comes back with its message and the typed text.
        response = self.post(gm, "add_warning_topic", {"name": "   "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["warning_topic_error"][1], "   ")
        response = self.post(
            gm, "rename_topic", {"value": moths.value, "name": "Zeitschleifen"}
        )
        renamed = response.context["own_topics"][0]
        self.assertTrue(renamed.error)
        self.assertEqual(renamed.typed, "Zeitschleifen")

        # Renaming keeps the marks; taking it off the list keeps them too;
        # deleting the topic takes them along.
        self.post(self.player, "set_limit", {"value": moths.value, "level": VEIL})
        self.post(gm, "rename_topic", {"value": moths.value, "name": "Moths"})
        self.post(gm, "remove_warning", {"value": moths.value})
        self.assertEqual(
            names(self.campaign), ["Glasaugen", "Tiefseekraken", "Zeitschleifen"]
        )
        self.assertEqual(
            [str(entry.name) for entry in combined_limits(self.campaign, gm)],
            ["Moths"],
        )
        self.post(gm, "remove_topic", {"value": moths.value})
        self.assertEqual(combined_limits(self.campaign, gm), [])

        # Without htmx, the browser goes back to the campaign page.
        self.as_user(gm)
        response = self.client.post(
            self.url("remove_warning"), {"value": target_value(self.krakens)}
        )
        self.assertRedirects(
            response,
            f"{self.campaign.get_absolute_url()}#content-warnings-{self.campaign.pk}",
            fetch_redirect_response=False,
        )

    def test_participants_mark_change_and_clear_lines_and_veils(self):
        krakens = target_value(self.krakens)
        self.post(self.player, "set_limit", {"value": krakens, "level": LINE})
        response = self.post(
            self.player, "set_limit", {"value": krakens, "level": VEIL}
        )
        self.assertEqual(
            own_limits(self.campaign, self.player).warnings, {self.krakens.pk: VEIL}
        )
        self.assertEqual(response.context["opened"], "choice")
        self.post(self.player, "set_limit", {"value": krakens, "level": ""})
        self.assertFalse(own_limits(self.campaign, self.player))

        # An own topic with a level; a catalogue name finds the catalogue topic.
        self.post(self.player, "add_limit", {"name": "Zeitschleifen", "level": LINE})
        self.post(self.game_master, "add_limit", {"name": "Moths", "level": VEIL})
        self.assertEqual(
            [
                (str(entry.name), entry.level)
                for entry in combined_limits(self.campaign, self.player)
            ],
            [("Zeitschleifen", LINE), ("Moths", VEIL)],
        )
        response = self.post(self.player, "add_limit", {"name": "", "level": LINE})
        self.assertTrue(response.context["limit_topic_error"][0])
        # A group with the viewer's marks stays unfolded.
        groups = {group.key: group for group in response.context["mark_groups"]}
        self.assertTrue(groups["category-test-oddities"].is_open)
        self.assertFalse(groups["category-test-fears"].is_open)


class ContentWarningLabelsTests(ContentWarningFixtures, TestCase):
    """The lists of master plots show three labels and a count, at one query
    for all cards."""

    @classmethod
    def setUpTestData(cls):
        cls.create_fixtures()
        cls.world_page = World.objects.create(
            is_core=True,
            name_de="Warnwelt",
            brand_name_de="Warnwelt",
            slug="warnwelt",
            extension=cls.world,
        )

    def add_master(self, number):
        plot = self.create_plot(f"Master {number}")
        lists.set_plot_warnings(
            plot, [self.time_loops, self.krakens, self.glass_eyes, self.krakens]
        )
        return plot

    def queries(self, url, user=None):
        self.client.logout()
        if user:
            self.client.force_login(user)
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(url, headers=HTMX)
        self.assertEqual(response.status_code, 200)
        return response, [
            query["sql"]
            for query in captured.captured_queries
            if "content_warnings_" in query["sql"]
        ]

    def test_list_cards_show_three_labels_at_one_query(self):
        masters = [self.add_master(number) for number in range(3)]
        lists.set_plot_warnings(
            masters[0],
            [self.time_loops, self.krakens, self.glass_eyes, self.create_extra()],
        )
        pages = {
            "plot library": (reverse("plots:library"), None),
            "world chronicles": (self.world_page.get_absolute_url(), None),
            "plot chooser": (
                reverse(
                    "campaigns:xhr_campaign_fragment",
                    kwargs={"pk": self.campaign.pk, "fragment_template": "dramaturgy"},
                ),
                self.game_master,
            ),
            "new campaign": (reverse("campaigns:create"), self.game_master),
        }
        for page, (url, user) in pages.items():
            with self.subTest(page):
                response, queries = self.queries(url, user)
                plot_queries = [
                    sql
                    for sql in queries
                    if "content_warnings_plotcontentwarning" in sql
                ]
                self.assertEqual(len(plot_queries), 1, plot_queries)
                content = response.content.decode()
                self.assertIn('data-content-warning-more="1"', content)
        # Detail pages show all of a master's warnings in its order.
        response = self.client.get(
            reverse("plots:library_plot", kwargs={"pk": masters[1].pk})
        )
        self.assertEqual(
            [str(entry.name) for entry in response.context["content_warnings"]],
            ["Zeitschleifen", "Tiefseekraken", "Glasaugen"],
        )

    def create_extra(self):
        return self.warning("test-extra", "Testextra", "Test extra", self.real, 5)
