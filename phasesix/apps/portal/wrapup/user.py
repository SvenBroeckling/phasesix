"""A user's year: hero numbers, cast, records and tables, plus the chapters of
``activity``, ``creator`` and ``titles``."""

from dataclasses import dataclass
from datetime import date

from django.db.models import Count, Prefetch, Sum
from django.db.models.functions import TruncDate
from django.utils.translation import gettext_lazy as _

from apps.campaigns.models import Campaign, Roll
from apps.campaigns.statistics import distinct_records
from apps.characters.models import (
    Character,
    CharacterBodyModification,
    CharacterQuirk,
    CharacterReputationAward,
    CharacterTemplate,
)
from apps.portal.wrapup.activity import (
    Dice,
    GmTables,
    TableYear,
    dice_stats,
    gm_tables,
    table_year,
)
from apps.portal.wrapup.base import WRAPUP_TIME_ZONE, cache_key, cached, year_bounds
from apps.portal.wrapup.creator import Creator, creator
from apps.portal.wrapup.titles import Titles, titles
from apps.rules.models import Extension, Lineage

#: Record categories of the hall of rolls, in the order they are filled.
RECORD_CATEGORIES = (
    "total_sum",
    "successes_count",
    "crit_count",
    "exploded_dice_count",
    "highest_single_roll",
)

#: The worst roll, styled apart from the records.
WORST_CATEGORY = "fails_count"

RECORD_LABELS = {
    "total_sum": _("Highest total"),
    "successes_count": _("Most successes"),
    "crit_count": _("Most crits"),
    "exploded_dice_count": _("Most exploded dice"),
    "highest_single_roll": _("Highest single die"),
    "fails_count": _("Most fails"),
}

#: Characters shown in the cast.
CAST_SIZE = 3


@dataclass
class Hero:
    member_since: date | None
    rolls: int
    dice: int
    play_days: int
    characters_played: int


@dataclass
class CastMember:
    character: Character
    rolls: int
    play_days: int
    success_rate: float | None
    world: Extension | None = None


@dataclass
class Cast:
    top: list[CastMember]
    new_characters: int
    lineage_mix: list[tuple[Lineage, int]]
    world_mix: list[tuple[Extension, int]]
    reputation: int
    biggest_award: CharacterReputationAward | None
    templates_learned: int
    quirks_gained: int
    body_modifications: int


@dataclass
class Record:
    key: str
    value: int
    roll: Roll

    @property
    def label(self):
        return RECORD_LABELS[self.key]

    @property
    def is_worst(self):
        return self.key == WORST_CATEGORY


@dataclass
class Records:
    records: list[Record]
    worst: Record | None


@dataclass
class CampaignRolls:
    campaign: Campaign
    rolls: int


@dataclass
class Tables:
    played: list[CampaignRolls]
    gm: GmTables | None = None


@dataclass
class UserWrapUp:
    year: int
    hero: Hero
    table_year: TableYear | None
    cast: Cast
    dice: Dice | None
    records: Records
    tables: Tables
    creator: Creator | None
    titles: Titles | None

    @property
    def has_rolls(self):
        return self.hero.rolls > 0


def play_day():
    """The local day of a roll, for distinct play-day counts."""
    return TruncDate("created_at", tzinfo=WRAPUP_TIME_ZONE)


def in_year(year, field="created_at"):
    start, end = year_bounds(year)
    return {f"{field}__gte": start, f"{field}__lt": end}


def new_character_filter(year, prefix=""):
    """Characters created in ``year``, without plot NPCs and copies.

    Adopting a plot copies its NPCs for the new game master, and a copy is
    not a new character either.
    """
    return {
        **in_year(year, f"{prefix}created_at"),
        f"{prefix}plot__isnull": True,
        f"{prefix}cloned_from__isnull": True,
    }


def user_rolls(user, year):
    """Rolls of the user's characters, whoever made them (Roll has no creator)."""
    return Roll.objects.filter(character__created_by=user, **in_year(year))


def success_rate(successes, fails):
    dice = (successes or 0) + (fails or 0)
    return (successes or 0) / dice if dice else None


def find_records(rolls):
    """Deduplicated records of ``rolls`` (``Record`` list, worst last if any)."""
    rolls = rolls.select_related("character", "campaign")
    return [
        Record(key=field, value=getattr(roll, field), roll=roll)
        for field, roll in distinct_records(rolls, (*RECORD_CATEGORIES, WORST_CATEGORY))
    ]


def hero_numbers(user, rolls):
    totals = rolls.aggregate(
        rolls=Count("id"),
        successes=Sum("successes_count"),
        fails=Sum("fails_count"),
        play_days=Count(play_day(), distinct=True),
        characters=Count("character", distinct=True),
    )
    # A profile can be younger than its account (profiles came later): the
    # earlier date counts.
    profile = getattr(user, "profile", None)
    joined = min(
        moment
        for moment in (user.date_joined, profile and profile.created_at)
        if moment is not None
    )
    return Hero(
        member_since=joined.astimezone(WRAPUP_TIME_ZONE).date(),
        rolls=totals["rolls"],
        dice=(totals["successes"] or 0) + (totals["fails"] or 0),
        play_days=totals["play_days"],
        characters_played=totals["characters"],
    )


