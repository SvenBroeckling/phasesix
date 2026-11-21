from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.content_warnings.limits import LINE, VEIL, add_topic_limit, set_limit
from apps.content_warnings.lists import (
    add_campaign_topic,
    add_campaign_warning,
    campaign_warnings,
    get_or_add_topic,
    move_campaign_warning,
    order_campaign_warnings,
    plot_warnings,
    plot_warnings_prefetch,
    remove_campaign_warning,
    remove_topic,
    rename_topic,
    set_campaign_warnings,
    set_plot_warnings,
    summarize,
    target_from_value,
    target_value,
)
from apps.content_warnings.models import (
    TOPIC_NAME_MAX_LENGTH,
    CampaignContentWarning,
    CampaignTopic,
    ContentWarning,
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
        for name in ("tiefseekraken", "Deep Sea Krakens"):
            with self.subTest(name=name):
                self.assertEqual(get_or_add_topic(self.campaign, name), self.krakens)
        other = self.create_campaign("Other")
        self.assertNotEqual(get_or_add_topic(other, "Deep water"), topic)
        # Digits alone would read as a catalogue id in the MCP documents.
        for name in ("", "   ", "x" * (TOPIC_NAME_MAX_LENGTH + 1), "12", " 1984 "):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                get_or_add_topic(self.campaign, name)
        self.assertEqual(get_or_add_topic(self.campaign, "Year 1984").name, "Year 1984")
        # So that a name finds one catalogue topic, names are unique in all
        # languages; an untranslated (empty) name is no name, digits are none.
        category = self.krakens.category
        for name_de, name_en, valid in (
            ("Zwilling", "tiefseeKRAKEN", False),
            ("Zwilling", "42", False),
            ("Zwilling", "", True),
        ):
            with self.subTest(name_en=name_en):
                twin = ContentWarning(
                    identifier="test-twin",
                    name_de=name_de,
                    name_en=name_en,
                    category=category,
                )
                if valid:
                    twin.full_clean()
                else:
                    with self.assertRaises(ValidationError):
                        twin.full_clean()
        self.krakens.name_en = ""
        self.krakens.save()
        ContentWarning.objects.create(
            identifier="test-untranslated",
            name_de="Nur deutsch",
            name_en="",
            category=category,
        )

        # Form values name a topic of this campaign or the catalogue only.
        for target in (topic, self.krakens):
            with self.subTest(target=str(target)):
                value = target_value(target)
                self.assertEqual(target_from_value(self.campaign, value), target)
                if target is topic:
                    with self.assertRaises(ValueError):
                        target_from_value(other, value)
        self.assertEqual(target_value(topic), f"topic:{topic.pk}")
        for value in (
            "",
            "topic:",
            "topic:not-a-uuid",
            "warning:x",
            "warning:0",
            f"topic:{target_value(get_or_add_topic(other, 'Foreign'))[6:]}",
            None,
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                target_from_value(self.campaign, value)

    def test_game_master_renames_and_removes_own_topics(self):
        entry = add_campaign_topic(self.campaign, "Ghosts")
        topic = entry.topic
        set_limit(self.campaign, self.player, topic, LINE)
        bats = add_topic_limit(self.campaign, self.other_player, "Bats", VEIL)

        rename_topic(self.campaign, topic, " Restless  ghosts ")
        topic.refresh_from_db()

        self.assertEqual(topic.name, "Restless ghosts")
        self.assertEqual(Limit.objects.get(topic=topic).level, LINE)
        for name in ("bats", "Deep sea krakens", "", "7"):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                rename_topic(self.campaign, topic, name)
        other = self.create_campaign("Other")
        for call in (
            lambda: rename_topic(other, topic, "Elsewhere"),
            lambda: remove_topic(other, topic),
        ):
            with self.subTest(call=call), self.assertRaises(ValueError):
                call()

        remove_topic(self.campaign, topic)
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
            self.campaign,
            [self.time_loops, marked, self.krakens, unmarked, self.time_loops],
        )
        self.assertEqual(
            targets(campaign_warnings(self.campaign)),
            [self.time_loops, marked, self.krakens, unmarked],
        )
        set_campaign_warnings(self.campaign, [self.krakens, self.time_loops])
        self.assertEqual(
            targets(campaign_warnings(self.campaign)), [self.krakens, self.time_loops]
        )
        # A dropped own topic stays while someone marked it.
        self.assertTrue(CampaignTopic.objects.filter(pk=marked.pk).exists())
        self.assertFalse(CampaignTopic.objects.filter(pk=unmarked.pk).exists())

        add_campaign_warning(self.campaign, self.glass_eyes)
        add_campaign_warning(self.campaign, self.krakens)
        remove_campaign_warning(self.campaign, self.time_loops)
        self.assertEqual(
            targets(campaign_warnings(self.campaign)), [self.krakens, self.glass_eyes]
        )
        foreign = get_or_add_topic(self.create_campaign("X"), "Y")
        with self.assertRaises(ValueError):
            set_campaign_warnings(self.campaign, [foreign])

        # Moving one place and reordering keep the list's members.
        add_campaign_warning(self.campaign, marked)
        self.assertEqual(
            move_campaign_warning(self.campaign, marked, "up"),
            ([self.krakens, marked, self.glass_eyes], 1),
        )
        self.assertEqual(
            move_campaign_warning(self.campaign, self.krakens, "up"),
            ([self.krakens, marked, self.glass_eyes], 0),
        )
        self.assertEqual(
            move_campaign_warning(self.campaign, self.time_loops, "down")[1], None
        )
        for call in (
            lambda: move_campaign_warning(self.campaign, marked, "left"),
            lambda: move_campaign_warning(self.campaign, foreign, "up"),
            lambda: order_campaign_warnings(self.campaign, [foreign]),
        ):
            with self.subTest(call=call), self.assertRaises(ValueError):
                call()
        order_campaign_warnings(
            self.campaign, [self.glass_eyes, self.time_loops, self.glass_eyes]
        )
        self.assertEqual(
            targets(campaign_warnings(self.campaign)),
            [self.glass_eyes, self.krakens, marked],
        )
        remove_campaign_warning(self.campaign, marked)

        master = self.create_plot("Master")
        set_plot_warnings(master, [self.glass_eyes, self.time_loops, self.krakens])
        set_plot_warnings(master, [self.time_loops, self.glass_eyes])
        self.assertEqual(
            targets(plot_warnings(master)), [self.time_loops, self.glass_eyes]
        )
        campaign_plot = self.create_plot("Campaign plot", campaign=self.campaign)
        with self.assertRaises(ValueError):
            set_plot_warnings(campaign_plot, [self.time_loops])
        with self.assertRaises(TypeError):
            set_plot_warnings(master, [marked])

    def test_summary_shows_the_first_ones_without_a_query_per_card(self):
        warnings = [self.time_loops, self.krakens, self.glass_eyes]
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
                ([self.time_loops], 0),
                ([self.time_loops, self.krakens], 0),
                ([self.time_loops, self.krakens], 1),
                ([self.time_loops, self.krakens], 1),
            ],
        )
        summary = summarize(self.campaign)
        self.assertEqual(
            ([entry.name for entry in summary.shown], summary.more, summary.total),
            (["Ghosts", self.time_loops.name, self.krakens.name], 1, 4),
        )
