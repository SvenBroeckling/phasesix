from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch

from django.contrib.auth.models import User
from django.contrib.staticfiles import finders
from django.core.cache import cache
from django.db import connection
from django.templatetags.static import static
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign, Roll
from apps.characters.models import (
    Character,
    CharacterReputationAward,
    CharacterTemplate,
    Pronoun,
)
from apps.portal.wrapup import (
    WRAPUP_ART,
    WRAPUP_CTA_ART,
    WRAPUP_DEFAULT_ART,
    WRAPUP_RELEASE,
    WRAPUP_TIME_ZONE,
    WRAPUP_VERSION,
    banner_wrapup_year,
    latest_wrapup_year,
    percentile,
    platform_wrapup,
    user_wrapup,
    user_wrapup_years,
    wrapup_art,
    wrapup_cta_art,
    wrapup_years,
    year_bounds,
)
from apps.portal.wrapup.base import CURRENT_YEAR_TIMEOUT, PAST_YEAR_TIMEOUT
from apps.rules.models import Extension, Lineage, Template, TemplateCategory

YEAR = 2025


def local(*args):
    return datetime(*args, tzinfo=WRAPUP_TIME_ZONE)


class WrapUpBaseTests(TestCase):
    def test_years_are_local_and_released_on_the_release_day(self):
        start, end = year_bounds(2025)

        # Half open, in local time.
        self.assertEqual(start, local(2025, 1, 1))
        self.assertEqual(end, local(2026, 1, 1))
        self.assertEqual(start.utcoffset().total_seconds(), 3600)
        self.assertEqual(WRAPUP_RELEASE, (11, 25))
        for moment, latest in (
            # Local midnight: 23:00 UTC on 24 November.
            ((2026, 11, 24, 23, 59), 2025),
            ((2026, 11, 25, 0, 0), 2026),
            ((2026, 12, 31, 23, 59), 2026),
            ((2027, 1, 1, 0, 0), 2026),
            ((2027, 1, 31, 23, 59), 2026),
            ((2027, 2, 1, 0, 0), 2026),
            ((2027, 11, 24, 23, 59), 2026),
            ((2027, 11, 25, 0, 0), 2027),
        ):
            with (
                self.subTest(moment=moment),
                patch("django.utils.timezone.now", return_value=local(*moment)),
            ):
                self.assertEqual(latest_wrapup_year(), latest)
        # From the latest back to 2023.
        self.assertEqual(wrapup_years(date(2026, 11, 25)), [2026, 2025, 2024, 2023])
        self.assertEqual(wrapup_years(date(2024, 6, 1)), [2023])

    def test_every_mapped_artwork_exists(self):
        paths = {*WRAPUP_ART.values(), *WRAPUP_CTA_ART.values(), WRAPUP_DEFAULT_ART}

        for path in paths:
            with self.subTest(path=path):
                self.assertIsNotNone(finders.find(path))
        # Art falls back to the default, not to another year.
        self.assertEqual(wrapup_art(2024), "img/wrapup_2024.jpg")
        self.assertEqual(wrapup_art(2031), WRAPUP_DEFAULT_ART)
        self.assertEqual(wrapup_cta_art(2031), WRAPUP_DEFAULT_ART)


