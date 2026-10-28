from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.utils import translation

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign, Roll
from apps.characters.models import Character, CharacterReputationAward, Pronoun
from apps.forum.models import Board, Post, Thread
from apps.plots.models import Plot
from apps.portal.wrapup.activity import (
    dice_stats,
    gm_tables,
    longest_week_streak,
    table_year,
)
from apps.portal.wrapup.creator import (
    CREATOR_MODELS,
    CREATOR_TEXTS,
    TABLE_OBJECT_KINDS,
    CreatorLine,
    creator,
)
from apps.portal.wrapup.titles import (
    ADVENTURER,
    GAME_MASTER,
    RATE_TITLE_MIN_ROLLS,
    TITLE_RULES,
    Title,
    titles,
)
from apps.rules.models import Extension, Lineage
from apps.table.cloning import clone_plot_table
from apps.table.defaults import seed_default_table
from apps.table.models import Table, TableObject

TZ = ZoneInfo("Europe/Berlin")
START = datetime(2025, 1, 1, tzinfo=TZ)
END = datetime(2026, 1, 1, tzinfo=TZ)


def local(month, day, hour=12, minute=0, year=2025):
    return datetime(year, month, day, hour, minute, tzinfo=TZ)


def backdate(obj, when):
    """Move an ``auto_now_add`` timestamp."""
    type(obj).objects.filter(pk=obj.pk).update(created_at=when)


class WrapUpFixtureMixin:
    @classmethod
    def setUpTestData(cls):
        cls.player = User.objects.create_user("wrapup-player")
        cls.game_master = User.objects.create_user("wrapup-gm")
        cls.other = User.objects.create_user("wrapup-other")
        cls.currency = CurrencyMap.objects.create(name="Coins")
        cls.pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        cls.lineage = Lineage.objects.create(name_de="Human")
        cls.campaign = Campaign.objects.create(
            name="GM table",
            created_by=cls.game_master,
            world_extension=Extension.objects.create(
                name_de="World", identifier="wrapup-world", type="w"
            ),
            epoch_extension=Extension.objects.create(
                name_de="Epoch", identifier="wrapup-epoch", type="e"
            ),
            currency_map=cls.currency,
        )
        cls.ash = cls.character("Ash", cls.player)
        cls.birch = cls.character("Birch", cls.player)
        cls.gm_npc = cls.character("Innkeeper", cls.game_master)
        cls.stranger = cls.character("Stranger", cls.other)

    @classmethod
    def character(cls, name, user):
        return Character.objects.create(
            name=name,
            pronoun=cls.pronoun,
            lineage=cls.lineage,
            currency_map=cls.currency,
            created_by=user,
        )

    @classmethod
    def roll(cls, character, when, results, header=None, campaign=None):
        roll = Roll.objects.create(
            character=character,
            campaign=campaign,
            results_csv=results,
            header=header,
            minimum_roll=5,
        )
        backdate(roll, when)
        roll.refresh_from_db()
        return roll


