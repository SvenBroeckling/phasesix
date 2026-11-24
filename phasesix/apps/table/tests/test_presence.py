import time
from unittest import mock

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from apps.campaigns.models import Campaign
from apps.table import preferences, presence
from apps.table.models import TablePreferences
from apps.table.tests.sockets import TableSocketTestMixin
from apps.table.tests.utils import create_table_world


def entry(key, role="player", rtt=None, name="x", user_id=1):
    return {
        "key": key,
        "user_id": user_id,
        "name": name,
        "role": role,
        "color": None,
        "rtt": rtt,
        "seen": time.time(),
    }


class PresenceListTests(SimpleTestCase):
    def test_campaign_lookup_batches_tables_and_ignores_stale_or_other_users(self):
        now = time.time()
        with mock.patch.object(presence, "cache") as cached:
            cached.get_many.return_value = {
                "table-presence-2": {
                    "old": entry("u7", user_id=7)
                    | {"seen": now - presence.STALE_SECONDS - 1},
                    "other": entry("u8", user_id=8),
                },
                "table-presence-3": {"current": entry("u7", user_id=7)},
            }

            self.assertTrue(presence.user_at_any_table(7, [1, 2, 3]))
            cached.get_many.assert_called_once_with(
                ["table-presence-1", "table-presence-2", "table-presence-3"]
            )
            cached.get_many.reset_mock()
            self.assertFalse(presence.user_at_any_table(None, [1, 2, 3]))
            self.assertFalse(presence.user_at_any_table(7, []))
            cached.get_many.assert_not_called()

            cached.get_many.return_value.pop("table-presence-3")
            self.assertFalse(presence.user_at_any_table(7, [1, 2]))

    def test_tables_with_people_are_found_with_one_cache_read(self):
        now = time.time()
        with mock.patch.object(presence, "cache") as cached:
            cached.get_many.return_value = {
                "table-presence-2": {
                    "old": entry("u7") | {"seen": now - presence.STALE_SECONDS - 1}
                },
                "table-presence-3": {"current": entry("u7")},
                "table-presence-4": {},
            }

            self.assertEqual(presence.tables_with_people(iter([1, 2, 3, 4])), [3])
            cached.get_many.assert_called_once_with(
                [f"table-presence-{table_id}" for table_id in (1, 2, 3, 4)]
            )
            cached.get_many.reset_mock()
            self.assertEqual(presence.tables_with_people([]), [])
            cached.get_many.assert_not_called()

    def test_sockets_of_one_user_are_one_person_with_the_best_latency(self):
        people = presence.people(
            {
                "c1": entry("u1", rtt=300),
                "c2": entry("u1", rtt=90),
                "c3": entry("u1"),
            }
        )

        self.assertEqual(len(people), 1)
        self.assertEqual((people[0]["count"], people[0]["rtt"]), (3, 90))
        self.assertNotIn("seen", people[0])

        # The GM first, then players and viewers by name, then visitors.
        people = presence.people(
            {
                "c1": entry("a1", "viewer", name=None, user_id=None),
                "c2": entry("u3", "viewer", name="Ann", user_id=3),
                "c3": entry("u2", "player", name="zed", user_id=2),
                "c4": entry("u4", "player", name="Bo", user_id=4),
                "c5": entry("u1", "gm", name="Zora", user_id=1),
            }
        )
        self.assertEqual(
            [person["key"] for person in people], ["u1", "u4", "u2", "u3", "a1"]
        )

    def test_only_noticeable_latency_changes_count(self):
        self.assertTrue(presence.noticeable(None, 80))
        self.assertFalse(presence.noticeable(80, 88))
        self.assertTrue(presence.noticeable(80, 120))
        # 140 -> 155 crosses from good to fair.
        self.assertTrue(presence.noticeable(140, 155))
        self.assertFalse(presence.noticeable(5, 9))


class PresenceSocketTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        Campaign.objects.filter(pk=cls.campaign.pk).update(
            visibility=Campaign.Visibility.PUBLIC
        )

    def setUp(self):
        super().setUp()
        cache.clear()

    def join(self, user):
        socket = self.sockets.open(self.table, user, language=None)
        socket.keep_presence = True
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    def presence(self, socket):
        message = socket.receive_json_from()
        self.assertEqual(message["type"], "presence")
        return message["people"]

    def ping(self, socket, **fields):
        socket.send_json_to({"type": "presence.ping", "t": 1234.5, **fields})

    def keys(self, people):
        return [person["key"] for person in people]

    def test_the_state_lists_who_is_there_and_the_socket_itself(self):
        _gm, gm_state = self.join(self.gm)
        _player, state = self.join(self.player)

        self.assertEqual(gm_state["me"]["presence_key"], f"u{self.gm.pk}")
        self.assertEqual(state["me"]["presence_key"], f"u{self.player.pk}")
        self.assertEqual(
            state["presence"],
            [
                {
                    "key": f"u{self.gm.pk}",
                    "user_id": self.gm.pk,
                    "name": "table-gm",
                    "role": "gm",
                    "color": None,
                    "rtt": None,
                    "count": 1,
                },
                {
                    "key": f"u{self.player.pk}",
                    "user_id": self.player.pk,
                    "name": "table-player",
                    "role": "player",
                    "color": None,
                    "rtt": None,
                    "count": 1,
                },
            ],
        )

    def test_only_a_viewers_entry_carries_their_colour(self):
        # The GM's and the players' colours are in the looks, which follow every
        # change; a copy made at connect would keep a colour its user gave up.
        for user in (self.gm, self.player, self.stranger):
            TablePreferences.objects.create(user=user, color="#aabbcc")
        gm, state = self.join(self.gm)
        self.assertEqual(state["looks"]["colors"][str(self.gm.pk)], "#aabbcc")
        _player, state = self.join(self.player)
        _viewer, state = self.join(self.stranger)

        colours = {person["role"]: person["color"] for person in state["presence"]}
        self.assertEqual(colours, {"gm": None, "player": None, "viewer": "#aabbcc"})

        # The player goes back to the automatic colour: the looks, which their
        # dot follows, drop it for everyone at once.
        self.assertEqual((self.presence(gm))[1]["key"], f"u{self.player.pk}")
        self.presence(gm)
        with self.sockets.broadcasts():
            preferences.save_preferences(self.player, {"color": ""})
        message = gm.receive_json_from()
        self.assertEqual(message["type"], "looks")
        self.assertEqual(message["looks"]["colors"], {str(self.gm.pk): "#aabbcc"})

    def test_joins_and_leaves_reach_everyone_else(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)

        joined = self.presence(gm)
        # The newcomer has the list in its state, not twice.
        newcomer_quiet = player.receive_nothing()
        player.disconnect()
        left = self.presence(gm)

        self.assertEqual(self.keys(joined), [f"u{self.gm.pk}", f"u{self.player.pk}"])
        self.assertTrue(newcomer_quiet)
        self.assertEqual(self.keys(left), [f"u{self.gm.pk}"])

    def test_viewers_are_listed_and_visitors_stay_nameless(self):
        gm, _ = self.join(self.gm)
        _stranger, _ = self.join(self.stranger)
        self.presence(gm)
        _anonymous, state = self.join(AnonymousUser())
        people = self.presence(gm)

        self.assertEqual(people, state["presence"])
        stranger, visitor = people[1], people[2]
        self.assertEqual(
            (stranger["role"], stranger["name"]), ("viewer", "table-stranger")
        )
        self.assertEqual((visitor["role"], visitor["name"]), ("viewer", None))
        self.assertIsNone(visitor["user_id"])
        self.assertEqual(visitor["key"], state["me"]["presence_key"])
        self.assertTrue(visitor["key"].startswith("a"))

    def test_two_sockets_of_one_user_are_one_person(self):
        gm, _ = self.join(self.gm)
        first, _ = self.join(self.player)
        self.presence(gm)
        _second, _ = self.join(self.player)
        both = self.presence(gm)
        first.disconnect()
        one = self.presence(gm)

        self.assertEqual(both[1]["count"], 2)
        self.assertEqual(one[1]["count"], 1)
        self.assertEqual(len(one), 2)

    def test_a_ping_is_answered_at_once_and_stores_the_latency(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        self.presence(gm)

        with mock.patch.object(presence, "PING_MIN_INTERVAL", 0):
            # The first ping has no measurement yet: nothing changes.
            self.ping(player)
            pong = player.receive_json_from()
            unchanged = gm.receive_nothing()
            self.ping(player, rtt=80)
            player.receive_json_from()
            measured = self.presence(gm)
            player.receive_json_from()
            self.ping(player, rtt=86)
            player.receive_json_from()
            quiet = gm.receive_nothing()
            self.ping(player, rtt=420)
            player.receive_json_from()
            poor = self.presence(gm)

        self.assertEqual(pong, {"type": "presence.pong", "t": 1234.5})
        self.assertTrue(unchanged)
        self.assertEqual(measured[1]["rtt"], 80)
        self.assertTrue(quiet)
        self.assertEqual(poor[1]["rtt"], 420)

    def test_pings_closer_than_the_interval_are_dropped(self):
        gm, _ = self.join(self.gm)

        # An interval no test run outlasts: under load the two pings may be
        # handled further apart than the real one.
        with mock.patch.object(presence, "PING_MIN_INTERVAL", 3600):
            self.ping(gm)
            self.ping(gm, rtt=50)

            self.assertEqual((gm.receive_json_from())["type"], "presence.pong")
            self.assertTrue(gm.receive_nothing())

    def test_viewers_may_ping(self):
        viewer, _ = self.join(AnonymousUser())

        self.ping(viewer, rtt=40)

        self.assertEqual(
            viewer.receive_json_from(), {"type": "presence.pong", "t": 1234.5}
        )

    def test_broken_pings_are_refused(self):
        gm, _ = self.join(self.gm)

        for fields in (
            {"t": "now"},
            {"t": True},
            {"t": 1, "rtt": -1},
            {"t": 1, "rtt": "x"},
        ):
            with self.subTest(fields=fields):
                gm.send_json_to({"type": "presence.ping", **fields})
                self.assertEqual((gm.receive_json_from())["type"], "error")

    def test_stale_entries_are_dropped_by_the_next_change(self):
        gm, _ = self.join(self.gm)
        self.join(self.player)
        self.presence(gm)
        key = f"table-presence-{self.table.pk}"
        entries = cache.get(key)
        for value in entries.values():
            if value["role"] == "player":
                value["seen"] -= presence.STALE_SECONDS + 1
        cache.set(key, entries)

        self.ping(gm)
        gm.receive_json_from()
        people = self.presence(gm)

        self.assertEqual(self.keys(people), [f"u{self.gm.pk}"])