class WrapUpFixtureMixin:
    """A player with five rolls in 2025 in a private and a public campaign.

    Rolls (2025 unless noted):

    - A "12,12,12" Alpha, private campaign, 1 Jan 00:30 local (still 2024 in UTC)
    - B "8,8" Beta, public campaign, 10 Mar
    - C "11,3" Gamma, no campaign, 10 Mar
    - D "1,1,1,2" Alpha, private campaign, 1 Jun 10:00
    - E "1,1,1,1,1" Beta, public campaign, 1 Jun 20:00
    - outside the year: 31 Dec 2024 23:59 and 1 Jan 2026 00:00 local
    - a rival's roll in the private campaign, a plot NPC's roll in the public one

    The player also owns a copied plot NPC and a copy of Delta from 2025,
    which are no new characters.
    """

    @classmethod
    def setUpTestData(cls):
        cls.player = User.objects.create_user("wrapup-player")
        cls.visitor = User.objects.create_user("wrapup-visitor")
        cls.game_master = User.objects.create_user("wrapup-gm")
        cls.rival = User.objects.create_user("wrapup-rival")
        currency = CurrencyMap.objects.create(name="Coins")
        cls.world = Extension.objects.create(
            name_de="Wrapup World", identifier="wrapup-world", type="w"
        )
        epoch = Extension.objects.create(
            name_de="Wrapup Epoch", identifier="wrapup-epoch", type="e"
        )

        def campaign(name, **kwargs):
            return Campaign.objects.create(
                name=name,
                created_by=cls.game_master,
                world_extension=cls.world,
                epoch_extension=epoch,
                currency_map=currency,
                **kwargs,
            )

        cls.private = campaign(
            "Private table", visibility=Campaign.Visibility.PARTICIPANTS
        )
        cls.public = campaign("Public table", may_appear_on_start_page=True)
        Campaign.objects.filter(pk=cls.private.pk).update(created_at=local(2025, 1, 1))
        Campaign.objects.filter(pk=cls.public.pk).update(created_at=local(2024, 1, 1))
        pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        cls.human = Lineage.objects.create(name_de="Human")
        cls.elf = Lineage.objects.create(name_de="Elf")

        def character(name, created_at, user=cls.player, lineage=cls.human, **kw):
            obj = Character.objects.create(
                name=name,
                pronoun=pronoun,
                lineage=lineage,
                currency_map=currency,
                created_by=user,
                **kw,
            )
            Character.objects.filter(pk=obj.pk).update(created_at=created_at)
            # Character pages and cards look up the epoch.
            obj.extensions.add(epoch)
            return obj

        cls.alpha = character("Alpha", local(2025, 1, 1), campaign=cls.private)
        cls.beta = character("Beta", local(2025, 2, 1), campaign=cls.public)
        cls.gamma = character("Gamma", local(2024, 5, 1))
        cls.delta = character("Delta", local(2025, 8, 1), lineage=cls.elf)
        cls.alpha.extensions.add(cls.world)
        cls.delta.extensions.add(cls.world)
        cls.rival_hero = character(
            "Rival", local(2024, 1, 1), user=cls.rival, campaign=cls.private
        )
        cls.npc = character(
            "Innkeeper",
            local(2024, 1, 1),
            user=cls.game_master,
            plot=cls.public.get_or_create_plot(),
        )
        copies = [
            character(
                "Adopted Innkeeper",
                local(2025, 9, 1),
                lineage=cls.elf,
                plot=cls.public.get_or_create_plot(),
                cloned_from=cls.npc,
            ),
            character(
                "Delta Copy", local(2025, 9, 2), lineage=cls.elf, cloned_from=cls.delta
            ),
        ]
        for copy in copies:
            copy.extensions.add(cls.world)

        def roll(who, dice, when, campaign=None):
            obj = Roll.objects.create(
                campaign=campaign, character=who, header="Roll", results_csv=dice
            )
            Roll.objects.filter(pk=obj.pk).update(created_at=when)
            return obj

        cls.roll_a = roll(cls.alpha, "12,12,12", local(2025, 1, 1, 0, 30), cls.private)
        cls.roll_b = roll(cls.beta, "8,8", local(2025, 3, 10, 19), cls.public)
        cls.roll_c = roll(cls.gamma, "11,3", local(2025, 3, 10, 21))
        cls.roll_d = roll(cls.alpha, "1,1,1,2", local(2025, 6, 1, 10), cls.private)
        cls.roll_e = roll(cls.beta, "1,1,1,1,1", local(2025, 6, 1, 20), cls.public)
        roll(cls.gamma, "12,12,12,12", local(2024, 12, 31, 23, 59))
        roll(cls.gamma, "12,12,12,12", local(2026, 1, 1, 0, 0))
        cls.rival_roll = roll(
            cls.rival_hero, "12,12,12,12,12", local(2025, 4, 1), cls.private
        )
        cls.npc_roll = roll(cls.npc, "10,10,10,10", local(2025, 4, 2), cls.public)

        def award(amount, when):
            obj = CharacterReputationAward.objects.create(
                character=cls.alpha, amount=amount, reason=f"Award {amount}"
            )
            CharacterReputationAward.objects.filter(pk=obj.pk).update(created_at=when)
            return obj

        cls.big_award = award(5, local(2025, 5, 1))
        award(2, local(2025, 6, 1))
        award(10, local(2024, 6, 1))
        CharacterTemplate.objects.create(
            character=cls.alpha,
            template=Template.objects.create(
                name_de="Smithing",
                category=TemplateCategory.objects.create(name_de="Crafts"),
            ),
        )
        CharacterTemplate.objects.filter(character=cls.alpha).update(
            created_at=local(2025, 7, 1)
        )

    def setUp(self):
        cache.clear()

    def url(self, user=None, year=YEAR):
        return reverse(
            "portal:wrapup", kwargs={"pk": (user or self.player).pk, "year": year}
        )