class ActivityStatsTests(WrapUpFixtureMixin, TestCase):
    """Year at the table and dice for a known fixture (local time Europe/Berlin)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        roll = cls.roll
        # Mon, ISO week 2: one success (an exploding 6), one fail.
        cls.first = roll(cls.ash, local(1, 6, 20), "6,3", "Shoot")
        # Wed, week 2, at night: three fails.
        roll(cls.ash, local(1, 8, 23, 30), "2,1,3", "Shoot")
        # Tue, week 3, 02:10: the latest roll of the day, two successes, one crit.
        cls.latest = roll(cls.ash, local(1, 14, 2, 10), "11,5", "Dodge")
        # Mon, week 4, 22:15 (night from 22:00 on): one fail.
        roll(cls.ash, local(1, 20, 22, 15), "4", "Shoot")
        # Sat 1 Feb 00:30 local is 31 Jan in UTC: counts for February, week 5.
        roll(cls.ash, local(2, 1, 0, 30), "5", "Sneak")
        # Sat, week 11, another character: two successes, then four fails.
        roll(cls.birch, local(3, 15, 10), "5,5", "Sneak")
        cls.cursed = roll(cls.birch, local(3, 15, 12), "1,2,1,1", "Dodge")
        cls.last = cls.cursed
        # Outside the year in local time.
        roll(cls.ash, local(12, 31, 23, 59, year=2024), "6,6,6,6,6")
        roll(cls.ash, local(1, 1, 0, 0, year=2026), "6,6,6,6,6")
        # Someone else's roll.
        roll(cls.stranger, local(1, 6, 21), "6,6,6,6,6")

    def rolls(self):
        return Roll.objects.filter(
            character__created_by=self.player,
            created_at__gte=START,
            created_at__lt=END,
        )

    def test_table_year_counts_rolls_per_local_month_and_weekday(self):
        year = table_year(self.rolls(), 2025, TZ)

        self.assertEqual(year.months, [4, 1, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0])
        self.assertEqual(year.weekdays, [2, 1, 1, 0, 0, 3, 0])
        self.assertEqual(year.busiest_month, 1)
        self.assertEqual(year.favourite_weekday, 5)
        self.assertEqual(year.play_days, 6)
        self.assertEqual(year.longest_week_streak, 4)

    def test_table_year_finds_first_last_and_latest_roll(self):
        year = table_year(self.rolls(), 2025, TZ)

        self.assertEqual(year.first_roll, self.first)
        self.assertEqual(year.last_roll, self.last)
        self.assertEqual(year.latest_roll, self.latest)

    def test_table_year_shares_of_night_and_weekend_rolls(self):
        year = table_year(self.rolls(), 2025, TZ)

        self.assertAlmostEqual(year.night_share, 4 / 7)
        self.assertAlmostEqual(year.weekend_share, 3 / 7)

    def test_table_year_bars_are_relative_to_the_maximum(self):
        year = table_year(self.rolls(), 2025, TZ)

        self.assertEqual(year.month_bars[0], (datetime(2025, 1, 1).date(), 4, 100))
        self.assertEqual(year.month_bars[2][1:], (2, 50))
        self.assertEqual(len(year.weekday_bars), 7)
        self.assertEqual(year.weekday_bars[5][1:], (3, 100))
        with translation.override("en"):
            self.assertEqual(str(year.favourite_weekday_name), "Saturday")

    def test_table_year_without_rolls_is_empty(self):
        year = table_year(Roll.objects.none(), 2025, TZ)

        self.assertEqual(year.months, [0] * 12)
        self.assertEqual(year.play_days, 0)
        self.assertIsNone(year.busiest_month)
        self.assertIsNone(year.favourite_weekday)
        self.assertIsNone(year.latest_roll)
        self.assertEqual(year.night_share, 0.0)
        self.assertEqual(year.month_bars[0][2], 0)

    def test_dice_stats_sum_dice_successes_crits_and_exploded(self):
        dice = dice_stats(self.rolls(), [0.1, 0.3, 0.5, 0.7])

        self.assertEqual(dice.dice, 15)
        self.assertEqual(dice.successes, 6)
        self.assertAlmostEqual(dice.success_rate, 0.4)
        self.assertEqual(dice.luck_percentile, 50)
        self.assertEqual(dice.crits, 1)
        self.assertEqual(dice.exploded, 2)

    def test_dice_stats_top_headers_and_cursed_roll(self):
        dice = dice_stats(self.rolls(), [])

        self.assertEqual(dice.top_headers, [("Shoot", 3), ("Dodge", 2), ("Sneak", 2)])
        self.assertEqual(dice.cursed_roll, self.cursed)
        self.assertIsNone(dice.luck_percentile)

    def test_dice_stats_without_enough_rolls_has_no_luck_percentile(self):
        dice = dice_stats(self.rolls().filter(pk=self.first.pk), [0.1, 0.9])

        self.assertEqual(dice.dice, 2)
        self.assertIsNone(dice.luck_percentile)
        self.assertIsNone(dice.cursed_roll)

    def test_dice_stats_without_rolls(self):
        dice = dice_stats(Roll.objects.none(), [0.5])

        self.assertEqual(dice.dice, 0)
        self.assertIsNone(dice.success_rate)
        self.assertEqual(dice.top_headers, [])
        self.assertIsNone(dice.cursed_roll)


class LongestWeekStreakTests(SimpleTestCase):
    def test_counts_consecutive_iso_weeks(self):
        days = [
            local(1, 6).date(),
            local(1, 12).date(),  # Sunday, same week
            local(1, 13).date(),
            local(2, 3).date(),  # gap of one week
            local(2, 10).date(),
        ]

        self.assertEqual(longest_week_streak(days), 2)

    def test_crosses_the_year_boundary(self):
        days = [local(12, 29, year=2025).date(), local(1, 5, year=2026).date()]

        self.assertEqual(longest_week_streak(days), 2)

    def test_empty(self):
        self.assertEqual(longest_week_streak([]), 0)


class GmTablesTests(WrapUpFixtureMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        roll, campaign = cls.roll, cls.campaign
        roll(cls.ash, local(1, 6, 20), "6", campaign=campaign)
        roll(cls.ash, local(1, 8, 20), "6", campaign=campaign)
        roll(None, local(1, 8, 21), "6", campaign=campaign)  # foe
        roll(cls.gm_npc, local(1, 8, 22), "6", campaign=campaign)
        roll(cls.stranger, local(1, 6, 21), "6", campaign=campaign)
        roll(cls.stranger, local(12, 1, year=2024), "6", campaign=campaign)
        for amount, when in (
            (3, local(1, 6)),
            (2, local(1, 8)),
            (10, local(5, 1, year=2024)),
        ):
            award = CharacterReputationAward.objects.create(
                character=cls.ash, amount=amount, awarded_by=cls.game_master
            )
            backdate(award, when)

    def test_gm_tables_counts_the_game_masters_campaigns(self):
        gm = gm_tables(self.game_master, START, END, TZ)

        self.assertEqual(gm.campaigns, 1)
        self.assertEqual(gm.sessions, 2)
        self.assertEqual(gm.players_hosted, 2)
        self.assertEqual(gm.rolls, 5)
        self.assertEqual(gm.rolls_by_others, 3)
        self.assertEqual(gm.foe_rolls, 1)
        self.assertEqual(gm.own_rolls, 1)
        self.assertEqual(gm.reputation_awarded, 5)

    def test_gm_tables_is_none_without_own_campaigns_with_rolls(self):
        self.assertIsNone(gm_tables(self.player, START, END, TZ))
        self.assertIsNone(
            gm_tables(self.game_master, END, datetime(2027, 1, 1, tzinfo=TZ), TZ)
        )


class CreatorTests(WrapUpFixtureMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for name, user, when in (
            ("Elf", cls.player, local(3, 1)),
            ("Dwarf", cls.player, local(4, 1)),
            ("Orc", cls.player, local(4, 1, year=2024)),
            ("Gnome", cls.other, local(4, 1)),
        ):
            backdate(Lineage.objects.create(name_de=name, created_by=user), when)
        board = Board.objects.create(name="General", language="en")
        thread = Thread.objects.create(board=board, name="Hello", created_by=cls.player)
        backdate(thread, local(5, 1))
        for _ in range(3):
            post = Post.objects.create(thread=thread, text="Hi", created_by=cls.player)
            backdate(post, local(5, 1))
        table = Table.objects.create(name="Table", campaign=cls.campaign)
        backdate(table, local(1, 1))
        for kind in ("map", "token", "token", "measure"):
            obj = TableObject.objects.create(
                table=table, kind=kind, created_by=cls.player
            )
            backdate(obj, local(6, 1))

    def test_creator_counts_creations_of_the_year_in_fixed_order(self):
        result = creator(self.player, START, END)

        self.assertEqual(
            [(line.key, line.count) for line in result.lines],
            [
                ("homebrew_lineage", 2),
                ("forum_thread", 1),
                ("forum_post", 3),
                ("table_object:map", 1),
                ("table_object:token", 2),
            ],
        )

    def test_creator_line_text_has_the_count(self):
        with translation.override("en"):
            self.assertEqual(CreatorLine("homebrew_spell", 3).text, "3 homebrew spells")
            self.assertEqual(
                CreatorLine("table_object:token", 1).text,
                "1 token placed on the table",
            )

    def test_creator_is_none_without_creations(self):
        self.assertIsNone(creator(self.game_master, START, END))

    def test_creator_runs_two_queries(self):
        with self.assertNumQueries(2):
            creator(self.player, START, END)


class CreatorCopiesTests(WrapUpFixtureMixin, TestCase):
    """Plots and table objects made automatically for the user are no creations."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        when = local(6, 1)

        def campaign(name, user):
            return Campaign.objects.create(
                name=name,
                created_by=user,
                world_extension=cls.campaign.world_extension,
                epoch_extension=cls.campaign.epoch_extension,
                currency_map=cls.currency,
            )

        def plot(user, campaign=None):
            return Plot.objects.create(
                name="The Heist",
                player_abstract="A job.",
                gm_description="The vault is empty.",
                epoch_extension=cls.campaign.epoch_extension,
                world_extension=cls.campaign.world_extension,
                created_by=user,
                campaign=campaign,
            )

        # A stub plot for a campaign without one.
        Plot.objects.create_stub(campaign("Stub campaign", cls.player))
        # An own plot, published as a master.
        cls.own_plot = plot(cls.player, campaign("Own campaign", cls.player))
        cls.own_plot.make_master(cls.player)
        # Adopting someone else's master plot with its table.
        master = plot(cls.other)
        master_table = Table.objects.create(name="Vault", plot=master)
        for kind in ("map", "note"):
            TableObject.objects.create(
                table=master_table, kind=kind, created_by=cls.other
            )
        adopted = campaign("Adopted campaign", cls.player)
        master.clone(campaign=adopted, owner=cls.player)
        clone_plot_table(master, adopted, created_by=cls.player)
        # A new table with its default layout, and a token placed an hour later.
        seeded = Table.objects.create(name="Seeded", campaign=adopted)
        seed_default_table(seeded, cls.player)

        Plot.objects.update(created_at=when)
        Table.objects.update(created_at=when)
        TableObject.objects.update(created_at=when + timedelta(seconds=1))
        placed = TableObject.objects.create(
            table=seeded, kind="token", created_by=cls.player
        )
        backdate(placed, when + timedelta(hours=1))

    def test_fixture_has_automatic_copies(self):
        self.assertEqual(Plot.objects.filter(created_by=self.player).count(), 4)
        self.assertGreater(
            TableObject.objects.filter(created_by=self.player).count(), 3
        )

    def test_creator_counts_only_the_written_plot_and_the_placed_object(self):
        result = creator(self.player, START, END)

        self.assertEqual(
            [(line.key, line.count) for line in result.lines],
            [("plot", 1), ("table_object:token", 1)],
        )


