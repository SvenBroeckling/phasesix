"""WrapUp chapters about play activity: the year at the table, the dice and the GM tables."""

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, timedelta

from django.db.models import Count, Q, Sum
from django.db.models.functions import (
    ExtractHour,
    ExtractMinute,
    ExtractSecond,
    Mod,
    TruncDate,
)
from django.utils.dates import WEEKDAYS, WEEKDAYS_ABBR

from apps.campaigns.models import Roll
from apps.campaigns.statistics import LUCK_MIN_ROLLS
from apps.characters.models import CharacterReputationAward

#: Local hours that count as night for the Night Owl title (23:00 to 04:00).
NIGHT_HOURS = frozenset({23, 0, 1, 2, 3})

#: A roll before this local hour still belongs to the previous evening.
DAY_STARTS_AT = 5

#: Python weekday numbers of Saturday and Sunday.
WEEKEND = frozenset({5, 6})


def _percent_of_max(values):
    peak = max(values, default=0)
    return [round(value / peak * 100) if peak else 0 for value in values]


def _index_of_max(values):
    """Index of the first largest value; None when every value is zero."""
    peak = max(values, default=0)
    return values.index(peak) if peak else None


def _percentile(sorted_values, value):
    """Share (0..100) of ``sorted_values`` strictly below ``value``."""
    if not sorted_values or value is None:
        return None
    return int(bisect_left(sorted_values, value) * 100 / len(sorted_values))


def longest_week_streak(days):
    """Longest run of consecutive ISO weeks containing at least one of ``days``."""
    weeks = sorted({day - timedelta(days=day.weekday()) for day in days})
    longest = current = 0
    previous = None
    for week in weeks:
        current = current + 1 if previous and week - previous == timedelta(7) else 1
        longest = max(longest, current)
        previous = week
    return longest


@dataclass
class TableYear:
    year: int
    months: list[int]
    weekdays: list[int]
    play_days: int
    busiest_month: int | None
    favourite_weekday: int | None
    longest_week_streak: int
    first_roll: Roll | None
    last_roll: Roll | None
    latest_roll: Roll | None
    night_share: float
    weekend_share: float

    @property
    def month_bars(self):
        """``(first day of the month, rolls, percent of the busiest month)`` for Jan..Dec."""
        return [
            (date(self.year, month, 1), count, percent)
            for month, (count, percent) in enumerate(
                zip(self.months, _percent_of_max(self.months), strict=True), start=1
            )
        ]

    @property
    def weekday_bars(self):
        """``(short weekday name, rolls, percent of the favourite weekday)`` for Mon..Sun."""
        return [
            (WEEKDAYS_ABBR[weekday], count, percent)
            for weekday, (count, percent) in enumerate(
                zip(self.weekdays, _percent_of_max(self.weekdays), strict=True)
            )
        ]

    @property
    def busiest_month_date(self):
        return date(self.year, self.busiest_month, 1) if self.busiest_month else None

    @property
    def favourite_weekday_name(self):
        if self.favourite_weekday is None:
            return None
        return WEEKDAYS[self.favourite_weekday]


def table_year(rolls, year, tz):
    """Rhythm of the year: rolls per month and weekday, play days, streak, notable rolls.

    ``rolls`` is already limited to the year; ``tz`` is the local time zone
    days, weekdays and hours are counted in.
    """
    per_day = list(
        rolls.annotate(day=TruncDate("created_at", tzinfo=tz))
        .values("day")
        .annotate(count=Count("id"))
        .order_by("day")
        .values_list("day", "count")
    )
    per_hour = dict(
        rolls.annotate(hour=ExtractHour("created_at", tzinfo=tz))
        .values("hour")
        .annotate(count=Count("id"))
        .order_by("hour")
        .values_list("hour", "count")
    )

    months = [0] * 12
    weekdays = [0] * 7
    for day, count in per_day:
        months[day.month - 1] += count
        weekdays[day.weekday()] += count
    total = sum(months)

    busiest_month = _index_of_max(months)
    with_details = rolls.select_related("character", "campaign")
    return TableYear(
        year=year,
        months=months,
        weekdays=weekdays,
        play_days=len(per_day),
        busiest_month=None if busiest_month is None else busiest_month + 1,
        favourite_weekday=_index_of_max(weekdays),
        longest_week_streak=longest_week_streak([day for day, _count in per_day]),
        first_roll=with_details.order_by("created_at").first() if total else None,
        last_roll=with_details.order_by("-created_at").first() if total else None,
        latest_roll=_latest_roll(with_details, tz) if total else None,
        night_share=(
            sum(per_hour.get(hour, 0) for hour in NIGHT_HOURS) / total if total else 0.0
        ),
        weekend_share=(
            sum(weekdays[weekday] for weekday in WEEKEND) / total if total else 0.0
        ),
    )


