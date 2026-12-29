"""Characters, foes and pets without an image or text show their wiki page's (``apps.worlds.shown``)
on a campaign's tables, in its sidebars and on the sheet."""

import json
from unittest import mock

from django.contrib.auth.models import AnonymousUser
from django.db import connection
from django.template import Context
from django.template.loader import get_template
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from taflor_server import api

from apps.campaigns.consumers import DiceConsumer
from apps.portal.templatetags.portal_extras import image_url
from apps.rules.models import Foe
from apps.table_phasesix import bridge
from apps.table_phasesix.host import PhaseSixHost, showcase_image_url
from apps.table_phasesix.providers import adventure
from apps.table_phasesix.providers.tokens import PhaseSixTokens
from apps.table_phasesix.tests.token_fixtures import (
    create_sources,
    place,
    ref,
    sent_tokens,
)
from apps.worlds.models import World
from apps.worlds.wiki_page_links import release_links
from phasesix.test_utils import illustrated_wiki_page


class WikiPageFoeTests(TestCase):
    """The Augura (a plot foe) and the Ghoul (the foe of the pet Rex) have pages, and
    the player's character and the NPC share one."""

    @classmethod
    def setUpTestData(cls):
        create_sources(cls)
        cls.world = World.objects.create(
            name_de="Welt", brand_name_de="Welt", slug="table-wiki", is_core=True
        )
        cls.page = illustrated_wiki_page(cls.world, "augura")
        cls.ghoul_page = illustrated_wiki_page(cls.world, "ghul")
        cls.person_page = illustrated_wiki_page(cls.world, "person")
        for record, page in (
            (cls.augura, cls.page),
            (cls.ghoul, cls.ghoul_page),
            (cls.character, cls.person_page),
            (cls.npc, cls.person_page),
        ):
            record.wiki_page = page
            record.save()
        cls.tokens = PhaseSixTokens()

    def make_private(self, **values):
        World.objects.filter(pk=self.world.pk).update(
            is_core=False, visibility=World.Visibility.PRIVATE, **values
        )

    def render(self, name, user=None, **context):
        return get_template(name).template.render(
            Context({"user": user or AnonymousUser(), **context})
        )

    def test_tokens_and_the_picker_show_the_pages_image(self):
        pictures = {
            self.augura: self.page,
            self.pet: self.ghoul_page,
            self.character: self.person_page,
            self.npc: self.person_page,
        }
        for record, page in pictures.items():
            with self.subTest(record=str(record)):
                url = page.get_image_url(geometry="256x256")
                with CaptureQueriesContext(connection) as queries:
                    resolved = self.tokens.resolve(self.table, ref(record))
                self.assertEqual(resolved.image_url, url)
                # The page comes along with its record.
                self.assertFalse(
                    [q for q in queries if q["sql"].count('FROM "worlds_wikipage"')]
                )
                (entry,) = (
                    entry
                    for entry in self.tokens.list(self.table, self.gm, "", None, {})
                    if entry.ref == ref(record)
                )
                self.assertEqual(entry.image_url, url)
                self.assertEqual(
                    self.tokens.image(self.table, ref(record), self.gm, None),
                    showcase_image_url(page),
                )

        # Everyone at the table gets the same picture: a private world's only
        # if it is the campaign's own.
        self.make_private(created_by=self.gm)
        self.assertIsNone(self.tokens.resolve(self.table, ref(self.augura)).image_url)
        self.campaign.world = self.world
        self.campaign.save()
        self.assertTrue(self.tokens.resolve(self.table, ref(self.augura)).image_url)

    def test_the_players_own_figures_show_the_pages_image(self):
        scope = bridge.scope_of(self.table)
        (actor,) = PhaseSixHost().my_actors(scope, self.player)
        self.assertEqual(actor["full_image_url"], showcase_image_url(self.person_page))

    def test_another_world_of_the_campaign_sends_its_tokens_again(self):
        """Its players see the pages of its world, even of a private one."""
        self.make_private()
        shown = {place(self.table, record).pk for record in (self.augura, self.npc)}
        place(self.master_table, self.butler)
        for world in (self.world, None):
            self.campaign.world = world
            with sent_tokens() as sent, self.captureOnCommitCallbacks(execute=True):
                self.campaign.save()
            self.assertEqual({token.pk for token in sent}, shown)
            picture = self.tokens.resolve(self.table, ref(self.npc)).image_url
            self.assertEqual(picture is not None, world is not None)

    def test_the_preview_portrait_shows_the_pages_image(self):
        self.master.foes.add(self.augura)
        token = place(self.master_table, self.augura)
        response = self.client.get(
            reverse(
                "table:preview_portrait",
                kwargs={"pk": self.master_table.pk, "object_id": token.pk},
            )
        )
        self.assertEqual(response.json()["image_url"], showcase_image_url(self.page))

    def test_the_library_shows_the_pages_image(self):
        entries = adventure.AdventureLibrary().browse(self.table, self.gm, "Augura", "")
        self.assertEqual(
            [entry["image_url"] for entry in entries],
            [self.page.get_image_url(geometry=adventure.THUMBNAIL_GEOMETRY)],
        )

    def test_the_panels_show_the_pages_image_and_text(self):
        self.client.force_login(self.gm)
        for name, record, page in (
            ("table:foe_panel", self.augura, self.page),
            ("table:pet_panel", self.pet, self.ghoul_page),
        ):
            with self.subTest(name):
                token = place(self.table, record)
                response = self.client.get(
                    reverse(name, kwargs={"pk": token.pk}),
                    headers={"accept-language": "de"},
                )
                self.assertContains(response, image_url(page, "240x240"))
                self.assertContains(response, "Der Wikieinstieg über <a href=")

    def test_changes_of_the_page_send_the_tokens_again(self):
        foe_token = place(self.table, self.ghoul)
        pet_token = place(self.table, self.pet)
        shown = {foe_token.pk, pet_token.pk}

        def sent_by(change):
            with sent_tokens() as sent, self.captureOnCommitCallbacks(execute=True):
                change()
            return {token.pk for token in sent}

        page = self.ghoul_page
        image = page.image.name

        def save(obj, **values):
            for name, value in values.items():
                setattr(obj, name, value)
            obj.save()

        self.assertEqual(sent_by(lambda: save(page, text_de="Neu.")), set())
        self.assertEqual(sent_by(lambda: save(page, image="other.png")), shown)
        self.assertEqual(sent_by(lambda: save(page, image=image)), shown)
        self.assertEqual(sent_by(lambda: save(page, is_active=False)), shown)
        self.assertEqual(sent_by(lambda: save(page, is_active=True)), shown)
        world = World.objects.get(pk=self.world.pk)
        self.assertEqual(sent_by(lambda: save(world, is_active=False)), shown)
        self.assertEqual(sent_by(lambda: save(world, is_active=True)), shown)
        # A pet with an image of its own is not concerned.
        self.pet.image = image
        self.pet.save()
        self.assertEqual(sent_by(lambda: release_links([page.pk])), {foe_token.pk})
        # Characters lose their page with it.
        tokens = {place(self.table, r).pk for r in (self.character, self.npc)}
        self.assertEqual(
            sent_by(lambda: save(self.person_page, image=self.page.image.name)), tokens
        )
        # They are saved with the image, which sends their pets' tokens too.
        self.assertEqual(sent_by(self.person_page.delete), tokens | {pet_token.pk})

    def test_the_campaigns_foe_sidebar_shows_the_page(self):
        def sidebar():
            return self.render(
                "campaigns/sidebar/plot_foe.html",
                user=self.gm,
                object=Foe.objects.get(pk=self.augura.pk),
                campaign=self.campaign,
                may_edit=True,
            )

        picture = image_url(self.page, "600x600")
        html = sidebar()
        self.assertIn(picture, html)
        self.assertIn("Der Wikieinstieg über <a href=", html)
        self.assertIn('data-show-command="show_foe"', html)
        # The game master sees their own private world, the players don't.
        self.make_private(created_by=self.gm)
        html = sidebar()
        self.assertIn(picture, html)
        self.assertNotIn('data-show-command="show_foe"', html)

    def test_show_to_players_shows_the_pages_image(self):
        consumer = DiceConsumer()
        consumer.scope = {"user": self.gm}
        consumer.room_name = self.campaign.ws_room_name
        consumer.channel_layer = mock.Mock()
        consumer.channel_layer.group_send = mock.AsyncMock()
        consumer.send = mock.Mock()
        command = {
            "type": "show_foe",
            "campaign": self.campaign.pk,
            "item": self.augura.pk,
        }
        with mock.patch.object(api, "show") as show:
            consumer.receive(text_data=json.dumps(command))
        (_room, sent), _kwargs = consumer.channel_layer.group_send.call_args
        self.assertEqual(sent["message"]["image_url"], self.page.image.url)
        self.assertEqual(sent["message"]["name"], self.augura.name)
        self.assertEqual(
            show.call_args.args[1]["image_url"], showcase_image_url(self.page)
        )

        consumer.channel_layer.group_send.reset_mock()
        self.make_private(created_by=self.gm)
        consumer.receive(text_data=json.dumps(command))
        consumer.channel_layer.group_send.assert_not_called()

    def test_pickers_and_the_plots_avatars_show_the_pages_image(self):
        for name, url in (
            (
                "plots/sidebar/_picker_avatar.html",
                None,
            ),
            ("campaigns/plot/_content_avatar.html", image_url(self.page, "96x96")),
        ):
            with self.subTest(name):
                html = self.render(name, item=self.augura, kind="foe")
                self.assertIn("<img", html)
                self.assertNotIn("silhouette", html)
                if url:
                    self.assertIn(url, html)

    def test_the_sheet_shows_the_pages_image_for_a_pet(self):
        html = self.render("characters/sidebar/foe.html", object=self.pet)
        self.assertIn(image_url(self.ghoul_page, "600x600"), html)
        self.client.force_login(self.player)
        response = self.client.get(
            reverse(
                "characters:xhr_detail_fragment",
                kwargs={"pk": self.character.pk, "fragment_template": "description"},
            )
        )
        self.assertContains(response, image_url(self.ghoul_page, "80x80"))