class CreatorTableTests(SimpleTestCase):
    def test_every_counted_model_has_creator_and_timestamp(self):
        for key, model in CREATOR_MODELS:
            with self.subTest(key):
                fields = {field.name for field in model._meta.get_fields()}
                self.assertLessEqual({"created_by", "created_at"}, fields)

    def test_every_line_has_a_text(self):
        keys = [key for key, _model in CREATOR_MODELS]
        keys += [f"table_object:{kind}" for kind in TABLE_OBJECT_KINDS]

        self.assertEqual(set(keys), set(CREATOR_TEXTS))


def neutral_wrapup(**changes):
    """A WrapUp that earns no title; ``changes`` replace whole chapters."""
    wrapup = {
        "hero": SimpleNamespace(rolls=100, characters_played=2),
        "table_year": SimpleNamespace(night_share=0.3, weekend_share=0.3),
        "dice": SimpleNamespace(success_rate=0.5, crit_rate=0.05, explode_rate=0.2),
        "cast": SimpleNamespace(
            top=[
                SimpleNamespace(character=SimpleNamespace(name="Ash"), rolls=60),
                SimpleNamespace(character=SimpleNamespace(name="Birch"), rolls=40),
            ]
        ),
        "tables": SimpleNamespace(gm=None),
        "creator": None,
    }
    wrapup.update(changes)
    return SimpleNamespace(**wrapup)


