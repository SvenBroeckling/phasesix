"""The campaign's rolls (``campaigns.Roll``) as Taflor's roll log.

Taflor's contract (T29, SPEC §8.5): ``record`` stores the roll's log entry
unchanged, ``history`` returns the stored entries newest first with a cursor
of our own. Taflor's core shapes a page per reader: players get ``roller``,
``actor`` and ``ext`` null on a hidden token's roll.

Every PhaseSix roll is open to the whole campaign, as on the campaign page,
so the GM and the players read the same history. A roll the core marks for
fewer readers is not logged at all, so it can never reach a player's page.

A roll made at a table (its dice tray, a token's initiative) goes to the campaign's
Discord in a Celery task once committed, as ``campaigns.consumers.send_roll`` sends the
sheet's rolls, but never one for a token hidden from the players (``entry["hidden"]``).
The core records a roll once, with one of its tables, so it reaches Discord once. Rolls
from outside the table never come through ``record`` (``send_roll`` posts them itself).

Rolls from before the switch have no entry. ``entry_of`` maps them to the
entry shape. Whether their token was hidden is unknown, so they name no
roller and no actor.
"""

import logging

from django.db import transaction

from apps.campaigns.models import Roll
from apps.table_phasesix import dice

logger = logging.getLogger(__name__)

#: The ``visibility`` of a roll everyone at the table sees.
OPEN = "all"
ENTRY_ID_PREFIX = "phasesix-"


class CampaignRollLog:
    """``RollLog`` over the rolls of ``campaign``."""

    def __init__(self, campaign):
        self.campaign = campaign

    def record(self, game, table, user, actor, result, visibility, entry):
        """Store the roll; None when it isn't logged. It never raises: an error here
        would stop the roll in Taflor (no broadcast, and the later tokens of an
        initiative request don't roll), so a roll that can't be stored still shows
        and is only missing from the log. Taflor's tray rolls are always ``"all"``
        and never ``hidden``; a token's initiative may be hidden."""
        if visibility != OPEN:
            return None
        try:
            # A savepoint, in case a caller has a transaction open (socket paths
            # run in autocommit).
            with transaction.atomic():
                character, pet = rolling_character(self.campaign, actor)
                roll = record(
                    self.campaign, entry, character=character, character_foe=pet
                )
                if not entry.get("hidden"):
                    from apps.campaigns.consumers import queue_discord_post

                    queue_discord_post(roll, discord_header(roll, character, entry))
        except Exception:
            logger.exception(
                "Campaign %s: a table roll could not be logged", self.campaign.pk
            )
            return None
        return roll

    def history(self, game, user, cursor, limit):
        return history(self.campaign, cursor, limit)


def rolling_character(campaign, actor):
    """``(character, pet)`` of a roll for ``actor`` (a ``SourceRef``): the character
    of the campaign that rolled, and the pet a pet's roll is for. ``(None, None)`` for
    a foe, another source or a record of another campaign, so the roll counts in no
    character's statistics."""
    from apps.characters.models import Character, CharacterFoe
    from apps.table_phasesix.dice_system import source_record

    ref = actor.as_dict() if hasattr(actor, "as_dict") else actor
    record_ = source_record(ref)
    pet = record_ if isinstance(record_, CharacterFoe) else None
    character = pet.character if pet is not None else record_
    if not isinstance(character, Character) or character.pc_or_npc_campaign != campaign:
        return None, None
    return character, pet


def discord_header(roll, character, entry):
    """The header a table roll gets on Discord: the token's name before it for a
    pet or a foe, as the old table posted them ("Wolf: Initiative"); None to keep
    the roll's own."""
    roller = entry.get("roller")
    named = character is None or roll.character_foe_id is not None
    if not named or not roller or roll.header.startswith(f"{roller}:"):
        return None
    header = f"{roller}: {roll.header}" if roll.header else roller
    return header[: Roll._meta.get_field("header").max_length]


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
