from dataclasses import fields

from django.core.exceptions import PermissionDenied
from django.test import TestCase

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
    return [(entry.target, entry.level) for entry in combined_limits(campaign)]


class LinesAndVeilsTests(ContentWarningFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.create_fixtures()

    def test_combined_list_holds_no_user_data_and_a_line_beats_a_veil(self):
        set_limit(self.campaign, self.player, self.spiders, VEIL)
        set_limit(self.campaign, self.other_player, self.spiders, LINE)
        set_limit(self.campaign, self.player, self.war, VEIL)
        set_limit(self.campaign, self.other_player, self.war, VEIL)
        # The game master's own marks join the same pool.
        set_limit(self.campaign, self.game_master, self.snakes, LINE)
        zebra = add_topic_limit(self.campaign, self.player, "Zebras", VEIL)
        ants = add_topic_limit(self.campaign, self.other_player, "ants", LINE)

        result = combined_limits(self.campaign)

        # Catalogue order, then own topics by name; each topic once.
        self.assertEqual(
            [(entry.target, entry.level) for entry in result],
            [
                (self.spiders, LINE),
                (self.snakes, LINE),
                (self.war, VEIL),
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

    def test_only_participants_mark_and_each_gets_only_their_own(self):
        set_limit(self.campaign, self.player, self.spiders, LINE)
        set_limit(self.campaign, self.other_player, self.war, VEIL)
        topic = add_topic_limit(self.campaign, self.player, "Ghosts", VEIL)
        other_campaign = self.create_campaign("Other", game_master=self.outsider)
        foreign_topic = get_or_add_topic(other_campaign, "Bees")

        own = own_limits(self.campaign, self.player)

        self.assertEqual(own.warnings, {self.spiders.pk: LINE})
        self.assertEqual(own.topics, {topic.pk: VEIL})
        self.assertEqual(own.level_of(self.war), None)
        self.assertFalse(own_limits(self.campaign, self.outsider))
        for call in (
            lambda: set_limit(self.campaign, self.outsider, self.war, LINE),
            lambda: add_topic_limit(self.campaign, self.outsider, "Bats", LINE),
        ):
            with self.subTest(call=call), self.assertRaises(PermissionDenied):
                call()
        self.assertFalse(CampaignTopic.objects.filter(name="Bats").exists())
        with self.assertRaises(ValueError):
            set_limit(self.campaign, self.player, foreign_topic, LINE)
        with self.assertRaises(ValueError):
            set_limit(self.campaign, self.player, self.war, "maybe")

        # Changing and clearing; the last mark on an own topic that is no
        # content warning takes the topic with it.
        set_limit(self.campaign, self.player, self.spiders, VEIL)
        set_limit(self.campaign, self.player, topic, None)
        self.assertEqual(
            own_limits(self.campaign, self.player).warnings, {self.spiders.pk: VEIL}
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
                set_limit(self.campaign, self.outsider, self.snakes, LINE)
                topic = add_topic_limit(self.campaign, self.outsider, "Wasps", VEIL)
                self.assertIn((self.snakes, LINE), combined(self.campaign))
                leave(Character.objects.get(pk=character.pk))

                self.assertFalse(
                    Limit.objects.filter(
                        campaign=self.campaign, user=self.outsider
                    ).exists()
                )
                self.assertFalse(CampaignTopic.objects.filter(pk=topic.pk).exists())
                self.assertNotIn((self.snakes, LINE), combined(self.campaign))

        # A player keeps their marks while another character stays, and the
        # game master keeps theirs without any character.
        second = self.create_character(self.player)
        set_limit(self.campaign, self.player, self.spiders, LINE)
        set_limit(self.campaign, self.game_master, self.war, VEIL)
        gm_character = self.create_character(self.game_master)
        second.remove_from_campaign()
        gm_character.remove_from_campaign()
        self.assertEqual(
            combined(self.campaign), [(self.spiders, LINE), (self.war, VEIL)]
        )

        # A bulk update sends no signal: the mark stays in the table, but the
        # combined list and the user's own list leave it out.
        set_limit(self.campaign, self.other_player, self.snakes, LINE)
        Character.objects.filter(pk=self.other_character.pk).update(campaign=None)
        self.assertNotIn((self.snakes, LINE), combined(self.campaign))
        self.assertFalse(own_limits(self.campaign, self.other_player))
