from django.test import TestCase

from apps.content_warnings.limits import LINE, add_topic_limit, set_limit
from apps.content_warnings.lists import (
    add_campaign_topic,
    add_campaign_warning,
    campaign_warnings,
    plot_warnings,
    set_campaign_warnings,
    set_plot_warnings,
)
from apps.content_warnings.models import CampaignTopic, Limit
from apps.content_warnings.tests.utils import ContentWarningFixtures


def names(entries):
    return [str(entry.name) for entry in entries]


class ContentWarningCopyTests(ContentWarningFixtures, TestCase):
    """``Plot.clone`` (adoption), ``Plot.make_master`` and ``Campaign.clone``."""

    @classmethod
    def setUpTestData(cls):
        cls.create_fixtures()
        cls.master = cls.create_plot("Master")
        set_plot_warnings(cls.master, [cls.spiders, cls.war, cls.snakes])

    def test_adoption_merges_the_masters_warnings(self):
        add_campaign_warning(self.campaign, self.war)
        add_campaign_topic(self.campaign, "Ghosts")
        fresh = self.create_campaign("Fresh")

        self.master.clone(campaign=self.campaign)
        self.master.clone(campaign=fresh)

        self.assertEqual(
            names(campaign_warnings(self.campaign)),
            [self.war.name, "Ghosts", self.spiders.name, self.snakes.name],
        )
        self.assertEqual(
            names(campaign_warnings(fresh)),
            [self.spiders.name, self.war.name, self.snakes.name],
        )
        # The campaign's copy of the plot holds none: the campaign does.
        self.assertEqual(plot_warnings(fresh.plot), [])
        self.assertEqual(
            [entry.target for entry in plot_warnings(self.master)],
            [self.spiders, self.war, self.snakes],
        )

    def test_make_master_takes_the_campaigns_catalogue_warnings(self):
        plot = self.create_plot("Campaign plot", campaign=self.campaign)
        topic = add_campaign_topic(self.campaign, "Ghosts").topic
        set_campaign_warnings(self.campaign, [self.snakes, topic, self.war])

        master = plot.make_master(self.game_master, name="New master")
        copy = master.make_master(self.game_master, name="Copy of the master")

        for made in (master, copy):
            with self.subTest(plot=made.name):
                self.assertEqual(
                    [entry.target for entry in plot_warnings(made)],
                    [self.snakes, self.war],
                )

    def test_campaign_clone_copies_warnings_but_no_lines_and_veils(self):
        topic = add_campaign_topic(self.campaign, "Ghosts").topic
        set_campaign_warnings(self.campaign, [self.war, topic, self.spiders])
        set_limit(self.campaign, self.player, topic, LINE)
        set_limit(self.campaign, self.game_master, self.snakes, LINE)
        add_topic_limit(self.campaign, self.player, "Only marked", LINE)
        self.campaign.set_session_zero_point("pitch", True)

        clone = self.campaign.clone()

        self.assertEqual(
            names(campaign_warnings(clone)),
            [self.war.name, "Ghosts", self.spiders.name],
        )
        self.assertEqual(
            list(
                CampaignTopic.objects.filter(campaign=clone).values_list(
                    "name", flat=True
                )
            ),
            ["Ghosts"],
        )
        self.assertNotEqual(campaign_warnings(clone)[1].topic, topic)
        self.assertFalse(Limit.objects.filter(campaign=clone).exists())
        self.assertEqual(clone.session_zero_done, [])