def world_prefetch():
    """The worlds of characters as ``world_extensions``, like ``Character.world``."""
    return Prefetch(
        "extensions",
        queryset=Extension.objects.filter(
            is_mandatory=False, type=Extension.TYPE_WORLD
        ).order_by("id"),
        to_attr="world_extensions",
    )


def top_cast(rolls):
    """The user's most played characters; plot NPCs belong to the GM's story."""
    rows = list(
        rolls.filter(character__plot__isnull=True)
        .values("character")
        .annotate(
            rolls=Count("id"),
            successes=Sum("successes_count"),
            fails=Sum("fails_count"),
            play_days=Count(play_day(), distinct=True),
        )
        .order_by("-rolls", "character")[:CAST_SIZE]
    )
    characters = (
        Character.objects.select_related("lineage", "campaign", "plot")
        .prefetch_related(world_prefetch())
        .in_bulk([row["character"] for row in rows])
    )
    members = []
    for row in rows:
        character = characters[row["character"]]
        members.append(
            CastMember(
                character=character,
                rolls=row["rolls"],
                play_days=row["play_days"],
                success_rate=success_rate(row["successes"], row["fails"]),
                world=next(iter(character.world_extensions), None),
            )
        )
    return members


def cast(user, year, rolls):
    new_characters = Character.objects.filter(
        created_by=user, **new_character_filter(year)
    )
    lineage_rows = list(
        new_characters.values("lineage")
        .annotate(count=Count("id"))
        .order_by("-count", "lineage")
    )
    lineages = Lineage.objects.in_bulk([row["lineage"] for row in lineage_rows])
    worlds = (
        Extension.objects.filter(
            is_mandatory=False,
            type=Extension.TYPE_WORLD,
            character__created_by=user,
            **new_character_filter(year, "character__"),
        )
        .annotate(count=Count("character"))
        .order_by("-count", "id")
    )
    user_awards = CharacterReputationAward.objects.filter(
        character__created_by=user, **in_year(year)
    )
    return Cast(
        top=top_cast(rolls),
        new_characters=sum(row["count"] for row in lineage_rows),
        lineage_mix=[(lineages[row["lineage"]], row["count"]) for row in lineage_rows],
        world_mix=[(world, world.count) for world in worlds],
        reputation=user_awards.aggregate(total=Sum("amount"))["total"] or 0,
        biggest_award=user_awards.filter(amount__gt=0)
        .select_related("character")
        .order_by("-amount", "-created_at", "-id")
        .first(),
        templates_learned=CharacterTemplate.objects.filter(
            character__created_by=user, **in_year(year)
        ).count(),
        quirks_gained=CharacterQuirk.objects.filter(
            character__created_by=user, **in_year(year)
        ).count(),
        body_modifications=CharacterBodyModification.objects.filter(
            character__created_by=user, **in_year(year)
        ).count(),
    )


def records(rolls):
    found = find_records(rolls)
    worst = found.pop() if found and found[-1].is_worst else None
    return Records(records=found, worst=worst)


def played_campaigns(rolls):
    rows = list(
        rolls.exclude(campaign__isnull=True)
        .values("campaign")
        .annotate(rolls=Count("id"))
        .order_by("-rolls", "campaign")
    )
    campaigns = (
        Campaign.objects.select_related(
            "created_by", "epoch_extension", "world_extension"
        )
        .prefetch_related("character_set")
        .in_bulk([row["campaign"] for row in rows])
    )
    return [
        CampaignRolls(campaign=campaigns[row["campaign"]], rolls=row["rolls"])
        for row in rows
    ]


def compute_user_wrapup(user, year):
    # platform imports from this module.
    from apps.portal.wrapup.platform import platform_wrapup

    community = platform_wrapup(year)
    start, end = year_bounds(year)
    rolls = user_rolls(user, year)
    hero = hero_numbers(user, rolls)
    wrapup = UserWrapUp(
        year=year,
        hero=hero,
        # Without own rolls these chapters stay empty; the GM part and the
        # creations count anyway, for game masters who never roll themselves.
        table_year=table_year(rolls, year, WRAPUP_TIME_ZONE) if hero.rolls else None,
        cast=cast(user, year, rolls),
        dice=dice_stats(rolls, community.success_rates) if hero.rolls else None,
        records=records(rolls),
        tables=Tables(
            played=played_campaigns(rolls),
            gm=gm_tables(user, start, end, WRAPUP_TIME_ZONE),
        ),
        creator=creator(user, start, end),
        titles=None,
    )
    if hero.rolls or wrapup.tables.gm is not None:
        wrapup.titles = titles(wrapup, community)
    return wrapup


def user_wrapup(user, year):
    """The user's WrapUp for ``year``, cached."""
    return cached(
        cache_key("user", user.pk, year), year, lambda: compute_user_wrapup(user, year)
    )
