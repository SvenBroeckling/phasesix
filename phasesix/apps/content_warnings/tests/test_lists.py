from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.content_warnings.limits import LINE, VEIL, add_topic_limit, set_limit
from apps.content_warnings.lists import (
    add_campaign_topic,
    add_campaign_warning,
    campaign_warnings,
    get_or_add_topic,
    plot_warnings,
    plot_warnings_prefetch,
    remove_campaign_warning,
    remove_topic,
    rename_topic,
    set_campaign_warnings,
    set_plot_warnings,
    summarize,
)
from apps.content_warnings.models import (
    TOPIC_NAME_MAX_LENGTH,
    CampaignContentWarning,
    CampaignTopic,
    Limit,
)
from apps.content_warnings.tests.utils import ContentWarningFixtures
from apps.plots.models import Plot


def targets(entries):
    return [entry.target for entry in entries]


class ContentWarningListTests(ContentWarningFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.create_fixtures()

    def test_own_topics_are_reused_by_name(self):
        topic = get_or_add_topic(self.campaign, "  Deep   water ")

        self.assertEqual(topic.name, "Deep water")
        for name in ("deep water", "DEEP WATER", " Deep water"):
            with self.subTest(name=name):
                self.assertEqual(get_or_add_topic(self.campaign, name), topic)
        # A catalogue name in either language is the catalogue topic.
        for name in ("spinnen", "Spiders"):
            with self.subTest(name=name):
                self.assertEqual(get_or_add_topic(self.campaign, name), self.spiders)
        other = self.create_campaign("Other")
        self.assertNotEqual(get_or_add_topic(other, "Deep water"), topic)
        for name in ("", "   ", "x" * (TOPIC_NAME_MAX_LENGTH + 1)):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                get_or_add_topic(self.campaign, name)

    def test_game_master_renames_and_removes_own_topics(self):
        entry = add_campaign_topic(self.campaign, "Ghosts")
        topic = entry.topic
        set_limit(self.campaign, self.player, topic, LINE)
        bats = add_topic_limit(self.campaign, self.other_player, "Bats", VEIL)

        rename_topic(topic, " Restless  ghosts ")
        topic.refresh_from_db()

        self.assertEqual(topic.name, "Restless ghosts")
        self.assertEqual(Limit.objects.get(topic=topic).level, LINE)
        for name in ("bats", "Spiders", ""):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                rename_topic(topic, name)

        remove_topic(topic)
        self.assertFalse(Limit.objects.filter(topic_id=topic.pk).exists())
        self.assertFalse(
            CampaignContentWarning.objects.filter(topic_id=topic.pk).exists()
        )
        self.assertTrue(Limit.objects.filter(topic=bats).exists())

    def test_lists_keep_the_authors_order(self):
        marked = get_or_add_topic(self.campaign, "Marked")
        unmarked = get_or_add_topic(self.campaign, "Unmarked")
        set_limit(self.campaign, self.player, marked, VEIL)

        set_campaign_warnings(
            self.campaign, [self.war, marked, self.spiders, unmarked, self.war]
        )
        self.assertEqual(
            targets(campaign_warnings(self.campaign)),
            [self.war, marked, self.spiders, unmarked],
        )
        set_campaign_warnings(self.campaign, [self.spiders, self.war])
        self.assertEqual(
            targets(campaign_warnings(self.campaign)), [self.spiders, self.war]
        )
        # A dropped own topic stays while someone marked it.
        self.assertTrue(CampaignTopic.objects.filter(pk=marked.pk).exists())
        self.assertFalse(CampaignTopic.objects.filter(pk=unmarked.pk).exists())

        add_campaign_warning(self.campaign, self.snakes)
        add_campaign_warning(self.campaign, self.spiders)
        remove_campaign_warning(self.campaign, self.war)
        self.assertEqual(
            targets(campaign_warnings(self.campaign)), [self.spiders, self.snakes]
        )
        with self.assertRaises(ValueError):
            set_campaign_warnings(
                self.campaign, [get_or_add_topic(self.create_campaign("X"), "Y")]
            )

        master = self.create_plot("Master")
        set_plot_warnings(master, [self.snakes, self.war, self.spiders])
        set_plot_warnings(master, [self.war, self.snakes])
        self.assertEqual(targets(plot_warnings(master)), [self.war, self.snakes])
        campaign_plot = self.create_plot("Campaign plot", campaign=self.campaign)
        with self.assertRaises(ValueError):
            set_plot_warnings(campaign_plot, [self.war])
        with self.assertRaises(TypeError):
            set_plot_warnings(master, [marked])

    def test_summary_shows_the_first_ones_without_a_query_per_card(self):
        warnings = [self.war, self.spiders, self.snakes]
        for count in range(5):
            plot = self.create_plot(f"Master {count}")
            set_plot_warnings(plot, warnings[:count])
        add_campaign_topic(self.campaign, "Ghosts")
        for warning in warnings:
            add_campaign_warning(self.campaign, warning)

        with self.assertNumQueries(2):
            plots = list(
                Plot.objects.filter(name__startswith="Master ")
                .order_by("name")
                .prefetch_related(plot_warnings_prefetch())
            )
            summaries = [summarize(plot, n=2) for plot in plots]

        self.assertEqual(
            [(targets(s.shown), s.more) for s in summaries],
            [
                ([], 0),
                ([self.war], 0),
                ([self.war, self.spiders], 0),
                ([self.war, self.spiders], 1),
                ([self.war, self.spiders], 1),
            ],
        )
        summary = summarize(self.campaign)
        self.assertEqual(
            ([entry.name for entry in summary.shown], summary.more, summary.total),
            (["Ghosts", self.war.name, self.spiders.name], 1, 4),
        )
