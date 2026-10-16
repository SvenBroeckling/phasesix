"""Scenes: framed areas that carry the objects inside them when moved."""

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.table.models import TableObject
from apps.table.routing import websocket_urlpatterns
from apps.table.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    disconnect_sockets,
    image_bytes,
)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class SceneConsumerTests(TransactionTestCase):
    def setUp(self):
        create_table_world(self)
        self.sockets = []
        self.scene = self.create("scene", x=0, y=0, width=1000, height=600, z=0)

        # Centres inside the scene: carried.
        self.map = self.create("map", x=-100, y=-100, width=800, height=500, z=1)
        self.note = self.create("note", x=900, y=500, width=120, height=120, z=2)
        self.secret = self.create("image", x=100, y=100, hidden=True, z=3)
        self.statue = self.create("image", x=300, y=300, locked=True, z=4)
        self.foe = self.create("token", x=500, y=100, z=5)
        self.hero = self.create("token", x=600, y=100, z=6)
        self.hero.controlled_by.add(self.player)
        self.inner_scene = self.create("scene", x=10, y=10, width=200, height=200, z=7)
        # Overlapping, but with the centre outside: stays.
        self.outside = self.create("note", x=950, y=550, width=200, height=200, z=8)

    def create(self, kind, **fields):
        return TableObject.objects.create(table=self.table, kind=kind, **fields)

    async def join(self, user):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=[(b"origin", b"http://testserver"), (b"accept-language", b"en")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.sockets.append(socket)
        state = await socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    async def drain(self, socket):
        """Every message the socket receives until it falls silent."""
        messages = []
        while not await socket.receive_nothing(timeout=0.2):
            messages.append(await socket.receive_json_from())
        return messages

    async def move(self, socket, obj, **patch):
        await socket.send_json_to(
            {"type": "object.update", "id": str(obj.pk), "patch": patch}
        )

    def names(self, messages):
        """The scene comes first; its contents follow in lock (pk) order."""
        names = [m["object"]["name"] for m in messages]
        return names[0], set(names[1:])

    async def positions(self):
        def load():
            return {
                obj.name: (obj.x, obj.y)
                for obj in TableObject.objects.filter(table=self.table)
            }

        return await database_sync_to_async(load)()

    def name_objects(self):
        for name in (
            "scene",
            "map",
            "note",
            "secret",
            "statue",
            "foe",
            "hero",
            "inner_scene",
            "outside",
        ):
            obj = getattr(self, name)
            obj.name = name
            obj.save()

    async def test_gm_creates_scenes_players_may_not(self):
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)

        await gm.send_json_to({"type": "object.create", "kind": "scene", "x": 5})
        created = (await gm.receive_json_from())["object"]
        self.assertEqual(created["kind"], "scene")
        self.assertEqual((created["width"], created["height"]), (1600, 1000))
        self.assertEqual(created["layer"], "map")
        self.assertEqual(created["name"], "Scene")
        self.assertEqual((await player.receive_json_from())["object"], created)

        await gm.send_json_to(
            {
                "type": "object.create",
                "kind": "scene",
                "name": "Tavern",
                "data": {"background": "#336699"},
            }
        )
        created = (await gm.receive_json_from())["object"]
        self.assertEqual(created["name"], "Tavern")
        self.assertEqual(created["data"], {"background": "#336699"})
        await player.receive_json_from()

        for background in ("red", "#12345", "url(x)", 7, "#1234567"):
            with self.subTest(background=background):
                await gm.send_json_to(
                    {
                        "type": "object.create",
                        "kind": "scene",
                        "data": {"background": background},
                    }
                )
                error = await gm.receive_json_from()
                self.assertEqual(error["type"], "error")
                self.assertIn("background", error["message"])

        await player.send_json_to({"type": "object.create", "kind": "scene"})
        error = await player.receive_json_from()
        self.assertEqual(error["message"], "only the game master may do this")
        self.assertTrue(await gm.receive_nothing())
        count = await database_sync_to_async(
            TableObject.objects.filter(kind="scene").count
        )()
        self.assertEqual(count, 4)

    async def test_moving_a_scene_carries_its_contents(self):
        await database_sync_to_async(self.name_objects)()
        before = await self.positions()
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)

        await self.move(gm, self.scene, x=250, y=-40)
        gm_messages = await self.drain(gm)

        after = await self.positions()
        carried = {"scene", "map", "note", "secret", "statue", "foe", "hero"}
        for name, (x, y) in before.items():
            with self.subTest(name=name):
                if name in carried:
                    self.assertEqual(after[name], (x + 250, y - 40))
                else:
                    self.assertEqual(after[name], (x, y))

        self.assertEqual(
            self.names(gm_messages),
            ("scene", {"map", "note", "secret", "statue", "foe", "hero"}),
        )
        self.assertTrue(all(m["type"] == "object.upserted" for m in gm_messages))
        # The hidden object moved, but the player never hears of it.
        player_messages = await self.drain(player)
        self.assertEqual(
            self.names(player_messages),
            ("scene", {"map", "note", "statue", "foe", "hero"}),
        )
        self.assertNotIn(str(self.secret.pk), str(player_messages))
        note = next(m for m in player_messages if m["object"]["name"] == "note")
        self.assertEqual(note["object"]["x"], 1150)

    async def test_resizing_or_rotating_a_scene_leaves_its_contents(self):
        await database_sync_to_async(self.name_objects)()
        before = await self.positions()
        gm, _state = await self.join(self.gm)

        # A resize from the top left corner changes x/y too.
        await self.move(gm, self.scene, x=-100, y=-100, width=1100, height=700)
        await self.move(gm, self.scene, rotation=30)
        await self.move(gm, self.scene, x=-80, rotation=45)
        await self.drain(gm)

        after = await self.positions()
        self.assertEqual(after.pop("scene"), (-80, -100))
        before.pop("scene")
        self.assertEqual(after, before)

    async def test_rotated_scene_carries_what_lies_inside_its_rotated_bounds(self):
        def rotate():
            # 1000x200 turned by 90° around (500, 100): x 400..600, y -400..600.
            self.scene.height = 200
            self.scene.rotation = 90
            self.scene.save()
            # Outside the unturned rectangle, inside the turned one.
            self.create("note", name="inside", x=450, y=400, width=100, height=100)
            # The other way round.
            self.create("note", name="corner", x=850, y=100, width=100, height=100)

        await database_sync_to_async(rotate)()
        gm, _state = await self.join(self.gm)
        await self.move(gm, self.scene, y=30)
        names = {m["object"]["name"] for m in await self.drain(gm)}
        self.assertIn("inside", names)
        self.assertNotIn("corner", names)

    async def test_controlling_player_moves_scene_with_contents(self):
        await database_sync_to_async(self.scene.controlled_by.add)(self.player)
        await database_sync_to_async(self.name_objects)()
        gm, _state = await self.join(self.gm)
        player, _state = await self.join(self.player)

        await self.move(player, self.scene, x=10, y=20)
        names = self.names(await self.drain(player))
        # Also objects the player couldn't move alone: locked, not controlled.
        self.assertEqual(names, ("scene", {"map", "note", "statue", "foe", "hero"}))
        after = await self.positions()
        self.assertEqual(after["statue"], (310, 320))
        # Hidden GM content stays where it is: the player can't see it.
        self.assertEqual(after["secret"], (100, 100))
        gm_names = self.names(await self.drain(gm))
        self.assertEqual(gm_names, names)

        # The player still may not move the foe on its own.
        await self.move(player, self.foe, x=0)
        error = await player.receive_json_from()
        self.assertEqual(error["message"], "not allowed to move this object")

    async def test_carried_objects_stay_inside_the_coordinate_range(self):
        def near_the_edge():
            self.scene.x, self.scene.y = 999_000, -999_400
            self.scene.save()
            self.note.x, self.note.y = 999_800, -999_000
            self.note.save()

        await database_sync_to_async(near_the_edge)()
        gm, _state = await self.join(self.gm)
        await self.move(gm, self.scene, x=999_500, y=-1_000_000)
        messages = {m["object"]["id"]: m["object"] for m in await self.drain(gm)}
        note = await database_sync_to_async(TableObject.objects.get)(pk=self.note.pk)
        self.assertEqual((note.x, note.y), (1_000_000, -999_600))
        self.assertEqual(messages[str(self.note.pk)]["x"], 1_000_000)

    async def test_other_players_and_locked_scenes_stay_put(self):
        await database_sync_to_async(self.name_objects)()
        before = await self.positions()
        other, _state = await self.join(self.other_player)
        await self.move(other, self.scene, x=10)
        error = await other.receive_json_from()
        self.assertEqual(error["message"], "not allowed to move this object")

        def lock_for_player():
            self.scene.controlled_by.add(self.player)
            self.scene.locked = True
            self.scene.save()

        await database_sync_to_async(lock_for_player)()
        player, _state = await self.join(self.player)
        await self.move(player, self.scene, x=10)
        error = await player.receive_json_from()
        self.assertEqual(error["message"], "not allowed to move this object")
        self.assertEqual(await self.positions(), before)
        self.assertTrue(await other.receive_nothing())


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class SceneImageViewTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:scene_image", kwargs={"pk": self.table.pk})
        self.scene = TableObject.objects.create(
            table=self.table, kind="scene", width=1600, height=1000
        )

    def post(self, user=None, **data):
        if user is not None:
            self.client.force_login(user)
        return self.client.post(self.url, {"scene": str(self.scene.pk), **data})

    def image(self, name="back.png"):
        return SimpleUploadedFile(name, image_bytes((40, 20)), "image/png")

    def test_gm_sets_replaces_and_clears_the_background(self):
        response = self.post(self.gm, file=self.image())
        self.assertEqual(response.status_code, 200)
        self.scene.refresh_from_db()
        first = self.scene.file.name
        self.assertTrue(first.startswith(f"table/{self.table.pk}/"))
        self.assertTrue(first.endswith(".png"))
        self.assertEqual(response.json()["url"], self.scene.file.url)
        # The scene keeps its size; the image only fills it.
        self.assertEqual((self.scene.width, self.scene.height), (1600, 1000))

        self.post(file=self.image())
        self.scene.refresh_from_db()
        self.assertNotEqual(self.scene.file.name, first)
        self.assertFalse(default_storage.exists(first))

        second = self.scene.file.name
        response = self.post(clear="1")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["url"])
        self.scene.refresh_from_db()
        self.assertFalse(self.scene.file)
        self.assertFalse(default_storage.exists(second))

    def test_only_the_gm_sets_backgrounds(self):
        self.scene.controlled_by.add(self.player)
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.assertEqual(self.post(user, file=self.image()).status_code, 403)
        self.scene.refresh_from_db()
        self.assertFalse(self.scene.file)

    def test_background_must_be_an_image_of_a_scene(self):
        self.client.force_login(self.gm)
        audio = SimpleUploadedFile("a.mp3", b"ID3" + bytes(64), "audio/mpeg")
        self.assertEqual(self.post(file=audio).status_code, 400)
        self.assertEqual(self.post().status_code, 400)
        note = TableObject.objects.create(table=self.table, kind="note")
        for scene in (str(note.pk), "nonsense", ""):
            with self.subTest(scene=scene):
                response = self.client.post(
                    self.url, {"scene": scene, "file": self.image()}
                )
                self.assertEqual(response.status_code, 404)
        self.scene.refresh_from_db()
        self.assertFalse(self.scene.file)

    def test_detail_config_names_the_endpoint(self):
        self.client.force_login(self.gm)
        response = self.client.get(reverse("table:detail", args=[self.table.pk]))
        self.assertContains(response, self.url)
