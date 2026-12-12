"""Dice statistics of a campaign: records per stat, per-character numbers, rolls per day."""

from dataclasses import dataclass

from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from apps.characters.models import Character

#: Roll fields with a record list: (field, label, whether a lower value is better).
RECORD_STATS = (
    ("total_sum", _("Total sum"), False),
    ("highest_single_roll", _("Highest single die"), False),
    ("successes_count", _("Successes"), False),
    ("successes_sum", _("Successes sum"), False),
    ("fails_count", pgettext_lazy("dice", "Fails"), True),
    ("fails_sum", _("Fails sum"), True),
    ("crit_count", _("Crits"), False),
    ("crit_sum", _("Crit sum"), False),
    ("exploded_dice_count", _("Exploding dice"), False),
    ("exploded_dice_sum", _("Exploding dice sum"), False),
)

#: Rolls a player needs before they count as luckiest or unluckiest.
LUCK_MIN_ROLLS = 3

#: Play days shown in the chart, the latest ones with rolls.
CHART_DAYS = 12


@dataclass
class CharacterStats:
    character: Character | None
    is_player: bool
    rolls: int
    successes: int
    fails: int
    crits: int
    exploded: int

    @property
    def dice(self):
        return self.successes + self.fails

    @property
    def success_rate(self):
        """Share of dice that succeeded, 0..1; None without dice."""
        return self.successes / self.dice if self.dice else None

    @property
    def success_percent(self):
        rate = self.success_rate
        return None if rate is None else round(rate * 100)


def roll_records(rolls, field, lower_is_better=False, count=3):
    """The best and the worst of ``rolls`` (a roll queryset) by ``field``.

    Rolls without dice (only a modifier, or recorded empty) are no records, and
    a roll is never both among the best and the worst.
    """
    rolls = rolls.exclude(results_csv="").select_related("character")
    ascending = rolls.order_by(field, "-created_at")
    descending = rolls.order_by(f"-{field}", "-created_at")
    best, worst = (
        (ascending, descending) if lower_is_better else (descending, ascending)
    )
    best = list(best[:count])
    worst = list(worst.exclude(pk__in=[roll.pk for roll in best])[:count])
    return {"best": best, "worst": worst}


def distinct_records(rolls, fields):
    """The roll with the highest value per field, each roll used at most once.

    Fields are filled in the given order; a later field falls back to its
    next-best roll when the best one already holds an earlier record. Rolls
    without dice and zero values are no records. Returns ``(field, roll)``
    pairs, one query per field.
    """
    rolls = rolls.exclude(results_csv="")
    used = []
    records = []
    for field in fields:
        roll = (
            rolls.filter(**{f"{field}__gt": 0})
            .exclude(pk__in=used)
            .order_by(f"-{field}", "-created_at", "-pk")
            .first()
        )
        if roll is not None:
            used.append(roll.pk)
            records.append((field, roll))
    return records


def character_stats(campaign):
    """Numbers per roller (characters, and the GM's campaign rolls), most rolls first."""
    rows = (
        campaign.roll_set.values("character")
        .annotate(
            rolls=Count("id"),
            successes=Sum("successes_count"),
            fails=Sum("fails_count"),
            crits=Sum("crit_count"),
            exploded=Sum("exploded_dice_count"),
        )
        .order_by("-rolls", "character")
    )
    rows = list(rows)
    characters = Character.objects.in_bulk(
        [row["character"] for row in rows if row["character"]]
    )
    stats = []
    for row in rows:
        character = characters.get(row["character"])
        stats.append(
            CharacterStats(
                character=character,
                is_player=character is not None
                and character.campaign_id == campaign.id,
                rolls=row["rolls"],
                successes=row["successes"] or 0,
                fails=row["fails"] or 0,
                crits=row["crits"] or 0,
                exploded=row["exploded"] or 0,
            )
        )
    return stats


def luck(stats):
    """The luckiest and the unluckiest player character by success rate.

    Only player characters with at least ``LUCK_MIN_ROLLS`` rolls count; the
    unluckiest needs a second such player.
    """
    candidates = [
        s
        for s in stats
        if s.is_player and s.rolls >= LUCK_MIN_ROLLS and s.success_rate is not None
    ]
    if not candidates:
        return None, None
    ranked = sorted(candidates, key=lambda s: (s.success_rate, s.rolls))
    luckiest = ranked[-1]
    unluckiest = ranked[0] if len(ranked) > 1 else None
    return luckiest, unluckiest


def rolls_per_day(campaign, days=CHART_DAYS):
    """Roll counts of the latest ``days`` days with rolls, oldest first.

    Each entry carries ``height``, its share of the busiest day in percent.
    """
    rows = list(
        campaign.roll_set.annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(count=Count("id"))
        .order_by("-day")[:days]
    )
    rows.reverse()
    peak = max((row["count"] for row in rows), default=0)
    for row in rows:
        row["height"] = round(row["count"] / peak * 100) if peak else 0
    return rows


def day_label_format(days):
    """Date format of the chart's day labels: with the year once the days span years."""
    return "j M Y" if len({row["day"].year for row in days}) > 1 else "j M"


def campaign_statistics(campaign):
    stats = character_stats(campaign)
    luckiest, unluckiest = luck(stats)
    days = rolls_per_day(campaign)
    return {
        "roll_count": sum(s.rolls for s in stats),
        "character_stats": stats,
        "luckiest": luckiest,
        "unluckiest": unluckiest,
        "luck_min_rolls": LUCK_MIN_ROLLS,
        "rolls_per_day": days,
        "day_label_format": day_label_format(days),
        "records": [
            {
                "label": label,
                **roll_records(campaign.roll_set.all(), field, lower_is_better),
            }
            for field, label, lower_is_better in RECORD_STATS
        ],
    }
