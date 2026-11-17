import uuid
from urllib.parse import urlencode

from django.contrib.auth.models import AnonymousUser
from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse

from apps.table.models import TableObject, TablePreferences
from apps.table.tests.utils import (
    ASSET_KEYS,
    SERVER_KEYS,
    build_master_world,
    image_bytes,
    set_draft,
    walk,
)
from apps.table.views import master_table_url
from apps.worlds.models import World


def portrait_url(table, token):
    return reverse(
        "table:preview_portrait", kwargs={"pk": table.pk, "object_id": token.pk}
    )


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

        # The page and the portraits follow the rule: what one may not preview
        # does not exist.
        own_url = reverse("table:preview", kwargs={"pk": own_table.pk})
        campaign_url = reverse("table:preview", kwargs={"pk": self.table.pk})
        token = self.master_table.tableobject_set.get(foe=self.foe)
        own_token = own_table.tableobject_set.get(foe=self.foe)
        for user, url, status in (
            (None, self.url, 404),
            (self.stranger, self.url, 404),
            (self.gm, self.url, 200),
            (self.stranger, own_url, 404),
            (self.player, own_url, 200),
            (self.gm, campaign_url, 404),
            (None, portrait_url(self.master_table, token), 404),
            (self.stranger, portrait_url(self.master_table, token), 404),
            (self.gm, portrait_url(self.master_table, token), 200),
            (self.stranger, portrait_url(own_table, own_token), 404),
            (self.player, portrait_url(own_table, own_token), 200),
            (self.gm, portrait_url(self.table, self.foe_token), 404),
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

        author = self.master_table.plot.created_by
        TablePreferences.objects.create(user=author, trail_style="wake")

        # In English, like the sandbox test: the labels are compared as written.
        response = self.client.get(self.url, headers={"accept-language": "en"})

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
        # No marker yet, so no game master to name; no preferences either
        # (the preview has no Appearance tab).
        self.assertEqual(config["gm_user_ids"], [])
        self.assertNotIn("prefs", config)
        # The looks are the table's own, the plot author's trail among them.
        self.assertEqual(config["looks"]["trails"], {str(author.pk): "wake"})
        self.assertEqual(config["labels"]["status.offline"], "Preview")
        # Nothing to change the server with: the one endpoint reads a portrait.
        self.assertEqual(
            config["portrait_url"].replace("{id}", str(token.pk)),
            portrait_url(self.master_table, token),
        )
        assets = ASSET_KEYS | {"cloth_image_url", "portrait_url"}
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

    def test_markers_of_the_plots_staff_are_the_game_masters(self):
        # On the table itself each staff member sees their own markers as the
        # game master's; the preview names the staff who placed some.
        for user in (self.gm, self.player):
            TableObject.objects.create(
                table=self.master_table, kind="marker", name="Here", created_by=user
            )
        TableObject.objects.create(
            table=self.master_table, kind="note", created_by=self.stranger
        )

        config = self.client.get(self.url).context["config"]

        self.assertEqual(config["gm_user_ids"], [self.gm.pk])

    def test_a_table_named_after_its_plot_shows_the_name_once_in_the_title(self):
        for name, title in (
            (self.master.name, f"<title>{self.master.name} (Preview)</title>"),
            ("Harbour", f"<title>Harbour - {self.master.name} (Preview)</title>"),
        ):
            with self.subTest(name=name):
                self.master_table.name = name
                self.master_table.save()
                response = self.client.get(self.url, headers={"accept-language": "en"})
                self.assertContains(response, title, html=True)

    def test_every_token_of_the_table_has_its_portrait_and_no_other(self):
        self.foe.image.save("wolf.png", ContentFile(image_bytes()), save=True)
        token = self.master_table.tableobject_set.get(foe=self.foe)
        TableObject.objects.filter(pk=token.pk).update(hidden=True, fogged=True)
        url = portrait_url(self.master_table, token)

        # The hidden token of a foe with an image, to an anonymous visitor.
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["image_url"])
        self.assertEqual(self.client.post(url).status_code, 405)

        # A token without an image has none; other objects, other tables'
        # tokens and unknown ids are no tokens of this table.
        npc_token = self.master_table.tableobject_set.get(character=self.master_npc)
        response = self.client.get(portrait_url(self.master_table, npc_token))
        self.assertEqual(response.json(), {"image_url": None})
        battlemap = self.master_table.tableobject_set.get(kind="map")
        for object_id in (battlemap.pk, self.foe_token.pk, uuid.uuid4()):
            with self.subTest(object_id=object_id):
                response = self.client.get(
                    reverse(
                        "table:preview_portrait",
                        kwargs={"pk": self.master_table.pk, "object_id": object_id},
                    )
                )
                self.assertEqual(response.status_code, 404)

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
                (table,) = self.client.get(url).context["tables"]
                self.assertEqual(table, self.master_table)
                self.assertEqual(
                    table.preview_url, f"{self.url}?{urlencode({'back': url})}"
                )
                back_url = self.client.get(table.preview_url).context["back_url"]
                self.assertEqual(back_url, url)

        # Staff get the link to the master table on the curators desk.
        self.client.force_login(self.gm)
        response = self.client.get(self.url)
        self.assertEqual(
            response.context["master_table_url"], master_table_url(self.master_table)
        )
