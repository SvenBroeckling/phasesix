from dataclasses import fields

from django.contrib import admin
from django.contrib.admin.utils import get_deleted_objects
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import ProtectedError
from django.test import RequestFactory, TestCase

from apps.characters.models import Character
from apps.content_warnings.limits import (
    LINE,
    VEIL,
    CombinedLimit,
    add_topic_limit,
    combined_limits,
    own_limits,
    set_limit,
)
from apps.content_warnings.lists import get_or_add_topic
from apps.content_warnings.models import CampaignTopic, Limit
from apps.content_warnings.tests.utils import ContentWarningFixtures


def combined(campaign):
    return [
        (entry.target, entry.level)
        for entry in combined_limits(campaign, campaign.created_by)
    ]


def flatten(nested):
    for item in nested:
        if isinstance(item, list):
            yield from flatten(item)
        else:
            yield str(item)


class LinesAndVeilsTests(ContentWarningFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.create_fixtures()

    def test_combined_list_holds_no_user_data_and_a_line_beats_a_veil(self):
        set_limit(self.campaign, self.player, self.krakens, VEIL)
        set_limit(self.campaign, self.other_player, self.krakens, LINE)
        set_limit(self.campaign, self.player, self.time_loops, VEIL)
        set_limit(self.campaign, self.other_player, self.time_loops, VEIL)
        # The game master's own marks join the same pool.
        set_limit(self.campaign, self.game_master, self.glass_eyes, LINE)
        zebra = add_topic_limit(self.campaign, self.player, "Zebras", VEIL)
        ants = add_topic_limit(self.campaign, self.other_player, "ants", LINE)

        result = combined_limits(self.campaign, self.player)

        # Catalogue order, then own topics by name; each topic once.
        self.assertEqual(
            [(entry.target, entry.level) for entry in result],
            [
                (self.krakens, LINE),
                (self.glass_eyes, LINE),
                (self.time_loops, VEIL),
                (ants, LINE),
                (zebra, VEIL),
            ],
        )
        for entry in result:
            self.assertIsInstance(entry, CombinedLimit)
        self.assertEqual(
            {field.name for field in fields(CombinedLimit)},
            {"level", "warning", "topic"},
        )
        # Own topics carry no author and no timestamps; neither do marks.
        self.assertEqual(
            {field.name for field in CampaignTopic._meta.get_fields()},
            {"id", "campaign", "name"},
        )
        self.assertEqual(
            {field.name for field in Limit._meta.concrete_fields},
            {"id", "campaign", "user", "warning", "topic", "level"},
        )
        self.assertFalse(hasattr(self.campaign, "limit_set"))
        self.assertFalse(hasattr(self.player, "limit_set"))
        # Only participants see the combined list.
        self.assertEqual(combined_limits(self.campaign, self.outsider), [])

    def test_only_participants_mark_and_each_gets_only_their_own(self):
        set_limit(self.campaign, self.player, self.krakens, LINE)
        set_limit(self.campaign, self.other_player, self.time_loops, VEIL)
        topic = add_topic_limit(self.campaign, self.player, "Ghosts", VEIL)
        other_campaign = self.create_campaign("Other", game_master=self.outsider)
        foreign_topic = get_or_add_topic(other_campaign, "Bees")

        own = own_limits(self.campaign, self.player)

        self.assertEqual(own.warnings, {self.krakens.pk: LINE})
        self.assertEqual(own.topics, {topic.pk: VEIL})
        self.assertEqual(own.level_of(self.time_loops), None)
        self.assertFalse(own_limits(self.campaign, self.outsider))
        for call in (
            lambda: set_limit(self.campaign, self.outsider, self.time_loops, LINE),
            lambda: add_topic_limit(self.campaign, self.outsider, "Bats", LINE),
        ):
            with self.subTest(call=call), self.assertRaises(PermissionDenied):
                call()
        self.assertFalse(CampaignTopic.objects.filter(name="Bats").exists())
        with self.assertRaises(ValueError):
            set_limit(self.campaign, self.player, foreign_topic, LINE)
        with self.assertRaises(ValueError):
            set_limit(self.campaign, self.player, self.time_loops, "maybe")
        # A marked catalogue topic cannot be deleted.
        with self.assertRaises(ProtectedError):
            self.krakens.delete()

        # Changing and clearing; the last mark on an own topic that is no
        # content warning takes the topic with it.
        set_limit(self.campaign, self.player, self.krakens, VEIL)
        set_limit(self.campaign, self.player, topic, None)
        self.assertEqual(
            own_limits(self.campaign, self.player).warnings, {self.krakens.pk: VEIL}
        )
        self.assertFalse(CampaignTopic.objects.filter(pk=topic.pk).exists())

    def test_former_participants_marks_neither_show_nor_survive(self):
        def leave_by_removal(character):
            character.remove_from_campaign()

        def leave_by_handover(character):
            character.change_player(self.player)

        def leave_as_npc(character):
            character.switch_pc_npc_campaign()

        def leave_by_deletion(character):
            character.delete()

        for leave in (
            leave_by_removal,
            leave_by_handover,
            leave_as_npc,
            leave_by_deletion,
        ):
            with self.subTest(leave=leave.__name__):
                character = self.create_character(self.outsider)
                set_limit(self.campaign, self.outsider, self.glass_eyes, LINE)
                topic = add_topic_limit(self.campaign, self.outsider, "Wasps", VEIL)
                self.assertIn((self.glass_eyes, LINE), combined(self.campaign))
                leave(Character.objects.get(pk=character.pk))

                self.assertFalse(
                    Limit.objects.filter(
                        campaign=self.campaign, user=self.outsider
                    ).exists()
                )
                self.assertFalse(CampaignTopic.objects.filter(pk=topic.pk).exists())
                self.assertNotIn((self.glass_eyes, LINE), combined(self.campaign))

        # A player keeps their marks while another character stays, and the
        # game master keeps theirs without any character.
        second = self.create_character(self.player)
        set_limit(self.campaign, self.player, self.krakens, LINE)
        set_limit(self.campaign, self.game_master, self.time_loops, VEIL)
        gm_character = self.create_character(self.game_master)
        second.remove_from_campaign()
        gm_character.remove_from_campaign()
        self.assertEqual(
            combined(self.campaign), [(self.krakens, LINE), (self.time_loops, VEIL)]
        )

        # A bulk update sends no signal: the mark stays in the table, but the
        # combined list and the user's own list leave it out.
        set_limit(self.campaign, self.other_player, self.glass_eyes, LINE)
        Character.objects.filter(pk=self.other_character.pk).update(campaign=None)
        self.assertNotIn((self.glass_eyes, LINE), combined(self.campaign))
        self.assertFalse(own_limits(self.campaign, self.other_player))

    def test_admin_delete_pages_list_no_lines_and_veils(self):
        set_limit(self.campaign, self.player, self.krakens, LINE)
        add_topic_limit(self.campaign, self.player, "Secret worry", VEIL)
        set_limit(self.campaign, self.game_master, self.glass_eyes, VEIL)
        request = RequestFactory().get("/")
        request.user = User.objects.create_superuser("cw-admin")

        for obj in (self.player, self.game_master, self.campaign):
            with self.subTest(obj=str(obj)):
                listed, counts, _perms, protected = get_deleted_objects(
                    [obj], request, admin.site
                )
                rows = list(flatten(listed))
                self.assertNotIn(str(Limit._meta.verbose_name_plural), counts)
                self.assertFalse(
                    [row for row in rows if str(Limit._meta.verbose_name) in row]
                )
                if obj == self.player:
                    self.assertFalse(
                        [row for row in rows if "Secret worry" in row], rows
                    )
                self.assertEqual(protected, [])

        # Deleting still takes the marks along, with the foreign keys checked.
        self.player.delete()
        self.assertFalse(Limit.objects.filter(user_id=self.player.pk).exists())
        self.campaign.delete()
        self.assertFalse(Limit.objects.exists())
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
