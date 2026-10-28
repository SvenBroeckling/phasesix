"""The community's year: global numbers, public records and per-player rates."""

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date

from django.db.models import Count, Q, Sum

from apps.campaigns.models import Campaign, Roll
from apps.campaigns.statistics import LUCK_MIN_ROLLS
from apps.characters.models import Character
from apps.portal.wrapup.base import cache_key, cached
from apps.portal.wrapup.user import (
    Record,
    find_records,
    in_year,
    new_character_filter,
    play_day,
)
from apps.rules.models import Extension, Lineage


@dataclass
class Community:
    rolls: int
    play_days: int
    dice: int
    characters_created: int
    campaigns_created: int
    busiest_day: date | None
    busiest_day_rolls: int
    top_lineage: Lineage | None
    top_world: Extension | None
    records: list[Record]
    success_rates: list[float]
    crit_rates: list[float]
    explode_rates: list[float]


def percentile(sorted_values, value):
    """Share (0..100) of ``sorted_values`` strictly below ``value``."""
    if value is None or not sorted_values:
        return None
    return round(bisect_left(sorted_values, value) / len(sorted_values) * 100)


def player_rates(rolls):
    """Success, crit and exploded-dice rates per player, each sorted ascending.

    A player is the creator of the rolling characters; only players with at
    least ``LUCK_MIN_ROLLS`` rolls count.
    """
    rows = (
        rolls.exclude(character__created_by__isnull=True)
        .values("character__created_by")
        .annotate(
            rolls=Count("id"),
            successes=Sum("successes_count"),
            fails=Sum("fails_count"),
            crits=Sum("crit_count"),
            exploded=Sum("exploded_dice_count"),
        )
        .filter(rolls__gte=LUCK_MIN_ROLLS)
    )
    success_rates, crit_rates, explode_rates = [], [], []
    for row in rows:
        dice = (row["successes"] or 0) + (row["fails"] or 0)
        if not dice:
            continue
        success_rates.append((row["successes"] or 0) / dice)
        crit_rates.append((row["crits"] or 0) / dice)
        explode_rates.append((row["exploded"] or 0) / dice)
    return sorted(success_rates), sorted(crit_rates), sorted(explode_rates)


def compute_platform_wrapup(year):
    rolls = Roll.objects.filter(character__isnull=False, **in_year(year))
    totals = rolls.aggregate(
        rolls=Count("id"),
        successes=Sum("successes_count"),
        fails=Sum("fails_count"),
        play_days=Count(play_day(), distinct=True),
    )
    busiest = (
        rolls.annotate(day=play_day())
        .values("day")
        .annotate(count=Count("id"))
        .order_by("-count", "day")
        .first()
    )
    top_lineage = (
        Lineage.objects.filter(**new_character_filter(year, "character__"))
        .annotate(count=Count("character"))
        .order_by("-count", "id")
        .first()
    )
    top_world = (
        Extension.objects.filter(
            is_mandatory=False,
            type=Extension.TYPE_WORLD,
            **new_character_filter(year, "character__"),
        )
        .annotate(count=Count("character"))
        .order_by("-count", "id")
        .first()
    )
    public_rolls = rolls.filter(
        Q(campaign__isnull=True) | Q(campaign__may_appear_on_start_page=True)
    )
    success_rates, crit_rates, explode_rates = player_rates(rolls)
    return Community(
        rolls=totals["rolls"],
        play_days=totals["play_days"],
        dice=(totals["successes"] or 0) + (totals["fails"] or 0),
        characters_created=Character.objects.filter(
            **new_character_filter(year)
        ).count(),
        campaigns_created=Campaign.objects.filter(**in_year(year)).count(),
        busiest_day=busiest["day"] if busiest else None,
        busiest_day_rolls=busiest["count"] if busiest else 0,
        top_lineage=top_lineage,
        top_world=top_world,
        records=find_records(public_rolls),
        success_rates=success_rates,
        crit_rates=crit_rates,
        explode_rates=explode_rates,
    )


def platform_wrapup(year):
    """The community numbers for ``year``, cached."""
    return cached(
        cache_key("platform", year), year, lambda: compute_platform_wrapup(year)
    )