class UserWrapUpTests(WrapUpFixtureMixin, TestCase):
    def test_player_wrapup_counts_the_local_year(self):
        wrapup = user_wrapup(self.player, YEAR)

        # Only rolls inside the local year count.
        hero = wrapup.hero
        self.assertEqual(hero.rolls, 5)
        self.assertEqual(hero.dice, 16)
        self.assertEqual(hero.play_days, 3)
        self.assertEqual(hero.characters_played, 3)
        self.assertEqual(
            hero.member_since,
            self.player.date_joined.astimezone(WRAPUP_TIME_ZONE).date(),
        )

        # The cast ranks characters by rolls.
        cast = wrapup.cast
        self.assertEqual(
            [(m.character, m.rolls, m.play_days) for m in cast.top],
            [(self.alpha, 2, 2), (self.beta, 2, 2), (self.gamma, 1, 1)],
        )
        self.assertAlmostEqual(cast.top[0].success_rate, 3 / 7)
        self.assertEqual(cast.top[0].world, self.world)
        self.assertIsNone(cast.top[1].world)
        # New characters leave out plot NPCs and copies.
        self.assertEqual(cast.new_characters, 3)
        self.assertEqual(cast.lineage_mix, [(self.human, 2), (self.elf, 1)])
        self.assertEqual(cast.world_mix, [(self.world, 2)])
        self.assertEqual(cast.reputation, 7)
        self.assertEqual(cast.biggest_award, self.big_award)
        self.assertEqual(cast.templates_learned, 1)
        self.assertEqual(cast.quirks_gained, 0)
        self.assertEqual(cast.body_modifications, 0)

        # Records use every roll once and fall back to the next best.
        records = wrapup.records
        self.assertEqual(
            [(r.key, r.roll, r.value) for r in records.records],
            [
                ("total_sum", self.roll_a, 36),
                # A has the most successes too; B is the next best.
                ("successes_count", self.roll_b, 2),
                ("crit_count", self.roll_c, 1),
                # Every roll with exploded dice is taken: no record.
                ("highest_single_roll", self.roll_d, 2),
            ],
        )
        self.assertEqual(
            (records.worst.key, records.worst.roll, records.worst.value),
            ("fails_count", self.roll_e, 5),
        )
        self.assertTrue(records.worst.is_worst)
        with translation.override("en"):
            self.assertEqual(str(records.records[0].label), "Highest total")

        # The played campaigns by rolls.
        self.assertEqual(
            [(entry.campaign, entry.rolls) for entry in wrapup.tables.played],
            [(self.private, 2), (self.public, 2)],
        )
        self.assertIsNone(wrapup.tables.gm)

        table_year = wrapup.table_year
        self.assertEqual(table_year.play_days, 3)
        self.assertEqual(table_year.months[:6], [1, 0, 2, 0, 0, 2])
        self.assertEqual(table_year.first_roll, self.roll_a)
        self.assertEqual(table_year.last_roll, self.roll_e)
        self.assertEqual(table_year.latest_roll, self.roll_a)
        self.assertEqual(wrapup.dice.dice, 16)
        self.assertEqual(wrapup.dice.cursed_roll, self.roll_e)
        # The player is the only one with enough rolls to be ranked.
        self.assertEqual(wrapup.dice.luck_percentile, 0)
        self.assertEqual([t.key for t in wrapup.titles.titles], ["adventurer"])

    def test_game_master_gets_gm_tables_and_the_storyteller_title(self):
        wrapup = user_wrapup(self.game_master, YEAR)

        gm = wrapup.tables.gm
        self.assertEqual(gm.campaigns, 2)
        self.assertEqual(gm.sessions, 5)
        self.assertEqual(gm.players_hosted, 2)
        self.assertEqual(gm.rolls, 6)
        self.assertEqual(gm.rolls_by_others, 5)
        self.assertEqual(gm.own_rolls, 1)
        # The campaign's automatic stub plot is no creation.
        self.assertIsNone(wrapup.creator)
        self.assertEqual([t.key for t in wrapup.titles.titles], ["storyteller"])
        # The plot NPC's roll counts, but the NPC is not in the cast.
        self.assertEqual(wrapup.hero.rolls, 1)
        self.assertEqual(wrapup.cast.top, [])
        self.assertEqual(wrapup.records.records[0].roll, self.npc_roll)

    def test_users_without_own_rolls_get_only_their_gm_tables(self):
        wrapup = user_wrapup(self.visitor, YEAR)

        self.assertFalse(wrapup.has_rolls)
        self.assertEqual(wrapup.hero.dice, 0)
        self.assertEqual(wrapup.cast.top, [])
        self.assertEqual(wrapup.records.records, [])
        self.assertIsNone(wrapup.records.worst)
        self.assertEqual(wrapup.tables.played, [])
        self.assertIsNone(wrapup.table_year)
        self.assertIsNone(wrapup.dice)
        self.assertIsNone(wrapup.tables.gm)
        self.assertIsNone(wrapup.creator)
        self.assertIsNone(wrapup.titles)

        pure_gm = User.objects.create_user("wrapup-pure-gm")
        table = Campaign.objects.create(
            name="Pure GM table",
            created_by=pure_gm,
            world_extension=self.world,
            epoch_extension=self.private.epoch_extension,
            currency_map=self.private.currency_map,
        )
        for day in (1, 8, 15):
            roll = Roll.objects.create(
                campaign=table, character=self.rival_hero, results_csv="6"
            )
            Roll.objects.filter(pk=roll.pk).update(created_at=local(2025, 9, day))

        wrapup = user_wrapup(pure_gm, YEAR)

        self.assertFalse(wrapup.has_rolls)
        self.assertIsNone(wrapup.table_year)
        self.assertIsNone(wrapup.dice)
        self.assertEqual(wrapup.tables.gm.sessions, 3)
        self.assertEqual(wrapup.tables.gm.rolls_by_others, 3)
        self.assertEqual([t.key for t in wrapup.titles.titles], ["storyteller"])