COMMUNITY = SimpleNamespace(
    success_rates=[0.3, 0.35, 0.4, 0.45, 0.5, 0.5, 0.55, 0.6, 0.65, 0.7],
    crit_rates=[0.01, 0.02, 0.03, 0.04, 0.05, 0.05, 0.06, 0.07, 0.08, 0.2],
    explode_rates=[0.1, 0.12, 0.14, 0.16, 0.2, 0.2, 0.22, 0.24, 0.26, 0.5],
)


def title_keys(wrapup):
    return [title.key for title in titles(wrapup, COMMUNITY).titles]


class TitleRuleTests(SimpleTestCase):
    def test_neutral_wrapup_is_an_adventurer(self):
        self.assertEqual(title_keys(neutral_wrapup()), ["adventurer"])

    def test_game_master_without_own_rolls_falls_back_to_game_master(self):
        wrapup = neutral_wrapup(
            hero=SimpleNamespace(rolls=0, characters_played=0),
            table_year=None,
            dice=None,
            cast=SimpleNamespace(top=[]),
            tables=SimpleNamespace(
                gm=SimpleNamespace(sessions=2, rolls=5, own_rolls=0)
            ),
        )

        result = titles(wrapup, COMMUNITY).titles

        self.assertEqual([title.key for title in result], ["game_master"])
        with translation.override("en"):
            self.assertEqual(
                result[0].reason(True, "Sven"), "Sessions run at your tables: 2."
            )

    def test_player_who_also_runs_tables_falls_back_to_adventurer(self):
        wrapup = neutral_wrapup(
            tables=SimpleNamespace(gm=SimpleNamespace(sessions=2, rolls=5, own_rolls=0))
        )

        self.assertEqual(title_keys(wrapup), ["adventurer"])

    def test_each_rule_matches_its_fixture(self):
        dice = {"success_rate": 0.5, "crit_rate": 0.05, "explode_rate": 0.2}
        fixtures = {
            "night_owl": {
                "table_year": SimpleNamespace(night_share=0.45, weekend_share=0.3)
            },
            "weekend_warrior": {
                "table_year": SimpleNamespace(night_share=0.01, weekend_share=0.5)
            },
            "exploder": {"dice": SimpleNamespace(**{**dice, "explode_rate": 0.5})},
            "crit_magnet": {"dice": SimpleNamespace(**{**dice, "crit_rate": 0.2})},
            "cursed_soul": {"dice": SimpleNamespace(**{**dice, "success_rate": 0.3})},
            "loyal_companion": {
                "cast": SimpleNamespace(
                    top=[
                        SimpleNamespace(character=SimpleNamespace(name="Ash"), rolls=95)
                    ]
                )
            },
            "ensemble_cast": {"hero": SimpleNamespace(rolls=100, characters_played=4)},
            "storyteller": {
                "tables": SimpleNamespace(
                    gm=SimpleNamespace(sessions=3, rolls=150, own_rolls=10)
                )
            },
            "worldbuilder": {
                "creator": SimpleNamespace(
                    count=lambda keys: 5 if "wiki_page" in keys else 0
                )
            },
        }
        self.assertEqual(set(fixtures), {rule.key for rule in TITLE_RULES})
        for key, changes in fixtures.items():
            with self.subTest(key):
                self.assertEqual(title_keys(neutral_wrapup(**changes)), [key])

    def test_share_titles_need_enough_rolls(self):
        wrapup = neutral_wrapup(
            hero=SimpleNamespace(rolls=10, characters_played=1),
            table_year=SimpleNamespace(night_share=1.0, weekend_share=1.0),
            cast=SimpleNamespace(
                top=[SimpleNamespace(character=SimpleNamespace(name="Ash"), rolls=10)]
            ),
        )

        self.assertEqual(title_keys(wrapup), ["adventurer"])

    def test_storyteller_needs_more_gm_rolls_than_player_rolls(self):
        wrapup = neutral_wrapup(
            tables=SimpleNamespace(
                gm=SimpleNamespace(sessions=3, rolls=90, own_rolls=10)
            )
        )

        self.assertEqual(title_keys(wrapup), ["adventurer"])

    def test_storyteller_needs_sessions(self):
        wrapup = neutral_wrapup(
            tables=SimpleNamespace(
                gm=SimpleNamespace(sessions=2, rolls=150, own_rolls=0)
            )
        )

        self.assertEqual(title_keys(wrapup), ["adventurer"])

    def test_rate_titles_need_more_rolls(self):
        wrapup = neutral_wrapup(
            hero=SimpleNamespace(rolls=RATE_TITLE_MIN_ROLLS - 1, characters_played=2),
            dice=SimpleNamespace(success_rate=0.3, crit_rate=0.2, explode_rate=0.5),
            cast=SimpleNamespace(
                top=[SimpleNamespace(character=SimpleNamespace(name="Ash"), rolls=25)]
            ),
        )

        self.assertEqual(title_keys(wrapup), ["adventurer"])

    def test_titles_are_sorted_by_priority_and_capped(self):
        wrapup = neutral_wrapup(
            hero=SimpleNamespace(rolls=100, characters_played=6),
            table_year=SimpleNamespace(night_share=0.5, weekend_share=0.8),
            dice=SimpleNamespace(success_rate=0.5, crit_rate=0.2, explode_rate=0.5),
            tables=SimpleNamespace(
                gm=SimpleNamespace(sessions=3, rolls=150, own_rolls=0)
            ),
        )

        self.assertEqual(
            title_keys(wrapup), ["storyteller", "crit_magnet", "exploder", "night_owl"]
        )

    def test_reason_for_owner_and_visitor(self):
        title = Title("night_owl", "gi-lorc-owl", {"share": 41})

        with translation.override("en"):
            self.assertEqual(str(title.name), "Night Owl")
            self.assertEqual(
                title.reason(True, "Sven"),
                "41 % of your rolls happened between 22:00 and 04:00.",
            )
            self.assertEqual(
                title.reason(False, "Sven"),
                "41 % of Sven's rolls happened between 22:00 and 04:00.",
            )

    def test_every_reason_formats_with_its_params(self):
        wrapup = neutral_wrapup(
            hero=SimpleNamespace(rolls=100, characters_played=6),
            table_year=SimpleNamespace(night_share=0.5, weekend_share=0.8),
            dice=SimpleNamespace(success_rate=0.3, crit_rate=0.2, explode_rate=0.5),
            cast=SimpleNamespace(
                top=[SimpleNamespace(character=SimpleNamespace(name="Ash"), rolls=95)]
            ),
            tables=SimpleNamespace(
                gm=SimpleNamespace(sessions=3, rolls=150, own_rolls=0)
            ),
            creator=SimpleNamespace(count=lambda keys: 7),
        )
        matched = [
            Title(rule.key, rule.icon, params)
            for rule in TITLE_RULES
            if (params := rule.match(wrapup, COMMUNITY)) is not None
        ]
        matched.append(Title(ADVENTURER.key, ADVENTURER.icon, {}))
        matched.append(Title(GAME_MASTER.key, GAME_MASTER.icon, {"sessions": 2}))

        self.assertEqual(len(matched), len(TITLE_RULES) + 2)
        with translation.override("en"):
            for title in matched:
                with self.subTest(title.key):
                    self.assertNotIn("%", title.reason(True, "Sven").replace(" % ", ""))
                    self.assertIn("Sven", title.reason(False, "Sven"))

    def test_title_icons_exist_in_the_bundled_game_icons(self):
        css = (
            Path(settings.BASE_DIR)
            / "apps/characters/static/vendor/game-icons/gameicons.css"
        ).read_text()

        for rule in (*TITLE_RULES, ADVENTURER, GAME_MASTER):
            with self.subTest(rule.key):
                self.assertIn(f".{rule.icon}:", css)
