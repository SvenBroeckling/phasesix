"""Rolls made outside the table (character sheets, the GM's panels) on the campaign's tables.

``campaigns.consumers.send_roll`` rolls with the ``phasesix`` dice rules, saves the
``Roll`` and hands both to ``broadcast_roll``. The roll goes to every table of the campaign
as one roll (``api.broadcast_game_roll``, one ``roll_id``). PhaseSix logs it itself: the
``Roll`` is the log record, and ``Roll.entry`` keeps the entry the core returns.
"""

from taflor_server import api

from apps.campaigns.models import Roll
from apps.table_phasesix import bridge, dice_system


def broadcast_roll(roll_obj, result, user=None, foe_token_id=None):
    """Show a saved ``campaigns.Roll`` on every table of its campaign; its stored log
    entry, or None when the campaign has no tables.

    ``result`` holds the fields ``dice.evaluate`` rolled it with (faces in throw order).
    The roll's actor is the foe of the token ``foe_token_id`` (the GM's foe panel), else
    the rolling pet or character. On each table the core lands the dice on a token of the
    actor, one the players see if there is one, and keeps the roller from the players of
    a table where that token is hidden. The entry is ``hidden`` when the token is hidden
    on any table.

    A foe's roll lands on a token of that foe, not necessarily on ``foe_token_id``: a
    game roll names no token (TODO(SW-host): ask Taflor for a token per game roll).
    """
    campaign = roll_obj.campaign
    if campaign is None:
        return None
    game = bridge.game_of(campaign)
    if game is None:
        return None
    foe = foe_token(campaign, foe_token_id)
    entry = api.broadcast_game_roll(
        game,
        dice_system.result_of(result),
        user,
        name=_name(roll_obj),
        header=roll_obj.header or "",
        description=roll_obj.description or "",
        actor=api.source_of(foe) if foe is not None else _actor(roll_obj),
    )
    Roll.objects.filter(pk=roll_obj.pk).update(entry=entry)
    roll_obj.entry = entry
    return entry


def foe_token(campaign, token_id):
    """The foe token ``token_id`` names on a table of ``campaign``, else None (also for
    a malformed id): the GM's foe panel sends it as ``foe_token`` with its rolls."""
    if campaign is None or not isinstance(token_id, str):
        return None
    for table in bridge.tables_of(campaign):
        try:
            token = api.get_object(table, token_id)
        except api.ProtocolError:
            continue
        ref = api.source_of(token)
        if (
            token.kind == api.KIND_TOKEN
            and ref is not None
            and ref.provider == bridge.PROVIDER_ID
            and ref.kind == "foe"
        ):
            return token
        return None
    return None


def _actor(roll_obj):
    """The ``SourceRef`` whose sheet the roll belongs to: the pet, else the character,
    else None (a roll of the campaign)."""
    if roll_obj.character_foe_id:
        return bridge.source_ref("pet", roll_obj.character_foe_id)
    if roll_obj.character_id:
        return bridge.source_ref("character", roll_obj.character_id)
    return None


def _name(roll_obj):
    """Who rolled as the dice log shows it: the pet or the character, None for the
    campaign (its GM and foes)."""
    if roll_obj.character_foe_id:
        return str(roll_obj.character_foe)
    if roll_obj.character_id:
        return str(roll_obj.character)
    return None
