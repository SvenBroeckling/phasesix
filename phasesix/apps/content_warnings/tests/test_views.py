import re
import uuid
from unittest import mock

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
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


def ids(response):
    """The ids of the parts a response swaps, the out of band ones marked."""
    html = response.content.decode()
    return re.findall(r'<\w+[^>]*\sid="([^"]+)"[^>]*hx-swap-oob', html)


def focused(response):
    """The id of the control a response gives the focus (``autofocus``)."""
    found = re.findall(
        r'<[^<>]*\sid="([^"]+)"[^<>]*\sautofocus', response.content.decode()
    )
    return found[0] if len(found) == 1 else found


class CampaignWidgetTests(ContentWarningFixtures, TestCase):
    """The campaign widget's endpoints: who gets which part, who may change
    or load what, that nobody's marks reach anybody else, and that a change
    answers with the parts it changed."""

    @classmethod
    def setUpTestData(cls):
        cls.create_fixtures()
        cls.staff = User.objects.create_user("cw-staff", is_staff=True)
        cls.former_player = User.objects.create_user("cw-former")
        cls.create_character(cls.former_player).delete()
        add_campaign_warning(cls.campaign, cls.krakens)
        # A common topic, so the widget offers the common group.
        cls.spiders = cls.warning("test-spiders", "Spinnen", "Spiders", cls.real, 3)
        cls.spiders.is_common = True
        cls.spiders.save()

    def url(self, name, campaign=None, **kwargs):
        campaign = campaign or self.campaign
        return reverse(f"content_warnings:{name}", kwargs={"pk": campaign.pk, **kwargs})

    def as_user(self, user):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)

    def widget(self, user, query=""):
        self.as_user(user)
        return self.client.get(self.url("campaign") + query, headers=HTMX)

    def group(self, user, key):
        self.as_user(user)
        return self.client.get(self.url("limit_group", key=key), headers=HTMX)

    def levels(self, user, key):
        """``{value: level}`` of the rows ``user`` gets in group ``key``."""
        group = self.group(user, key).context["group"]
        return {topic.value: topic.level for topic in group.topics}

    def post(self, user, name, data=None, campaign=None):
        self.as_user(user)
        return self.client.post(self.url(name, campaign), data or {}, headers=HTMX)

    def test_each_role_gets_only_its_part_of_the_widget(self):
        # role: (user, may_edit, may_mark)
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
                response = self.widget(user)
                context = response.context
                widget = context["widget"]
                self.assertEqual(
                    [topic.target for topic in widget.warnings], [self.krakens]
                )
                self.assertEqual(context["may_edit"], may_edit)
                self.assertEqual(context["may_mark"], may_mark)
                html = response.content.decode()
                self.assertEqual("data-content-warnings-editor" in html, may_edit)
                self.assertEqual("data-lines-and-veils-choice" in html, may_mark)
                # The catalogues load on demand, for their users only.
                status = self.group(user, "common").status_code
                self.assertEqual(status, 200 if may_mark else 403)
                for name in ("warning_catalogue", "warning_editor"):
                    self.as_user(user)
                    status = self.client.get(self.url(name)).status_code
                    self.assertEqual(status, 200 if may_edit else 403)

        # Whether the player takes part is asked once per render.
        self.as_user(self.player)
        with CaptureQueriesContext(connection) as captured:
            self.client.get(self.url("campaign"), headers=HTMX)
        participation = [
            query["sql"]
            for query in captured.captured_queries
            if query["sql"].startswith('SELECT 1 AS "a" FROM "characters_character"')
        ]
        self.assertEqual(len(participation), 1, participation)

        # The page holds no catalogue: the groups are placeholders, the
        # campaign's warnings and the common topics first, then the
        # categories in catalogue order.
        response = self.widget(self.player)
        keys = [group.key for group in response.context["widget"].mark_groups]
        self.assertEqual(keys[:3], ["campaign", "own", "common"])
        self.assertLess(
            keys.index("category-test-fears"), keys.index("category-test-oddities")
        )
        html = response.content.decode()
        self.assertNotIn("data-lines-and-veils-row", html)
        self.assertNotIn("<select", self.widget(self.game_master).content.decode())
        self.assertEqual(self.group(self.player, "nonsense").status_code, 404)
        self.assertEqual(self.group(self.player, "category-nonsense").status_code, 404)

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
        self.assertEqual(len(context["widget"].warnings), 1)
        self.assertFalse(context["may_mark"])
        response = self.client.post(
            self.url("set_limit"),
            {"value": target_value(self.krakens), "level": LINE},
            headers=HTMX,
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            self.client.get(self.url("limit_group", key="campaign")).status_code, 403
        )

    def test_nobody_gets_another_users_marks_or_a_count(self):
        krakens = target_value(self.krakens)
        self.post(self.player, "set_limit", {"value": krakens, "level": LINE})
        self.post(self.other_player, "set_limit", {"value": krakens, "level": VEIL})
        response = self.post(self.player, "add_limit", {"name": "Moths", "level": VEIL})
        moths = get_or_add_topic(self.campaign, "Moths")

        for user in (self.other_player, self.game_master):
            with self.subTest(user=user.username):
                # Only the viewer's own mark, not the player's.
                expected = VEIL if user == self.other_player else None
                self.assertEqual(self.levels(user, "campaign")[krakens], expected)
                self.assertIsNone(self.levels(user, "own")[target_value(moths)])
                widget = self.widget(user).context["widget"]
                self.assertEqual(
                    [topic.target for topic in widget.own_marks],
                    [self.krakens] if expected else [],
                )
                # The combined list: a line beats a veil, no names, no counts.
                self.assertEqual(
                    [entry.target for entry in widget.lines], [self.krakens]
                )
                self.assertEqual([entry.target for entry in widget.veils], [moths])
                for part in ("campaign", "own"):
                    html = self.group(user, part).content.decode()
                    self.assertNotIn(self.player.username, html)
                self.assertNotIn(
                    self.player.username, self.widget(user).content.decode()
                )
        # The player gets their own marks back.
        widget = response.context["widget"]
        self.assertEqual(
            {(topic.target, topic.level) for topic in widget.own_marks},
            {(self.krakens, LINE), (moths, VEIL)},
        )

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
            "set_limit": {**value, "level": LINE, "group": "category-test-fears"},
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
        # Renaming and deleting an own topic: the game master only.
        topic = {"value": target_value(get_or_add_topic(self.campaign, "Wasps"))}
        for user in allowed:
            if user == self.game_master:
                continue
            for name, data in (
                ("rename_topic", {**topic, "name": "Hornets"}),
                ("remove_topic", topic),
            ):
                with self.subTest(user=user and user.username, endpoint=name):
                    self.assertEqual(self.post(user, name, data).status_code, 403)
        self.assertEqual(self.widget(self.game_master).status_code, 200)
        # The GET-only views take no POST, the actions no GET.
        for name, kwargs in (
            ("campaign", {}),
            ("warning_catalogue", {}),
            ("warning_editor", {}),
            ("limit_group", {"key": "common"}),
        ):
            self.as_user(self.game_master)
            response = self.client.post(self.url(name, **kwargs), headers=HTMX)
            self.assertEqual(response.status_code, 405)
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
        response = self.post(
            gm,
            "add_warning",
            {"value": target_value(self.time_loops), "loaded": ["add-list"]},
        )
        # The catalogue comes back without the new warning; the labels and
        # the ordered list out of band, nothing of the lines and veils choice
        # that is not loaded.
        self.assertNotIn(
            target_value(self.time_loops),
            [
                topic.value
                for group in response.context["widget"].add_groups
                for topic in group.topics
            ],
        )
        self.assertEqual(
            ids(response),
            [
                f"cw-{self.campaign.pk}-current",
                f"cw-{self.campaign.pk}-editor-body",
                f"lv-{self.campaign.pk}-own-marks",
                f"lines-and-veils-combined-{self.campaign.pk}",
            ],
        )
        # A catalogue name in either language finds the catalogue topic.
        self.post(gm, "add_warning_topic", {"name": "glasaugen"})
        response = self.post(gm, "add_warning_topic", {"name": "  Moths   at night "})
        self.assertEqual(
            names(self.campaign),
            ["Tiefseekraken", "Zeitschleifen", "Glasaugen", "Moths at night"],
        )
        moths = response.context["widget"].own_topics[0]
        self.assertEqual(moths.name, "Moths at night")

        # Moving: the moved item keeps the focus on the same control, or on
        # the other one when the first is gone.
        response = self.post(
            gm,
            "move_warning",
            {"value": target_value(self.time_loops), "direction": "up"},
        )
        self.assertEqual(
            names(self.campaign),
            ["Zeitschleifen", "Tiefseekraken", "Glasaugen", "Moths at night"],
        )
        self.assertEqual(
            focused(response),
            f"cw-{self.campaign.pk}-down-warning-{self.time_loops.pk}",
        )
        self.post(gm, "move_warning", {"value": moths.value, "direction": "up"})
        # A drag and drop order: the given ones first; it adds and drops nothing.
        self.post(
            gm,
            "order_warnings",
            {"value": [target_value(self.glass_eyes), moths.value]},
        )
        self.assertEqual(
            names(self.campaign),
            ["Glasaugen", "Moths at night", "Zeitschleifen", "Tiefseekraken"],
        )

        # Rejected input comes back with its message and the typed text.
        response = self.post(gm, "add_warning_topic", {"name": "   "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["warning_topic_error"][1], "   ")
        response = self.post(
            gm, "rename_topic", {"value": moths.value, "name": "Zeitschleifen"}
        )
        renamed = response.context["widget"].own_topics[0]
        self.assertTrue(renamed.error)
        self.assertEqual(renamed.typed, "Zeitschleifen")

        # Renaming keeps the marks; taking it off the list keeps them too and
        # focuses the next item's remove button; deleting the topic takes the
        # marks along.
        self.post(self.player, "set_limit", {"value": moths.value, "level": VEIL})
        self.post(gm, "rename_topic", {"value": moths.value, "name": "Moths"})
        response = self.post(gm, "remove_warning", {"value": moths.value})
        self.assertEqual(
            focused(response),
            f"cw-{self.campaign.pk}-remove-warning-{self.time_loops.pk}",
        )
        self.assertEqual(
            names(self.campaign), ["Glasaugen", "Zeitschleifen", "Tiefseekraken"]
        )
        self.assertEqual(
            [str(entry.name) for entry in combined_limits(self.campaign, gm)],
            ["Moths"],
        )
        # Deleting an own topic focuses the delete button of the next one.
        wasps = get_or_add_topic(self.campaign, "Wasps")
        response = self.post(gm, "remove_topic", {"value": moths.value})
        self.assertEqual(
            focused(response),
            f"cw-{self.campaign.pk}-delete-{target_value(wasps).replace(':', '-')}",
        )
        self.assertEqual(combined_limits(self.campaign, gm), [])

        # Without htmx, the browser goes back to the campaign page, with a
        # rejected name as a message.
        self.as_user(gm)
        response = self.client.post(
            self.url("remove_warning"), {"value": target_value(self.krakens)}
        )
        self.assertRedirects(
            response,
            f"{self.campaign.get_absolute_url()}#content-warnings-{self.campaign.pk}",
            fetch_redirect_response=False,
        )
        response = self.client.post(self.url("add_warning_topic"), {"name": " "})
        self.assertEqual(len(list(get_messages(response.wsgi_request))), 1)

    def test_participants_mark_change_and_clear_lines_and_veils(self):
        krakens = target_value(self.krakens)
        self.post(self.player, "set_limit", {"value": krakens, "level": LINE})
        # A mark answers with its row and, out of band, its loaded copies,
        # the viewer's marks and the combined list.
        response = self.post(
            self.player,
            "set_limit",
            {
                "value": krakens,
                "level": VEIL,
                "group": "campaign",
                "loaded": ["campaign", "category-test-fears"],
            },
        )
        self.assertEqual(
            own_limits(self.campaign, self.player).warnings, {self.krakens.pk: VEIL}
        )
        row = f"lv-{self.campaign.pk}-campaign-warning-{self.krakens.pk}"
        html = response.content.decode()
        self.assertTrue(html.lstrip().startswith("<form"))
        self.assertEqual(focused(response), f"{row}-veil")
        self.assertEqual(
            ids(response),
            [
                f"lv-{self.campaign.pk}-category-test-fears-warning-{self.krakens.pk}",
                f"lv-{self.campaign.pk}-own-marks",
                f"lines-and-veils-combined-{self.campaign.pk}",
            ],
        )
        self.post(self.player, "set_limit", {"value": krakens, "level": ""})
        self.assertFalse(own_limits(self.campaign, self.player))
        # One mark of a catalogue topic checks participation once and reads
        # no own topics.
        self.as_user(self.player)
        with CaptureQueriesContext(connection) as queries:
            self.client.post(
                self.url("set_limit"),
                {"value": krakens, "level": LINE, "group": "campaign"},
                headers=HTMX,
            )
        sql = [query["sql"] for query in queries]
        # 24 before the Viewer carried the check into the mark.
        self.assertEqual(len(sql), 21, sql)
        self.assertEqual(
            len([q for q in sql if q.startswith('SELECT 1 AS "a" FROM "characters')]),
            1,
        )
        self.assertFalse(
            [q for q in sql if q.startswith('SELECT "content_warnings_campaigntopic"')]
        )
        self.post(self.player, "set_limit", {"value": krakens, "level": ""})

        # An own topic with a level; a catalogue name finds the catalogue topic.
        self.post(self.player, "add_limit", {"name": "Zeitschleifen", "level": LINE})
        self.post(self.game_master, "add_limit", {"name": "Moths", "level": VEIL})
        self.post(self.game_master, "add_limit", {"name": "Ants", "level": VEIL})
        self.assertEqual(
            [
                (str(entry.name), entry.level)
                for entry in combined_limits(self.campaign, self.player)
            ],
            [("Zeitschleifen", LINE), ("Ants", VEIL), ("Moths", VEIL)],
        )
        response = self.post(self.player, "add_limit", {"name": "", "level": LINE})
        self.assertTrue(response.context["limit_topic_error"][0])

        # Clearing the last mark on an own topic removes it: its group comes
        # back whole and the focus moves to the neighbouring row.
        ants = get_or_add_topic(self.campaign, "Ants")
        response = self.post(
            self.game_master,
            "set_limit",
            {"value": target_value(ants), "level": "", "group": "own"},
        )
        self.assertEqual(
            response.headers["HX-Retarget"], f"#lv-{self.campaign.pk}-group-own"
        )
        moths = get_or_add_topic(self.campaign, "Moths")
        self.assertEqual(
            [topic.target for topic in response.context["group"].topics], [moths]
        )
        self.assertEqual(
            focused(response), f"lv-{self.campaign.pk}-own-topic-{moths.pk}-veil"
        )

        # A campaign has at most so many own topics. The messages are read in
        # English, whatever the site's default language.
        def add_in_english(user, name):
            self.as_user(user)
            return self.client.post(
                self.url("add_limit"),
                {"name": name, "level": LINE},
                headers={**HTMX, "Accept-Language": "en"},
            )

        with mock.patch("apps.content_warnings.lists.OWN_TOPICS_LIMIT", 1):
            response = add_in_english(self.player, "Bees")
            # The game master is not told to ask the game master.
            gm_response = add_in_english(self.game_master, "Wasps")
        self.assertIn("own topics already", response.context["limit_topic_error"][0])
        self.assertIn("ask the game master", response.context["limit_topic_error"][0])
        gm_error = gm_response.context["limit_topic_error"][0]
        self.assertIn("delete an own topic", gm_error)
        self.assertNotIn("ask the game master", gm_error)
        self.assertFalse(lists.campaign_topics(self.campaign).filter(name="Bees"))

    def test_confirmations_are_escaped_whole(self):
        topic = get_or_add_topic(self.campaign, 'Say "boo"')
        add_campaign_warning(self.campaign, topic)
        with mock.patch(
            "apps.content_warnings.widget.gettext",
            return_value='Das Thema "%(name)s" löschen?',
        ):
            self.as_user(self.game_master)
            html = self.client.get(self.url("warning_editor")).content.decode()
        self.assertIn(
            'hx-confirm="Das Thema &quot;Say &quot;boo&quot;&quot; löschen?"', html
        )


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
        # Every list card shows them as a quiet line under the description.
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
                # All three cards show their first label, one a "+1".
                self.assertEqual(content.count("Zeitschleifen"), 3)
                self.assertEqual(content.count("Tiefseekraken"), 3)
                self.assertIn('data-content-warning-more="1"', content)
                self.assertIn("content-warning-labels is-quiet", content)
        # Detail pages show all of a master's warnings in its order.
        response = self.client.get(
            reverse("plots:library_plot", kwargs={"pk": masters[1].pk})
        )
        self.assertEqual(
            [str(entry.name) for entry in response.context["content_warnings"]],
            ["Zeitschleifen", "Tiefseekraken", "Glasaugen"],
        )
        # Their descriptions sit in a disclosure, offered when one has any.
        self.assertFalse(response.context["content_warnings_described"])
        self.glass_eyes.description_de = "Augen aus Glas."
        self.glass_eyes.save()
        response = self.client.get(
            reverse("plots:library_plot", kwargs={"pk": masters[1].pk})
        )
        self.assertTrue(response.context["content_warnings_described"])

    def test_the_story_pages_name_the_quiet_list_once(self):
        """The heading names the list: no own label, so screen readers hear
        "Inhaltshinweise" once (review CW3); the list cards keep theirs."""
        master = self.add_master(0)
        lists.set_plot_warnings(master, [self.time_loops])
        content = self.client.get(
            reverse("plots:library_plot", kwargs={"pk": master.pk})
        ).content.decode()
        section = content[content.index("data-chronicle-content-warnings") :]
        section = section[: section.index("</section>")]
        self.assertIn("Zeitschleifen", section)
        self.assertIn('aria-labelledby="chronicle-content-notes-title"', content)
        self.assertNotIn("aria-label=", section)
        library = self.client.get(reverse("plots:library")).content.decode()
        self.assertRegex(
            library, r'class="content-warning-labels is-quiet"[^>]* aria-label="'
        )

    def create_extra(self):
        return self.warning("test-extra", "Testextra", "Test extra", self.real, 5)
