from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import resolve, reverse
from django.utils import translation

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign, Roll
from apps.characters.models import Character, Pronoun
from apps.portal.models import Profile
from apps.portal.tests.test_wrapup import WrapUpFixtureMixin
from apps.rules.models import Extension, Lineage

BERLIN = ZoneInfo("Europe/Berlin")


@override_settings(COMPRESS_ENABLED=False)
@patch(
    "apps.campaigns.models.get_thumbnail",
    return_value=SimpleNamespace(url="/static/campaign.png"),
)
class WrapUpChapterTemplateTests(TestCase):
    """Render the WrapUp shell with hand-made chapter data, independent of the statistics."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="sven")
        Profile.objects.get_or_create(user=cls.owner)
        cls.visitor = User.objects.create_user(username="visitor")
        currency = CurrencyMap.objects.create(name="Coins")
        epoch = Extension.objects.create(
            name_de="Epoch", name_en="Epoch", identifier="wrapup-epoch", type="e"
        )
        world = Extension.objects.create(
            name_de="World",
            name_en="World",
            identifier="wrapup-world",
            type="w",
            fixed_epoch=epoch,
            currency_map=currency,
        )
        cls.lineage = Lineage.objects.create(name_de="Elf", name_en="Elf")
        pronoun = Pronoun.objects.create(
            nominative_de="they",
            dative_de="them",
            possessive_de="their",
            copula_verb_de="are",
        )
        cls.campaign = Campaign.objects.create(
            name="Secret Table",
            created_by=cls.owner,
            world_extension=world,
            epoch_extension=epoch,
            currency_map=currency,
        )
        cls.character = Character.objects.create(
            name="Brannoc",
            created_by=cls.owner,
            campaign=cls.campaign,
            lineage=cls.lineage,
            pronoun=pronoun,
            currency_map=currency,
        )
        cls.roll = Roll.objects.create(
            campaign=cls.campaign,
            character=cls.character,
            header="Desert Eagle",
            results_csv="12,9,3",
        )
        cls.public_roll = Roll.objects.create(
            character=cls.character, header="Perception", results_csv="1,2"
        )

    def wrapup_data(self, has_rolls=True):
        roll = self.roll
        record = SimpleNamespace(
            key="total_sum", value=24, roll=roll, label="Total sum", is_worst=False
        )
        worst = SimpleNamespace(
            key="fails_count",
            value=2,
            roll=self.public_roll,
            label="Most fails",
            is_worst=True,
        )
        hero = SimpleNamespace(
            member_since=date(2023, 3, 1),
            rolls=1234 if has_rolls else 0,
            dice=4321 if has_rolls else 0,
            play_days=12 if has_rolls else 0,
            characters_played=1 if has_rolls else 0,
        )
        month_bars = [
            (date(2025, m, 1), m * 3, m * 100 / 12 if m != 12 else 100)
            for m in range(1, 13)
        ]
        weekday_bars = [
            (label, i, i * 100 / 6)
            for i, label in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))
        ]
        late = datetime(2025, 6, 7, 0, 13, tzinfo=BERLIN)
        return SimpleNamespace(
            year=2025,
            has_rolls=has_rolls,
            hero=hero,
            table_year=SimpleNamespace(
                months=[m * 3 for m in range(1, 13)],
                weekdays=list(range(7)),
                play_days=12,
                busiest_month=12,
                favourite_weekday=6,
                longest_week_streak=4,
                first_roll=roll,
                last_roll=self.public_roll,
                latest_roll=SimpleNamespace(
                    id=roll.id, header=roll.header, created_at=late
                ),
                month_bars=month_bars,
                weekday_bars=weekday_bars,
            ),
            cast=SimpleNamespace(
                top=[
                    SimpleNamespace(
                        character=self.character,
                        rolls=40,
                        play_days=7,
                        success_rate=0.625,
                        world=None,
                    )
                ],
                new_characters=2,
                lineage_mix=[(self.lineage, 2)],
                world_mix=[],
                reputation=15,
                biggest_award=SimpleNamespace(amount=10, reason="Saved the town"),
                templates_learned=3,
                quirks_gained=1,
                body_modifications=0,
            ),
            dice=SimpleNamespace(
                dice=4321,
                successes=2000,
                success_rate=0.46,
                luck_percentile=72,
                crits=31,
                exploded=99,
                top_headers=[("Desert Eagle", 17)],
                cursed_roll=self.public_roll,
            ),
            records=SimpleNamespace(records=[record], worst=worst),
            tables=SimpleNamespace(
                played=[SimpleNamespace(campaign=self.campaign, rolls=40)]
                if has_rolls
                else [],
                gm=SimpleNamespace(
                    campaigns=1,
                    sessions=5,
                    players_hosted=3,
                    rolls_by_others=120,
                    foe_rolls=0,
                    reputation_awarded=20,
                ),
            ),
            creator=SimpleNamespace(
                lines=[SimpleNamespace(key="wiki_page", count=3, text="3 wiki pages")]
            ),
            titles=None,
        )

    def community(self):
        return SimpleNamespace(
            rolls=70000,
            play_days=300,
            dice=250000,
            characters_created=120,
            campaigns_created=15,
            busiest_day=date(2025, 11, 2),
            busiest_day_rolls=800,
            top_lineage=self.lineage,
            top_world=None,
            records=[
                SimpleNamespace(
                    key="crit_count",
                    value=3,
                    roll=self.public_roll,
                    label="Most crits",
                    is_worst=False,
                )
            ],
            success_rates=[],
            crit_rates=[],
            explode_rates=[],
        )

    def render(self, viewer, has_rolls=True, **overrides):
        path = reverse("portal:wrapup", kwargs={"pk": self.owner.pk, "year": 2025})
        request = RequestFactory().get(path)
        request.resolver_match = resolve(path)
        request.user = viewer
        request.world = None
        is_own = viewer == self.owner
        context = {
            "wrapup_user": self.owner,
            "year": 2025,
            "is_own": is_own,
            "wrapup": self.wrapup_data(has_rolls),
            "community": self.community(),
            "art_url": "/static/img/wrapup_2025.png",
            "other_years": [2024, 2023],
            "roll_detail_ids": {self.roll.id, self.public_roll.id}
            if is_own
            else {self.public_roll.id},
            "sheet_character_ids": {self.character.id},
            "deleted_character_ids": set(),
            "visible_played": [SimpleNamespace(campaign=self.campaign, rolls=40)]
            if is_own
            else [],
            "hidden_played_count": 0 if is_own else 1,
            "dice_share": 1.75 if is_own else None,
            "titles_display": [
                (
                    SimpleNamespace(
                        key="night_owl", icon="gi-lorc-moon", name="Night Owl"
                    ),
                    "41 % of the rolls happened after 23:00.",
                )
            ],
        }
        context.update(overrides)
        with translation.override("en"):
            return render_to_string(
                "portal/yearly_wrapup.html", context, request=request
            )

    def test_owner_page_renders_every_chapter(self, thumbnail):
        html = self.render(self.owner)

        for chapter in (
            "wrapup-table-year",
            "wrapup-cast",
            "wrapup-dice",
            "wrapup-records",
            "wrapup-tables",
            "wrapup-creator",
            "wrapup-titles",
            "wrapup-community",
        ):
            with self.subTest(chapter=chapter):
                self.assertIn(f'id="{chapter}"', html)
        self.assertIn("You sat at the table on 12 days.", html)
        self.assertIn("Your best rolls", html)
        self.assertIn("Secret Table", html)
        self.assertIn('<span class="text-muted">= 24</span>', html)
        self.assertIn("You threw 1.8 % of all dice this year.", html)

    def test_visitor_reads_the_users_name_instead_of_you(self, thumbnail):
        html = self.render(self.visitor)

        self.assertIn("Sven sat at the table on 12 days.", html)
        self.assertIn("The best rolls of Sven", html)
        self.assertNotIn("You sat at the table", html)
        self.assertNotIn("Your best rolls", html)
        self.assertNotIn("Your share", html)

    def test_visitor_does_not_see_private_campaign_details(self, thumbnail):
        html = self.render(self.visitor)

        # The record card of the private roll keeps character and value, not header or dice.
        self.assertIn("Total sum", html)
        self.assertIn("Brannoc", html)
        self.assertNotIn("Desert Eagle", html)
        self.assertNotIn('<span class="text-muted">= 24</span>', html)
        self.assertNotIn("Secret Table", html)
        self.assertIn("1 more campaign is private.", html)

    def test_empty_year_shows_hero_empty_line_and_community(self, thumbnail):
        wrapup = self.wrapup_data(has_rolls=False)
        wrapup.tables.gm = None

        html = self.render(
            self.owner,
            wrapup=wrapup,
            titles_display=[],
            visible_played=[],
            hidden_played_count=0,
        )

        self.assertIn("2025 in Review", html)
        self.assertIn("No dice were rolled this year", html)
        self.assertIn('id="wrapup-community"', html)
        self.assertIn('id="wrapup-creator"', html)
        for chapter in (
            "wrapup-cast",
            "wrapup-records",
            "wrapup-tables",
            "wrapup-titles",
        ):
            with self.subTest(chapter=chapter):
                self.assertNotIn(f'id="{chapter}"', html)
        self.assertNotIn("wrapup-headline", html)

    def test_pure_game_master_gets_gm_tables_and_titles_without_rolls(self, thumbnail):
        html = self.render(
            self.owner,
            has_rolls=False,
            visible_played=[],
            hidden_played_count=0,
        )

        self.assertIn("your tables were busy", html)
        self.assertIn("You ran the table.", html)
        self.assertIn("Behind the screen: you ran 1 campaign.", html)
        self.assertIn('id="wrapup-titles"', html)
        self.assertIn('id="wrapup-community"', html)
        for chapter in ("wrapup-cast", "wrapup-records", "wrapup-dice"):
            with self.subTest(chapter=chapter):
                self.assertNotIn(f'id="{chapter}"', html)

        visitor_html = self.render(self.visitor, has_rolls=False, visible_played=[])
        self.assertIn("Sven did not roll for a character of their own", visitor_html)
        self.assertIn("Sven ran the table.", visitor_html)

    def test_chapters_without_data_are_skipped(self, thumbnail):
        wrapup = self.wrapup_data()
        wrapup.table_year = None
        wrapup.dice = None
        wrapup.creator = None
        wrapup.tables.gm = None
        wrapup.records.worst = None

        html = self.render(self.owner, wrapup=wrapup, titles_display=[])

        for chapter in (
            "wrapup-table-year",
            "wrapup-dice",
            "wrapup-creator",
            "wrapup-titles",
        ):
            with self.subTest(chapter=chapter):
                self.assertNotIn(f'id="{chapter}"', html)
        self.assertNotIn("Behind the screen", html)
        self.assertNotIn("And your worst one", html)
        self.assertIn('id="wrapup-records"', html)


@override_settings(COMPRESS_ENABLED=False)
@patch(
    "apps.campaigns.models.get_thumbnail",
    return_value=SimpleNamespace(url="/static/campaign.png"),
)
class WrapUpPageTests(WrapUpFixtureMixin, TestCase):
    """The real page through the view, rendered in English."""

    def page(self, viewer=None, owner=None):
        self.client.logout()
        if viewer:
            self.client.force_login(viewer)
        return self.client.get(self.url(owner), headers={"accept-language": "en"})

    def test_owner_reads_your_and_visitor_reads_the_name(self, thumbnail):
        owner_page = self.page(self.player)
        self.assertContains(owner_page, "Your best rolls")
        self.assertContains(owner_page, "You rolled in 2 campaigns.")
        self.assertNotContains(owner_page, "The best rolls of")

        for viewer in (None, self.visitor):
            with self.subTest(viewer=viewer):
                visitor_page = self.page(viewer)
                self.assertContains(visitor_page, "The best rolls of Wrapup-player")
                self.assertContains(
                    visitor_page, "Wrapup-player rolled in 2 campaigns."
                )
                self.assertNotContains(visitor_page, "Your best rolls")
                self.assertNotContains(visitor_page, "Your share")

    def test_empty_year_shows_hero_empty_line_and_community(self, thumbnail):
        response = self.page(self.visitor, owner=self.visitor)

        self.assertContains(response, "2025 in Review")
        self.assertContains(response, "No dice were rolled this year")
        self.assertContains(response, 'id="wrapup-community"')
        for chapter in ("wrapup-cast", "wrapup-records", "wrapup-tables"):
            with self.subTest(chapter=chapter):
                self.assertNotContains(response, f'id="{chapter}"')

    def test_visitor_does_not_see_header_or_dice_of_a_private_campaign(self, thumbnail):
        # Roll A (12,12,12 = 36) in the private campaign holds the highest total.
        sum_of_roll_a = '<span class="text-muted">= 36</span>'
        self.assertContains(self.page(self.player), sum_of_roll_a)

        response = self.page(self.visitor)

        self.assertContains(response, "Highest total")
        self.assertNotContains(response, sum_of_roll_a)
        self.assertNotContains(response, "Private table")
        self.assertContains(response, "1 more campaign is private.")

    @patch(
        "apps.characters.models.character.get_thumbnail",
        return_value=SimpleNamespace(url="/media/innkeeper.png"),
    )
    def test_plot_npcs_show_name_and_portrait_but_link_only_for_the_gm(
        self, portrait, thumbnail
    ):
        Character.objects.filter(pk=self.npc.pk).update(image="innkeeper.png")
        portrait_html = '<img src="/media/innkeeper.png"'
        sheet_link = f'<a href="{self.npc.get_absolute_url()}">Innkeeper</a>'
        # The innkeeper's roll is a community record on the player's page.
        for viewer in (None, self.visitor, self.player):
            with self.subTest(viewer=viewer):
                response = self.page(viewer)
                self.assertContains(response, "Innkeeper ·")
                self.assertContains(response, portrait_html)
                self.assertNotContains(response, sheet_link)

        response = self.page(self.game_master)
        self.assertContains(response, sheet_link)
        self.assertContains(response, portrait_html)

    @patch(
        "apps.characters.models.character.get_thumbnail",
        return_value=SimpleNamespace(url="/media/innkeeper.png"),
    )
    def test_a_character_deleted_after_caching_shows_only_the_date(
        self, portrait, thumbnail
    ):
        Character.objects.filter(pk=self.npc.pk).update(image="innkeeper.png")
        self.assertContains(self.page(self.visitor), "Innkeeper ·")
        Character.objects.filter(pk=self.npc.pk).delete()

        with patch("apps.portal.wrapup.platform.compute_platform_wrapup") as compute:
            response = self.page(self.visitor)

        compute.assert_not_called()
        self.assertNotContains(response, "Innkeeper")
        self.assertNotContains(response, "/media/innkeeper.png")
        self.assertContains(response, 'datetime="2025-04-02')

    def test_rendered_page_queries_are_bounded_on_a_cold_cache(self, thumbnail):
        for viewer in (self.player, self.visitor):
            with self.subTest(viewer=viewer):
                self.client.force_login(viewer)
                cache.clear()
                with CaptureQueriesContext(connection) as queries:
                    response = self.client.get(self.url())

                self.assertEqual(response.status_code, 200)
                self.assertLessEqual(len(queries), 56)

    def test_community_record_details_follow_campaign_changes_after_caching(
        self, thumbnail
    ):
        # The innkeeper's roll (10,10,10,10 = 40) in the public campaign is a community record.
        sum_of_npc_roll = '<span class="text-muted">= 40</span>'
        self.assertContains(self.page(self.visitor), sum_of_npc_roll)
        Campaign.objects.filter(pk=self.public.pk).update(
            may_appear_on_start_page=False
        )

        for viewer in (None, self.visitor):
            with self.subTest(viewer=viewer):
                with patch(
                    "apps.portal.wrapup.platform.compute_platform_wrapup"
                ) as compute:
                    response = self.page(viewer)

                compute.assert_not_called()
                self.assertContains(response, 'id="wrapup-community"')
                self.assertNotContains(response, sum_of_npc_roll)

    def test_deleted_cast_character_has_no_sheet_link_after_caching(self, thumbnail):
        sheet_url = self.beta.get_absolute_url()
        self.assertContains(self.page(self.visitor), f'href="{sheet_url}"')
        Character.objects.filter(pk=self.beta.pk).delete()

        with patch("apps.portal.wrapup.user.compute_user_wrapup") as compute:
            response = self.page(self.visitor)

        compute.assert_not_called()
        self.assertContains(response, "Beta")
        self.assertNotContains(response, f'href="{sheet_url}"')
        self.assertNotIn(self.beta.pk, response.context["sheet_character_ids"])
