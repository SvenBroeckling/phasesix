"""Year bounds, release years, artwork and caching shared by every WrapUp chapter."""

from bisect import bisect_left
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.db.models.functions import ExtractYear
from django.utils import timezone

from apps.campaigns.models import Roll

#: The first year with a WrapUp.
WRAPUP_FIRST_YEAR = 2023

#: Part of every cache key; bump it after a change to the statistics.
WRAPUP_VERSION = 4

#: Years, days, weekdays and hours are counted in the players' local time.
WRAPUP_TIME_ZONE = ZoneInfo("Europe/Berlin")

#: (month, day) a year's WrapUp comes out, in ``WRAPUP_TIME_ZONE``: from then
#: on it is the latest WrapUp, and the start page advertises it until the
#: end of January.
WRAPUP_RELEASE = (11, 25)

#: Header artwork per year, as static paths.
WRAPUP_ART = {
    2023: "img/wrapup_2023.jpg",
    2024: "img/wrapup_2024.jpg",
    2025: "img/wrapup_2025.jpg",
    2026: "img/wrapup_2026.jpg",
}

#: Profile call-to-action image per year, as static paths.
WRAPUP_CTA_ART = {
    2023: "img/profile_cta_images/profile_wrapup_2023.jpg",
    2024: "img/profile_cta_images/profile_wrapup_2024.jpg",
    2025: "img/wrapup_2025.jpg",
    2026: "img/profile_cta_images/profile_wrapup_2026.jpg",
}

#: Neutral picture for years without artwork of their own.
WRAPUP_DEFAULT_ART = "img/default-background.jpg"

PAST_YEAR_TIMEOUT = 7 * 24 * 60 * 60
CURRENT_YEAR_TIMEOUT = 60 * 60


def local_today():
    return timezone.localdate(timezone=WRAPUP_TIME_ZONE)


def year_bounds(year):
    """Aware ``[start, end)`` datetimes of ``year`` in ``WRAPUP_TIME_ZONE``."""
    return (
        datetime(year, 1, 1, tzinfo=WRAPUP_TIME_ZONE),
        datetime(year + 1, 1, 1, tzinfo=WRAPUP_TIME_ZONE),
    )


def release_day(year):
    """The local date ``year``'s WrapUp comes out (``WRAPUP_RELEASE``)."""
    return date(year, *WRAPUP_RELEASE)


def latest_wrapup_year(today=None):
    """The current year from its release day on, the previous year before."""
    today = today or local_today()
    return today.year if today >= release_day(today.year) else today.year - 1


def wrapup_years(today=None):
    """Every year with a WrapUp, newest first."""
    return list(range(latest_wrapup_year(today), WRAPUP_FIRST_YEAR - 1, -1))


def user_wrapup_years(user, today=None):
    """The ``wrapup_years`` with a roll of ``user``'s characters or at their
    tables, newest first: the years whose WrapUp has something to show.

    Cached like the WrapUp of the latest year, under a key that changes with
    it on the release day: 1 hour from the release day to the end of the
    year, 7 days before, when every listed year is over.
    """
    years = wrapup_years(today)
    if not years:
        return []
    latest = years[0]
    active = cached(
        cache_key("years", user.pk, latest),
        latest,
        lambda: _years_with_rolls(
            user, year_bounds(years[-1])[0], year_bounds(latest)[1]
        ),
    )
    return [year for year in years if year in active]


def _years_with_rolls(user, start, end):
    """Local years in ``[start, end)`` with a roll of ``user``'s characters or
    at their tables, as a set.

    A ``UNION`` of both kinds of roll: each part can use the index of
    ``Roll.character`` or ``Roll.campaign``, which an ``OR`` across both joins
    keeps the planner from.
    """

    def years(**owner):
        return (
            Roll.objects.filter(created_at__gte=start, created_at__lt=end, **owner)
            .annotate(year=ExtractYear("created_at", tzinfo=WRAPUP_TIME_ZONE))
            .order_by()
            .values_list("year", flat=True)
            .distinct()
        )

    return set(
        years(character__created_by=user)
        .union(years(campaign__created_by=user))
        .order_by()
    )


def banner_wrapup_year(user, today=None):
    """The WrapUp year the start page advertises to ``user``, or None.

    The banner runs from the release day to 31 January, for the latest year,
    and only for users with a roll in that year.
    """
    today = today or local_today()
    in_season = today >= release_day(today.year) or today.month == 1
    if not in_season or not user.is_authenticated:
        return None
    year = latest_wrapup_year(today)
    start, end = year_bounds(year)
    has_rolls = Roll.objects.filter(
        character__created_by=user, created_at__gte=start, created_at__lt=end
    ).exists()
    return year if has_rolls else None


def wrapup_art(year):
    return WRAPUP_ART.get(year, WRAPUP_DEFAULT_ART)


def wrapup_cta_art(year):
    return WRAPUP_CTA_ART.get(year, WRAPUP_DEFAULT_ART)


def percentile(sorted_values, value):
    """Share (0..100) of ``sorted_values`` strictly below ``value``."""
    if value is None or not sorted_values:
        return None
    return round(bisect_left(sorted_values, value) / len(sorted_values) * 100)


def cache_key(*parts):
    """``wrapup:<WRAPUP_VERSION>:<part>:<part>...``"""
    return ":".join(["wrapup", str(WRAPUP_VERSION), *map(str, parts)])


def cached(key, year, compute):
    """``compute()``, cached for 7 days for a past year, 1 hour for the current
    one: a released WrapUp of the current year changes until 31 December."""
    result = cache.get(key)
    if result is None:
        result = compute()
        timeout = (
            CURRENT_YEAR_TIMEOUT if year >= local_today().year else PAST_YEAR_TIMEOUT
        )
        cache.set(key, result, timeout)
    return result
