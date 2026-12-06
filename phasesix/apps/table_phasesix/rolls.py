"""Rolls made outside the table (character sheets, the GM's panels) on the campaign's tables.

``campaigns.consumers.send_roll`` rolls with the ``phasesix`` dice rules, saves the
``Roll`` and hands both to ``broadcast_roll``. The roll goes to every table of the campaign
through ``api.broadcast_roll``. PhaseSix logs it itself: the ``Roll`` is the log record,
and ``Roll.entry`` keeps ``api.roll_log_entry`` of one table's message (Taflor T29).
"""

import uuid

from taflor_server import api

from apps.campaigns.models import Roll
from apps.table_phasesix import bridge, dice_system


def broadcast_roll(roll_obj, result, user=None, foe_token_id=None):
    """Show a saved ``campaigns.Roll`` on every table of its campaign; its stored log
    entry, or None when the campaign has no table.

    ``result`` holds the fields ``dice.evaluate`` rolled it with (faces in throw order).
    On each table the dice land on a token of the roll: the foe token
    ``foe_token_id`` (the GM's foe panel), else a token of the rolling pet or character,
    one the players see if there is one. Players learn neither the name nor the actor of a
    roll whose token is hidden from them, and neither does the stored entry: it is marked
    ``hidden`` when the roll's token is hidden on any table.

    The core makes a new ``roll_id`` per table, so the entry carries the id of one table:
    the token's table, else the first. Another table's dice log may show such a roll twice
    until it reloads.
    """
    campaign = roll_obj.campaign
    if campaign is None:
        return None
    tables = list(bridge.tables_of(campaign))
    if not tables:
        return None
    rolled = dice_system.result_of(result)
    foe = foe_token(campaign, foe_token_id)
    actor = _actor(roll_obj)
    name = _name(roll_obj)
    entry = None
    hidden = False
    for table in tables:
        token = _token_on(table, foe, actor)
        message = api.broadcast_roll(
            table,
            rolled,
            user,
            name=name,
            header=roll_obj.header or "",
            description=roll_obj.description or "",
            token=token,
            actor=actor if token is None else None,
        )
        candidate = api.roll_log_entry(message, token)
        hidden = hidden or bool(candidate.get("hidden"))
        if entry is None or (token is not None and token.table_id == table.pk):
            entry = candidate
    if hidden:
        entry["hidden"] = True
    Roll.objects.filter(pk=roll_obj.pk).update(entry=entry)
    roll_obj.entry = entry
    return entry


def foe_token(campaign, token_id):
    """The foe token ``token_id`` names on a table of ``campaign``, else None (also for
    a malformed id): the GM's foe panel sends it as ``foe_token`` with its rolls."""
    if campaign is None or not isinstance(token_id, str):
        return None
    try:
        token_id = uuid.UUID(token_id)
    except ValueError:
        return None
    return (
        bridge.object_model()
        .objects.filter(
            pk=token_id,
            kind=api.KIND_TOKEN,
            source__provider=bridge.PROVIDER_ID,
            source__kind="foe",
            table__in=bridge.tables_of(campaign),
        )
        .first()
    )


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


def _token_on(table, foe_token, actor):
    """The token of ``table`` the roll lands on: ``foe_token`` on its own table, else a
    token of ``actor``, one the players see first."""
    if foe_token is not None:
        return foe_token if foe_token.table_id == table.pk else None
    if actor is None:
        return None
    tokens = list(api.objects_with_source(actor, table).order_by("pk"))
    visible = [token for token in tokens if not token.hidden_from_players]
    return (visible or tokens or [None])[0]
