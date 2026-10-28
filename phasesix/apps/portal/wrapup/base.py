"""Year bounds, release years, artwork and caching shared by every WrapUp chapter."""

from bisect import bisect_left
from datetime import datetime
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.utils import timezone

#: The first year with a WrapUp.
WRAPUP_FIRST_YEAR = 2023

#: Part of every cache key; bump it after a change to the statistics.
WRAPUP_VERSION = 2

#: Years, days, weekdays and hours are counted in the players' local time.
WRAPUP_TIME_ZONE = ZoneInfo("Europe/Berlin")

#: Header artwork per year, as static paths.
WRAPUP_ART = {
    2023: "img/wrapup_2023.png",
    2024: "img/wrapup_2024.png",
    2025: "img/wrapup_2025.png",
}

#: Profile call-to-action image per year, as static paths.
WRAPUP_CTA_ART = {
    2023: "img/profile_cta_images/profile_wrapup_2023.png",
    2024: "img/profile_cta_images/profile_wrapup_2024.png",
    2025: "img/wrapup_2025.png",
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


def latest_wrapup_year(today=None):
    """The current year from 1 December on, the previous year before."""
    today = today or local_today()
    return today.year if today.month == 12 else today.year - 1


def wrapup_years(today=None):
    """Every year with a WrapUp, newest first."""
    return list(range(latest_wrapup_year(today), WRAPUP_FIRST_YEAR - 1, -1))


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
    """``compute()``, cached for 7 days for a past year, 1 hour for the current one."""
    result = cache.get(key)
    if result is None:
        result = compute()
        timeout = (
            CURRENT_YEAR_TIMEOUT if year >= local_today().year else PAST_YEAR_TIMEOUT
        )
        cache.set(key, result, timeout)
    return result