def _latest_roll(rolls, tz):
    """The roll latest in the night: a roll before 05:00 is later than one at 23:59."""
    return (
        rolls.annotate(
            night_seconds=Mod(
                ExtractHour("created_at", tzinfo=tz) + (24 - DAY_STARTS_AT), 24
            )
            * 3600
            + ExtractMinute("created_at", tzinfo=tz) * 60
            + ExtractSecond("created_at", tzinfo=tz)
        )
        .order_by("-night_seconds", "-created_at")
        .first()
    )


@dataclass
class Dice:
    dice: int
    successes: int
    success_rate: float | None
    luck_percentile: int | None
    crits: int
    exploded: int
    top_headers: list[tuple[str, int]]
    cursed_roll: Roll | None

    @property
    def success_percent(self):
        return None if self.success_rate is None else round(self.success_rate * 100)

    @property
    def crit_rate(self):
        return self.crits / self.dice if self.dice else None

    @property
    def explode_rate(self):
        return self.exploded / self.dice if self.dice else None


def dice_stats(rolls, success_rates):
    """Dice thrown, luck compared with the other players, favourite rolls, the cursed roll.

    ``success_rates`` is the sorted per-player distribution of the community.
    """
    totals = rolls.aggregate(
        rolls=Count("id"),
        successes=Sum("successes_count", default=0),
        fails=Sum("fails_count", default=0),
        crits=Sum("crit_count", default=0),
        exploded=Sum("exploded_dice_count", default=0),
    )
    dice = totals["successes"] + totals["fails"]
    success_rate = totals["successes"] / dice if dice else None
    top_headers = list(
        rolls.exclude(header__isnull=True)
        .exclude(header="")
        .values("header")
        .annotate(count=Count("id"))
        .order_by("-count", "header")
        .values_list("header", "count")[:3]
    )
    cursed_roll = (
        rolls.filter(successes_count=0, fails_count__gt=0)
        .select_related("character", "campaign")
        .order_by("-fails_count", "-created_at")
        .first()
        if dice
        else None
    )
    return Dice(
        dice=dice,
        successes=totals["successes"],
        success_rate=success_rate,
        luck_percentile=(
            _percentile(success_rates, success_rate)
            if totals["rolls"] >= LUCK_MIN_ROLLS
            else None
        ),
        crits=totals["crits"],
        exploded=totals["exploded"],
        top_headers=top_headers,
        cursed_roll=cursed_roll,
    )


@dataclass
class GmTables:
    campaigns: int
    sessions: int
    players_hosted: int
    rolls_by_others: int
    foe_rolls: int
    reputation_awarded: int
    rolls: int  # every roll at the user's tables
    own_rolls: int  # rolls of the user's own characters at those tables


def gm_tables(user, start, end, tz):
    """The user as game master: numbers of their campaigns with rolls in ``[start, end)``.

    None when none of the user's campaigns saw a roll.
    """
    others = Q(character__created_by__isnull=False) & ~Q(character__created_by=user)
    totals = Roll.objects.filter(
        campaign__created_by=user, created_at__gte=start, created_at__lt=end
    ).aggregate(
        campaigns=Count("campaign", distinct=True),
        sessions=Count(TruncDate("created_at", tzinfo=tz), distinct=True),
        players_hosted=Count("character__created_by", distinct=True, filter=others),
        rolls=Count("id"),
        rolls_by_others=Count("id", filter=others),
        foe_rolls=Count("id", filter=Q(character__isnull=True)),
        own_rolls=Count("id", filter=Q(character__created_by=user)),
    )
    if not totals["campaigns"]:
        return None
    reputation = CharacterReputationAward.objects.filter(
        awarded_by=user, created_at__gte=start, created_at__lt=end
    ).aggregate(amount=Sum("amount", default=0))["amount"]
    return GmTables(reputation_awarded=reputation, **totals)