class MemberSinceTests(WrapUpFixtureMixin, TestCase):
    def test_member_since_is_the_earlier_of_joining_and_the_profile(self):
        profile_created = self.player.profile.created_at
        for joined, expected in (
            # Accounts from before profiles existed got theirs later.
            (local(2023, 3, 1, 0, 30), date(2023, 3, 1)),
            (
                profile_created + timedelta(days=400),
                profile_created.astimezone(WRAPUP_TIME_ZONE).date(),
            ),
        ):
            with self.subTest(joined=joined):
                User.objects.filter(pk=self.player.pk).update(date_joined=joined)
                cache.clear()
                player = User.objects.select_related("profile").get(pk=self.player.pk)

                hero = user_wrapup(player, YEAR).hero

                self.assertEqual(hero.member_since, expected)


class UserWrapUpYearsTests(WrapUpFixtureMixin, TestCase):
    def test_years_with_own_rolls_or_rolls_at_own_tables(self):
        today = date(2026, 11, 25)

        # Local years: the player's rolls at 23:59 on 31 Dec 2024 and at
        # midnight on 1 Jan 2026 are no 2025 rolls.
        self.assertEqual(user_wrapup_years(self.player, today), [2026, 2025, 2024])
        # Before the release, the current year is left out.
        self.assertEqual(
            user_wrapup_years(self.player, date(2026, 11, 24)), [2025, 2024]
        )
        # A game master without characters of their own has their tables' years.
        self.assertEqual(user_wrapup_years(self.game_master, today), [2025])
        self.assertEqual(user_wrapup_years(self.rival, today), [2025])
        self.assertEqual(user_wrapup_years(self.visitor, today), [])

    def test_cached_per_user_and_latest_year(self):
        today = date(2026, 11, 25)
        key = f"wrapup:{WRAPUP_VERSION}:years:{self.player.pk}:2026"
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(user_wrapup_years(self.player, today), [2026, 2025, 2024])
        # Uncached: one query.
        self.assertEqual(len(ctx.captured_queries), 1)
        self.assertEqual(cache.get(key), {2026, 2025, 2024})

        # Cached: no query, and a new roll waits for the cache to expire.
        Roll.objects.filter(pk=self.roll_c.pk).update(created_at=local(2023, 5, 1))
        with self.assertNumQueries(0):
            self.assertEqual(user_wrapup_years(self.player, today), [2026, 2025, 2024])
        # Other users and other latest years have keys of their own.
        self.assertEqual(user_wrapup_years(self.rival, today), [2025])
        self.assertEqual(
            user_wrapup_years(self.player, date(2026, 11, 24)), [2025, 2024, 2023]
        )

        cache.delete(key)
        self.assertEqual(
            user_wrapup_years(self.player, today), [2026, 2025, 2024, 2023]
        )

    def test_cache_key_and_timeout_change_on_the_release_day(self):
        for moment, latest, timeout in (
            # Before the release, every listed year is over.
            ((2026, 11, 24, 23, 59), 2025, PAST_YEAR_TIMEOUT),
            # From the release day (local midnight) on, the latest year is
            # the current one and still running: a new key, a short timeout.
            ((2026, 11, 25, 0, 0), 2026, CURRENT_YEAR_TIMEOUT),
            ((2026, 12, 31, 23, 59), 2026, CURRENT_YEAR_TIMEOUT),
            ((2027, 1, 1, 0, 0), 2026, PAST_YEAR_TIMEOUT),
        ):
            with (
                self.subTest(moment=moment),
                patch("django.utils.timezone.now", return_value=local(*moment)),
                patch.object(cache, "set", wraps=cache.set) as cache_set,
            ):
                cache.clear()
                user_wrapup_years(self.player)

                cache_set.assert_called_once_with(
                    f"wrapup:{WRAPUP_VERSION}:years:{self.player.pk}:{latest}",
                    ANY,
                    timeout,
                )


