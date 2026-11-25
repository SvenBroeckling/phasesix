from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import translation
from django.utils.translation import gettext, pgettext

from apps.armory.models import CurrencyMap
from apps.campaigns.models import Campaign, Roll
from apps.characters.models import Character, Pronoun
from apps.portal.models import Profile
from apps.portal.templatetags.portal_extras import public_username
from apps.portal.tests.test_wrapup import WrapUpFixtureMixin
from apps.portal.wrapup.base import local_today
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
                success_percent=46,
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

    def render(self, viewer, has_rolls=True, language="en", **overrides):
        path = reverse("portal:wrapup", kwargs={"pk": self.owner.pk, "year": 2025})
        request = RequestFactory().get(path)
        request.resolver_match = resolve(path)
        request.user = viewer
        request.world = None
        is_own = viewer == self.owner
        context = {
            "wrapup_user": self.owner,
            "wrapup_name": "Sven",
            "year": 2025,
            "is_own": is_own,
            "wrapup": self.wrapup_data(has_rolls),
            "community": self.community(),
            "art_url": "/static/img/wrapup_2025.jpg",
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
        with translation.override(language):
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
        self.assertIn("You threw 1.8% of all dice this year.", html)
        self.assertIn("<title>Sven's WrapUp 2025", html)
        self.assertIn('<span class="wrapup-number">46%</span>', html)
        self.assertIn("Latest roll of the day", html)
        self.assertIn("data-wrapup-share", html)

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

        self.assertNotIn("data-wrapup-share", html)

        visitor_html = self.render(self.visitor, has_rolls=False, visible_played=[])
        self.assertNotIn("data-wrapup-share", visitor_html)
        self.assertIn("Sven did not roll for a character of their own", visitor_html)
        self.assertIn("Sven ran the table.", visitor_html)

    def test_numbers_are_grouped_in_the_viewers_language(self, thumbnail):
        self.assertIn('data-wrapup-count="1234">1,234</dd>', self.render(self.owner))
        german = self.render(self.owner, language="de")
        self.assertIn('data-wrapup-count="1234">1.234</dd>', german)
        self.assertIn("46 %", german)

    def test_sparse_year_leaves_out_empty_padding(self, thumbnail):
        wrapup = self.wrapup_data()
        table_year = wrapup.table_year
        table_year.month_bars = [
            (date(2025, m, 1), 1 if m == 3 else 0, 100 if m == 3 else 0)
            for m in range(1, 13)
        ]
        table_year.busiest_month = 3
        table_year.longest_week_streak = 1
        table_year.last_roll = table_year.first_roll
        wrapup.hero.rolls = 1
        wrapup.dice.top_headers = [("Slingshot", 1)]

        html = self.render(self.owner, wrapup=wrapup)

        self.assertEqual(
            html.count('class="wrapup-bar-value" aria-hidden="true"></span>'), 11
        )
        self.assertNotIn("Last roll", html)
        self.assertNotIn("Longest streak", html)
        self.assertNotIn("Latest roll of the day", html)
        self.assertNotIn("Slingshot", html)
        self.assertIn("First roll", html)
        # The label follows the number: one roll, but still many dice.
        self.assertIn("<dt>Roll</dt>", html)
        self.assertIn("<dt>Dice thrown</dt>", html)

    def test_outro_looks_ahead_only_in_the_current_year(self, thumbnail):
        this_year = local_today().year
        self.assertIn("See you at the table.", self.render(self.owner))
        self.assertIn(
            f"See you at the table in {this_year + 1}.",
            self.render(self.owner, year=this_year),
        )

    def test_community_records_say_they_count_only_public_games(self, thumbnail):
        html = self.render(self.visitor)
        self.assertIn("Records from public games", html)
        self.assertIn(
            "Campaigns only count if they may appear on the start page.", html
        )

        german = self.render(self.visitor, language="de")
        self.assertIn("Rekorde aus öffentlichen Runden", german)
        self.assertIn(
            "Kampagnen zählen nur mit, wenn sie auf der Startseite erscheinen dürfen.",
            german,
        )

        community = self.community()
        community.records = []
        html = self.render(self.visitor, community=community)
        self.assertNotIn("Records from public games", html)
        self.assertNotIn("start page", html)

    def test_creator_chapter_and_world_badge_translate_apart(self, thumbnail):
        self.assertIn("Erschaffenes", self.render(self.owner, language="de"))
        with translation.override("de"):
            self.assertEqual(pgettext("wrapup chapter", "Creator"), "Erschaffenes")
            self.assertEqual(gettext("Creator"), "Urheber")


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
        self.assertEqual(response.context["deleted_character_ids"], {self.npc.pk})
        self.assertNotIn(self.npc.pk, response.context["sheet_character_ids"])
        self.assertNotContains(response, "Innkeeper")
        self.assertNotContains(response, "/media/innkeeper.png")
        self.assertContains(response, 'datetime="2025-04-02')

    def test_deleted_cast_character_has_no_card_after_caching(self, thumbnail):
        sheet_url = self.beta.get_absolute_url()
        self.assertContains(self.page(self.visitor), f'href="{sheet_url}"')
        Character.objects.filter(pk=self.beta.pk).delete()

        with patch("apps.portal.wrapup.user.compute_user_wrapup") as compute:
            response = self.page(self.visitor)

        compute.assert_not_called()
        self.assertNotContains(response, "Beta")
        self.assertNotContains(response, f'href="{sheet_url}"')
        self.assertNotIn(self.beta.pk, response.context["sheet_character_ids"])

    def test_e_mail_usernames_show_only_their_local_part(self, thumbnail):
        User.objects.filter(pk=self.game_master.pk).update(
            username="wrapup.gm@example.org"
        )

        response = self.page(self.visitor, owner=self.game_master)

        self.assertEqual(response.context["wrapup_name"], "Wrapup.gm")
        self.assertNotContains(response, "example.org")
        self.assertContains(response, "<title>Wrapup.gm's WrapUp 2025")
        self.assertContains(response, "rolls at Wrapup.gm&#x27;s tables")


class PublicUsernameTests(SimpleTestCase):
    def test_masks_the_domain_of_e_mail_usernames(self):
        for username, name in (
            ("ash@example.org", "Ash"),
            ("ash", "Ash"),
            ("@ash", "@ash"),
        ):
            with self.subTest(username=username):
                self.assertEqual(public_username(User(username=username)), name)
