import posixpath
from urllib.parse import quote

from django.contrib.auth.models import AnonymousUser
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.table import importmap
from apps.table.models import TableObject
from apps.table.tests.test_master_table import build_master_world, set_draft
from apps.table.tests.test_sandbox import ASSET_KEYS, IMPORT, SERVER_KEYS, walk
from apps.table.views import master_table_url
from apps.worlds.models import World


class TablePreviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        build_master_world(cls)
        cls.url = reverse("table:preview", kwargs={"pk": cls.master_table.pk})
        cls.library_url = reverse("plots:library_plot", kwargs={"pk": cls.master.pk})

    def test_whoever_reads_the_chronicle_may_preview_the_master_table(self):
        users = (self.gm, self.player, self.stranger, None, AnonymousUser())
        for user in users:
            with self.subTest(user=user, draft=False):
                self.assertTrue(self.master_table.may_preview(user))
                # A campaign's table has no preview.
                self.assertFalse(self.table.may_preview(user))

        # A draft is previewed by staff and its owner.
        set_draft(self.master)
        for user in users:
            with self.subTest(user=user, draft=True):
                self.assertEqual(self.master_table.may_preview(user), user == self.gm)
        own = self.plot.make_master(self.player, with_table=True)
        set_draft(own)
        own_table = own.tables.get()
        self.assertTrue(own_table.may_preview(self.player))
        self.assertFalse(own_table.may_preview(self.stranger))

        # The page follows the rule: what one may not preview does not exist.
        own_url = reverse("table:preview", kwargs={"pk": own_table.pk})
        campaign_url = reverse("table:preview", kwargs={"pk": self.table.pk})
        for user, url, status in (
            (None, self.url, 404),
            (self.stranger, self.url, 404),
            (self.gm, self.url, 200),
            (self.stranger, own_url, 404),
            (self.player, own_url, 200),
            (self.gm, campaign_url, 404),
        ):
            with self.subTest(user=user, url=url):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, status)

    def test_the_snapshot_holds_everything_and_nothing_that_reaches_the_server(self):
        token = self.master_table.tableobject_set.get(foe=self.foe)
        TableObject.objects.filter(pk=token.pk).update(hidden=True)
        fogged = TableObject.objects.create(
            table=self.master_table, kind="image", name="In the fog", fogged=True
        )
        info = TableObject.objects.create(
            table=self.master_table,
            kind="gminfo",
            name="Secret",
            hidden=True,
            data={"text": "The innkeeper lies."},
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "table/preview.html")
        config = response.context["config"]
        self.assertEqual(
            config["me"], {"user_id": None, "is_gm": False, "role": "preview"}
        )
        self.assertTrue(config["table"]["master"])
        objects = {obj["id"]: obj for obj in config["objects"]}
        self.assertEqual(
            set(objects),
            {str(obj.pk) for obj in self.master_table.tableobject_set.all()},
        )
        self.assertTrue(objects[str(token.pk)]["hidden"])
        self.assertTrue(objects[str(fogged.pk)]["fogged"])
        self.assertIn("The innkeeper lies.", objects[str(info.pk)]["html"])
        # The map carries its explored fog, like the GM's state.
        battlemap = self.master_table.tableobject_set.get(kind="map")
        self.assertIn("fog", objects[str(battlemap.pk)])
        self.assertEqual(config["saved_views"], [])
        self.assertEqual(config["labels"]["status.offline"], "Preview")
        # Nothing to talk to the server with.
        assets = ASSET_KEYS | {"cloth_image_url"}
        self.assertFalse(
            [
                (path, key)
                for path, key, _value in walk(config)
                if SERVER_KEYS.search(key) and key not in assets
            ]
        )
        self.assertNotIn("csrf_token", config)
        self.assertNotIn("csrftoken", response.cookies)
        self.assertNotIn("master_table_url", response.context)

    def test_the_way_back_and_the_staff_link(self):
        # Without a world of the plot's extension: the library page.
        response = self.client.get(self.url)
        self.assertEqual(response.context["back_url"], self.library_url)

        # With one the visitor may view: its chronicle page.
        world = World.objects.create(
            is_core=True,
            name_de="Preview world",
            slug="preview-world",
            extension=self.master.world_extension,
        )
        chronicle_url = reverse(
            "world:chronicle", kwargs={"world_slug": world.slug, "pk": self.master.pk}
        )
        response = self.client.get(self.url)
        self.assertEqual(response.context["back_url"], chronicle_url)

        # The chronicle pages pass their own address; only a path of this site counts.
        for back, expected in (
            (self.library_url, self.library_url),
            ("https://evil.example/", chronicle_url),
            ("//evil.example/", chronicle_url),
            ("javascript:alert(1)", chronicle_url),
            ("library", chronicle_url),
        ):
            with self.subTest(back=back):
                response = self.client.get(self.url, {"back": back})
                self.assertEqual(response.context["back_url"], expected)

        # Both chronicle pages offer the preview, with the way back to themselves.
        for url in (self.library_url, chronicle_url):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.context["tables"], [self.master_table])
                back = quote(url, safe="")
                self.assertContains(response, f'href="{self.url}?back={back}"')

        # Staff get the link to the master table on the curators desk.
        self.client.force_login(self.gm)
        response = self.client.get(self.url)
        self.assertEqual(
            response.context["master_table_url"], master_table_url(self.master_table)
        )


class PreviewImportMapTest(SimpleTestCase):
    """The preview ships to production: nothing it imports comes from the dev harness."""

    def setUp(self):
        importmap.MODULES.reset()
        self.addCleanup(importmap.MODULES.reset)

    def test_every_import_of_the_preview_is_in_the_import_map(self):
        versions = importmap.module_versions()
        seen = set()
        pending = ["table/js/preview/main.js"]
        while pending:
            module = pending.pop()
            if module in seen:
                continue
            seen.add(module)
            self.assertIn(module, versions)
            with open(finders.find(module), encoding="utf-8") as file:
                source = file.read()
            for match in IMPORT.finditer(source):
                pending.append(
                    posixpath.normpath(
                        posixpath.join(posixpath.dirname(module), match["path"])
                    )
                )
        self.assertIn("table/js/preview/PreviewSync.js", seen)