class PlatformWrapUpTests(WrapUpFixtureMixin, TestCase):
    def test_community_wrapup(self):
        community = platform_wrapup(YEAR)

        self.assertEqual(community.rolls, 7)
        self.assertEqual(community.dice, 25)
        self.assertEqual(community.play_days, 5)
        self.assertEqual(community.characters_created, 3)
        self.assertEqual(community.campaigns_created, 1)
        self.assertEqual(community.busiest_day, date(2025, 3, 10))
        self.assertEqual(community.busiest_day_rolls, 2)
        self.assertEqual(community.top_lineage, self.human)
        self.assertEqual(community.top_world, self.world)

        # Community records leave out private campaigns.
        rolls = [record.roll for record in community.records]
        self.assertNotIn(self.rival_roll, rolls)
        self.assertNotIn(self.roll_a, rolls)
        self.assertEqual(community.records[0].key, "total_sum")
        self.assertEqual(community.records[0].roll, self.npc_roll)
        self.assertEqual(len(set(rolls)), len(rolls))

        # Only the player has LUCK_MIN_ROLLS rolls: 6 of 16 dice succeed.
        self.assertEqual(community.success_rates, [6 / 16])
        self.assertEqual(community.crit_rates, [4 / 16])
        self.assertEqual(community.explode_rates, [6 / 16])
        # The percentile counts values strictly below.
        self.assertEqual(percentile([0.1, 0.2, 0.3, 0.4], 0.3), 50)
        self.assertEqual(percentile([0.1, 0.2, 0.3, 0.4], 0.05), 0)
        self.assertIsNone(percentile([], 0.3))
        self.assertIsNone(percentile([0.1], None))


