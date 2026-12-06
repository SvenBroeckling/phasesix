"""The campaign's rolls (``campaigns.Roll``) as Taflor's roll log.

Taflor's contract (T29, SPEC §8.5): ``record`` stores the roll's log entry
unchanged, ``history`` returns the stored entries newest first with a cursor
of our own. Taflor's core shapes a page per reader: players get ``roller``,
``actor`` and ``ext`` null on a hidden token's roll.

Every PhaseSix roll is open to the whole campaign, as on the campaign page,
so the GM and the players read the same history. A roll the core marks for
fewer readers is not logged at all, so it can never reach a player's page.

Rolls from before the switch have no entry. ``entry_of`` maps them to the
entry shape. Whether their token was hidden is unknown, so they name no
roller and no actor.
"""

from apps.campaigns.models import Roll
from apps.table_phasesix import dice

#: The ``visibility`` of a roll everyone at the table sees.
OPEN = "all"
ENTRY_ID_PREFIX = "phasesix-"


class CampaignRollLog:
    """``RollLog`` over the rolls of ``campaign``."""

    def __init__(self, campaign):
        self.campaign = campaign

    def record(self, game, table, user, actor, result, visibility, entry):
        # TODO(SW-rolls): name the rolling character and pet from ``actor``
        # (their SourceRef) once the token providers exist, so the roll
        # counts in their statistics.
        if visibility != OPEN:
            return None
        return record(self.campaign, entry)

    def history(self, game, user, cursor, limit):
        return history(self.campaign, cursor, limit)


def record(campaign, entry, character=None, character_foe=None):
    """Store a roll made on a table of ``campaign`` as a ``Roll``: its log
    ``entry`` unchanged, and the columns the campaign page and the
    statistics read, taken from it."""
    values = dice.die_values(entry.get("dice") or [])
    phasesix = (entry.get("ext") or {}).get(dice.SYSTEM_ID) or {}
    minimum, crits = dice.clean_context(phasesix)
    header = entry.get("header") or ""
    roll_string = entry.get("roll_string") or ""
    return Roll.objects.create(
        campaign=campaign,
        character=character,
        character_foe=character_foe,
        header=header[: Roll._meta.get_field("header").max_length],
        description=entry.get("description") or "",
        roll_string=roll_string[: Roll._meta.get_field("roll_string").max_length],
        results_csv=",".join(str(value) for value in values),
        modifier=_whole(entry.get("modifier")),
        minimum_roll=minimum,
        can_crit=crits,
        entry=entry,
    )


def history(campaign, cursor, limit):
    """A page of the campaign's rolls, newest first:
    ``{"records": [entry, ...], "cursor": text or None}``.

    The cursor is the id of the page's oldest roll: the next page starts
    below it, so new rolls don't shift older pages."""
    rolls = Roll.objects.filter(campaign=campaign).select_related("character")
    if str(cursor or "").isdigit():
        rolls = rolls.filter(pk__lt=int(cursor))
    page = list(rolls.order_by("-pk")[: limit + 1])
    following = str(page[limit - 1].pk) if len(page) > limit else None
    return {
        "records": [roll.entry or entry_of(roll) for roll in page[:limit]],
        "cursor": following,
    }


def entry_of(roll):
    """The log entry of a roll stored before ``Roll.entry``.

    Its dice are split back into their throws (a D6's 11 is 6 + 5) and
    classed with its minimum and crit rule. Whether its token was hidden
    from the players is unknown, so it names no roller and no actor. The
    colour stays the rolling character's player's, as the old dice log
    showed it."""
    sides = roll.die_sides or dice.EXPLODING_SIDES
    values = roll.get_dice_list()
    crits = dice.can_crit(sides, roll.can_crit)
    return {
        "roll_id": f"{ENTRY_ID_PREFIX}{roll.pk}",
        "at": int(roll.created_at.timestamp() * 1000),
        "roller": None,
        "actor": None,
        "color_user_id": roll.character.created_by_id if roll.character_id else None,
        "by_user_id": None,
        "header": roll.header or "",
        "description": roll.description or "",
        "roll_string": roll.roll_string or "",
        "modifier": roll.modifier,
        "total": roll.get_sum(),
        "classes": dice.roll_classes(values, roll.minimum_roll, crits),
        "dice": [
            face
            for value in values
            for face in dice.faces(dice.die_chain(value, sides), sides)
        ],
        "ext": dice.ext(roll.minimum_roll, crits),
    }


def _whole(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else 0
