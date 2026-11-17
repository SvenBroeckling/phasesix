import time
from unittest import mock

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from apps.campaigns.models import Campaign
from apps.table import preferences, presence
from apps.table.models import TablePreferences
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
    disconnect_sockets,
)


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


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PresenceSocketTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        Campaign.objects.filter(pk=self.campaign.pk).update(
            visibility=Campaign.Visibility.PUBLIC
        )
        self.sockets = []
        cache.clear()

    async def join(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver")],
        )
        socket.keep_presence = True
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        state = await socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    async def presence(self, socket):
        message = await socket.receive_json_from()
        self.assertEqual(message["type"], "presence")
        return message["people"]

    async def ping(self, socket, **fields):
        await socket.send_json_to({"type": "presence.ping", "t": 1234.5, **fields})

    def keys(self, people):
        return [person["key"] for person in people]

    async def test_the_state_lists_who_is_there_and_the_socket_itself(self):
        _gm, gm_state = await self.join(self.gm)
        _player, state = await self.join(self.player)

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

    async def test_only_a_viewers_entry_carries_their_colour(self):
        # The GM's and the players' colours are in the looks, which follow every
        # change; a copy made at connect would keep a colour its user gave up.
        for user in (self.gm, self.player, self.stranger):
            await database_sync_to_async(TablePreferences.objects.create)(
                user=user, color="#aabbcc"
            )
        gm, state = await self.join(self.gm)
        self.assertEqual(state["looks"]["colors"][str(self.gm.pk)], "#aabbcc")
        _player, state = await self.join(self.player)
        _viewer, state = await self.join(self.stranger)

        colours = {person["role"]: person["color"] for person in state["presence"]}
        self.assertEqual(colours, {"gm": None, "player": None, "viewer": "#aabbcc"})

        # The player goes back to the automatic colour: the looks, which their
        # dot follows, drop it for everyone at once.
        self.assertEqual((await self.presence(gm))[1]["key"], f"u{self.player.pk}")
        await self.presence(gm)
        await database_sync_to_async(preferences.save_preferences)(
            self.player, {"color": ""}
        )
        message = await gm.receive_json_from()
        self.assertEqual(message["type"], "looks")
        self.assertEqual(message["looks"]["colors"], {str(self.gm.pk): "#aabbcc"})

    async def test_joins_and_leaves_reach_everyone_else(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)

        joined = await self.presence(gm)
        # The newcomer has the list in its state, not twice.
        newcomer_quiet = await player.receive_nothing()
        await player.disconnect()
        self.sockets.remove(player)
        left = await self.presence(gm)

        self.assertEqual(self.keys(joined), [f"u{self.gm.pk}", f"u{self.player.pk}"])
        self.assertTrue(newcomer_quiet)
        self.assertEqual(self.keys(left), [f"u{self.gm.pk}"])

    async def test_viewers_are_listed_and_visitors_stay_nameless(self):
        gm, _ = await self.join(self.gm)
        _stranger, _ = await self.join(self.stranger)
        await self.presence(gm)
        _anonymous, state = await self.join(AnonymousUser())
        people = await self.presence(gm)

        self.assertEqual(people, state["presence"])
        stranger, visitor = people[1], people[2]
        self.assertEqual(
            (stranger["role"], stranger["name"]), ("viewer", "table-stranger")
        )
        self.assertEqual((visitor["role"], visitor["name"]), ("viewer", None))
        self.assertIsNone(visitor["user_id"])
        self.assertEqual(visitor["key"], state["me"]["presence_key"])
        self.assertTrue(visitor["key"].startswith("a"))

    async def test_two_sockets_of_one_user_are_one_person(self):
        gm, _ = await self.join(self.gm)
        first, _ = await self.join(self.player)
        await self.presence(gm)
        _second, _ = await self.join(self.player)
        both = await self.presence(gm)
        await first.disconnect()
        self.sockets.remove(first)
        one = await self.presence(gm)

        self.assertEqual(both[1]["count"], 2)
        self.assertEqual(one[1]["count"], 1)
        self.assertEqual(len(one), 2)

    async def test_a_ping_is_answered_at_once_and_stores_the_latency(self):
        gm, _ = await self.join(self.gm)
        player, _ = await self.join(self.player)
        await self.presence(gm)

        with mock.patch.object(presence, "PING_MIN_INTERVAL", 0):
            # The first ping has no measurement yet: nothing changes.
            await self.ping(player)
            pong = await player.receive_json_from()
            unchanged = await gm.receive_nothing()
            await self.ping(player, rtt=80)
            await player.receive_json_from()
            measured = await self.presence(gm)
            await player.receive_json_from()
            await self.ping(player, rtt=86)
            await player.receive_json_from()
            quiet = await gm.receive_nothing()
            await self.ping(player, rtt=420)
            await player.receive_json_from()
            poor = await self.presence(gm)

        self.assertEqual(pong, {"type": "presence.pong", "t": 1234.5})
        self.assertTrue(unchanged)
        self.assertEqual(measured[1]["rtt"], 80)
        self.assertTrue(quiet)
        self.assertEqual(poor[1]["rtt"], 420)

    async def test_pings_closer_than_the_interval_are_dropped(self):
        gm, _ = await self.join(self.gm)

        # An interval no test run outlasts: under load the two pings may be
        # handled further apart than the real one.
        with mock.patch.object(presence, "PING_MIN_INTERVAL", 3600):
            await self.ping(gm)
            await self.ping(gm, rtt=50)

            self.assertEqual((await gm.receive_json_from())["type"], "presence.pong")
            self.assertTrue(await gm.receive_nothing())

    async def test_viewers_may_ping(self):
        viewer, _ = await self.join(AnonymousUser())

        await self.ping(viewer, rtt=40)

        self.assertEqual(
            await viewer.receive_json_from(), {"type": "presence.pong", "t": 1234.5}
        )

    async def test_broken_pings_are_refused(self):
        gm, _ = await self.join(self.gm)

        for fields in (
            {"t": "now"},
            {"t": True},
            {"t": 1, "rtt": -1},
            {"t": 1, "rtt": "x"},
        ):
            with self.subTest(fields=fields):
                await gm.send_json_to({"type": "presence.ping", **fields})
                self.assertEqual((await gm.receive_json_from())["type"], "error")

    async def test_stale_entries_are_dropped_by_the_next_change(self):
        gm, _ = await self.join(self.gm)
        await self.join(self.player)
        await self.presence(gm)
        key = f"table-presence-{self.table.pk}"
        entries = cache.get(key)
        for value in entries.values():
            if value["role"] == "player":
                value["seen"] -= presence.STALE_SECONDS + 1
        cache.set(key, entries)

        await self.ping(gm)
        await gm.receive_json_from()
        people = await self.presence(gm)

        self.assertEqual(self.keys(people), [f"u{self.gm.pk}"])