# The fixture's extensions have no images, so the campaign widget needs a thumbnail stand-in.
@patch(
    "apps.campaigns.models.get_thumbnail",
    new=Mock(return_value=SimpleNamespace(url="/static/campaign.png")),
)
class YearlyWrapUpViewTests(WrapUpFixtureMixin, TestCase):
    def test_owner_sees_every_roll_detail_and_campaign(self):
        self.client.force_login(self.player)

        # Before the 2026 release, so "other years" doesn't depend on the date.
        with patch("django.utils.timezone.now", return_value=local(2026, 11, 24, 12)):
            context = self.client.get(self.url()).context

        self.assertEqual(context["wrapup_user"], self.player)
        self.assertEqual(context["year"], YEAR)
        self.assertTrue(context["is_own"])
        self.assertEqual(context["wrapup"].hero.rolls, 5)
        self.assertEqual(context["community"].rolls, 7)
        self.assertTrue(context["art_url"].endswith("img/wrapup_2025.jpg"))
        # Only other released years in which the player rolled.
        self.assertEqual(context["other_years"], [2024])
        self.assertAlmostEqual(context["dice_share"], 16 / 25 * 100)
        self.assertTrue(
            {self.roll_a.pk, self.roll_b.pk, self.roll_c.pk, self.roll_d.pk}
            <= context["roll_detail_ids"]
        )
        self.assertEqual(
            [entry.campaign for entry in context["visible_played"]],
            [self.private, self.public],
        )
        self.assertEqual(context["hidden_played_count"], 0)
        self.assertTrue(
            {self.alpha.pk, self.beta.pk, self.gamma.pk}
            <= context["sheet_character_ids"]
        )

    def test_only_members_see_private_campaign_details(self):
        for viewer in (None, self.visitor, self.game_master):
            with self.subTest(viewer=viewer):
                self.client.logout()
                if viewer:
                    self.client.force_login(viewer)
                member = viewer == self.game_master

                context = self.client.get(self.url()).context

                self.assertFalse(context["is_own"])
                self.assertIsNone(context["dice_share"])
                ids = context["roll_detail_ids"]
                self.assertEqual(self.roll_a.pk in ids, member)
                self.assertEqual(self.roll_d.pk in ids, member)
                self.assertTrue({self.roll_b.pk, self.roll_c.pk, self.roll_e.pk} <= ids)
                self.assertEqual(
                    [entry.campaign for entry in context["visible_played"]],
                    [self.private, self.public] if member else [self.public],
                )
                self.assertEqual(context["hidden_played_count"], 0 if member else 1)
                characters = context["sheet_character_ids"]
                self.assertTrue({self.alpha.pk, self.beta.pk} <= characters)
                self.assertEqual(self.npc.pk in characters, member)
                # The year's rolls follow the privacy of their campaign.
                wrapup = context["wrapup"]
                self.assertEqual(wrapup.table_year.first_roll, self.roll_a)
                self.assertIn(wrapup.table_year.last_roll.pk, ids)
                self.assertIn(wrapup.dice.cursed_roll.pk, ids)

    def test_plot_npcs_link_their_sheet_only_for_those_who_may_open_it(self):
        for viewer, owner, may_open in (
            (self.visitor, self.game_master, False),
            (None, self.game_master, False),
            (self.game_master, self.game_master, True),
            # The NPC holds a community record on the player's page.
            (self.visitor, self.player, False),
            (self.player, self.player, False),
        ):
            with self.subTest(viewer=viewer, owner=owner):
                self.client.logout()
                if viewer:
                    self.client.force_login(viewer)

                context = self.client.get(
                    self.url(owner), headers={"accept-language": "en"}
                ).context

                # Its name and portrait show either way.
                self.assertEqual(context["deleted_character_ids"], set())
                self.assertEqual(
                    self.npc.pk in context["sheet_character_ids"], may_open
                )
                if owner == self.game_master:
                    # Titles are worded for the viewer.
                    ((title, reason),) = context["titles_display"]
                    self.assertEqual(title.key, "storyteller")
                    self.assertIn(
                        "your own tables" if viewer == owner else "Wrapup-gm's tables",
                        reason,
                    )

    def test_privacy_follows_campaign_changes_after_caching(self):
        self.client.force_login(self.player)
        self.client.get(self.url())
        self.client.force_login(self.visitor)

        def context():
            with (
                patch("apps.portal.wrapup.user.compute_user_wrapup") as compute_user,
                patch(
                    "apps.portal.wrapup.platform.compute_platform_wrapup"
                ) as compute_platform,
            ):
                context = self.client.get(self.url()).context
            compute_user.assert_not_called()
            compute_platform.assert_not_called()
            return context

        # Off the start page, the campaign's rolls, the community record of
        # the plot NPC among them, lose their details.
        Campaign.objects.filter(pk=self.public.pk).update(
            may_appear_on_start_page=False
        )
        ids = context()["roll_detail_ids"]
        for roll in (self.roll_b, self.roll_e, self.npc_roll):
            self.assertNotIn(roll.pk, ids)
        self.assertIn(self.roll_c.pk, ids)

        Campaign.objects.filter(pk=self.public.pk).update(
            visibility=Campaign.Visibility.PARTICIPANTS
        )
        played = context()
        self.assertEqual(played["visible_played"], [])
        self.assertEqual(played["hidden_played_count"], 2)

        # A deleted campaign is gone: neither shown nor counted as private.
        Campaign.objects.filter(pk=self.public.pk).update(
            visibility=Campaign.Visibility.PUBLIC, may_appear_on_start_page=True
        )
        Campaign.objects.filter(pk=self.public.pk).delete()
        deleted = context()
        self.assertEqual(
            [entry.campaign for entry in deleted["wrapup"].tables.played],
            [self.private],
        )
        self.assertEqual(deleted["visible_played"], [])
        self.assertEqual(deleted["hidden_played_count"], 1)
        self.assertNotIn(self.roll_b.pk, deleted["roll_detail_ids"])

    def test_cast_follows_character_changes_after_caching(self):
        self.client.get(self.url())
        Character.objects.filter(pk=self.alpha.pk).update(name="Alpha Renamed")
        Character.objects.filter(pk=self.beta.pk).delete()

        with patch("apps.portal.wrapup.user.compute_user_wrapup") as compute_user:
            response = self.client.get(self.url())
        compute_user.assert_not_called()

        # The deleted character has no card, not even a portrait on its
        # campaign's card, and the renamed one has its new name.
        wrapup = response.context["wrapup"]
        top = wrapup.cast.top
        self.assertEqual([member.character for member in top], [self.alpha, self.gamma])
        self.assertEqual(top[0].character.name, "Alpha Renamed")
        self.assertEqual(top[0].rolls, 2)
        self.assertEqual(
            [
                list(entry.campaign.character_set.all())
                for entry in wrapup.tables.played
            ],
            [[self.alpha, self.rival_hero], []],
        )
        self.assertContains(response, "Alpha Renamed")
        self.assertNotContains(response, "Beta")

    def test_padded_numbers_redirect_to_the_canonical_url(self):
        for path in (
            f"/portal/wrapup/{self.player.pk}/0{YEAR}",
            f"/portal/wrapup/0{self.player.pk}/{YEAR}",
        ):
            with self.subTest(path=path):
                response = self.client.get(f"{path}?utm=x")

                self.assertRedirects(response, f"{self.url()}?utm=x", status_code=301)
        self.assertEqual(self.client.get(self.url()).status_code, 200)

    def test_queries_are_bounded_on_a_cold_cache(self):
        with CaptureQueriesContext(connection) as queries:
            user_wrapup(self.player, YEAR)
            platform_wrapup(YEAR)

        # One query per statistic (45 today), independent of the number of rolls.
        self.assertLessEqual(len(queries), 46)
        for viewer in (self.player, self.visitor):
            with self.subTest(viewer=viewer):
                self.client.force_login(viewer)
                cache.clear()
                with CaptureQueriesContext(connection) as queries:
                    response = self.client.get(self.url())

                self.assertEqual(response.status_code, 200)
                # 57 today: the statistics plus session, privacy lookups, the
                # user's other years and rendering.
                self.assertLessEqual(len(queries), 58)


class ReleaseGatingTests(WrapUpFixtureMixin, TestCase):
    """The start-page banner and the profile links follow the calendar.

    The player has a roll on 1 Jan 2026 (local time); the visitor has none.
    """

    def at(self, *args):
        return patch("django.utils.timezone.now", return_value=local(*args))

    def test_index_shows_the_banner_only_in_season(self):
        url = reverse("portal:wrapup", kwargs={"pk": self.player.pk, "year": 2026})
        for moment, shown in (
            ((2026, 11, 25, 0, 0), True),
            ((2026, 12, 31, 23, 59), True),
            ((2027, 1, 1, 0, 0), True),
            ((2027, 1, 31, 23, 59), True),
            ((2026, 11, 24, 23, 59), False),
            ((2027, 2, 1, 0, 0), False),
        ):
            with self.subTest(moment=moment), self.at(*moment):
                self.client.force_login(self.player)

                response = self.client.get(reverse("index"))

                self.assertEqual(
                    response.context["wrapup_year"], 2026 if shown else None
                )
                if shown:
                    self.assertContains(response, url)
                    self.assertContains(response, static("img/wrapup_2026.jpg"))
                else:
                    self.assertNotContains(response, url)

        # The banner needs a roll in the year, and a user.
        with self.at(2026, 12, 1, 12):
            self.client.logout()
            self.assertIsNone(self.client.get(reverse("index")).context["wrapup_year"])
            self.client.force_login(self.visitor)
            self.assertIsNone(self.client.get(reverse("index")).context["wrapup_year"])
        with self.at(2025, 12, 1, 12):
            # A single roll in the year is enough.
            self.assertEqual(banner_wrapup_year(self.rival), 2025)
        with self.at(2024, 12, 1, 12):
            self.assertIsNone(banner_wrapup_year(self.rival))

    def test_current_year_opens_by_link_before_its_release(self):
        with self.at(2026, 11, 24, 23, 59):
            current = self.client.get(self.url(year=2026))
            future = self.client.get(self.url(year=2027))
            early = self.client.get(self.url(year=2022))
            unknown = self.client.get(
                reverse("portal:wrapup", kwargs={"pk": 999999, "year": 2025})
            )
            profile = self.client.get(self.player.profile.get_absolute_url())

        self.assertEqual(current.status_code, 200)
        self.assertEqual(future.status_code, 404)
        self.assertEqual(early.status_code, 404)
        self.assertEqual(unknown.status_code, 404)
        # Only years with rolls: the player's first roll is from 31 Dec 2024.
        self.assertEqual([year for year, _ in profile.context["wrapups"]], [2025, 2024])

        # From 25 November, the profile lists the year with its call-to-action art.
        with self.at(2026, 11, 25, 0, 0):
            profile = self.client.get(self.player.profile.get_absolute_url())
        wrapups = dict(profile.context["wrapups"])
        self.assertEqual(list(wrapups), [2026, 2025, 2024])
        self.assertEqual(
            wrapups[2024], static("img/profile_cta_images/profile_wrapup_2024.jpg")
        )
        self.assertEqual(
            wrapups[2026], static("img/profile_cta_images/profile_wrapup_2026.jpg")
        )
