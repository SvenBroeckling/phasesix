"""Rolls made outside the table (character sheets, the GM's panels) on the campaign's tables.

``campaigns.consumers.send_roll`` rolls with the ``phasesix`` dice rules, saves the
``Roll`` and hands both to ``broadcast_roll``. The roll goes to every table of the campaign
as one roll (``api.broadcast_game_roll``, one ``roll_id``). PhaseSix logs it itself: the
``Roll`` is the log record, and ``Roll.entry`` keeps the entry the core returns.
"""

from taflor_server import api

from apps.campaigns.models import Roll
from apps.table_phasesix import bridge, dice_system


def broadcast_roll(roll_obj, result, user=None, token_id=None):
    """Show a saved ``campaigns.Roll`` on every table of its campaign; its stored log
    entry, or None when the campaign has no tables.

    ``result`` holds the fields ``dice.evaluate`` rolled it with (faces in throw order).
    ``token_id`` names the token the roll is for (``landing_token``): a foe token (the
    GM's foe panel), whose foe is then the roll's actor, or a token of the rolling pet
    (its panel). The dice land on that token on its table and, on every other table, on
    a token of the actor the core picks (one the players see if there is one). Without
    it the actor is the rolling pet or character. The players of a table where that
    token is hidden don't learn who rolled, and the entry is ``hidden`` when it is hidden
    on any table.
    """
    campaign = roll_obj.campaign
    if campaign is None:
        return None
    game = bridge.game_of(campaign)
    if game is None:
        return None
    token = landing_token(roll_obj, token_id)
    entry = api.broadcast_game_roll(
        game,
        dice_system.result_of(result),
        user,
        name=_name(roll_obj),
        header=roll_obj.header or "",
        description=roll_obj.description or "",
        actor=api.source_of(token) if token is not None else _actor(roll_obj),
        tokens=None if token is None else {token.table_id: token.pk},
    )
    Roll.objects.filter(pk=roll_obj.pk).update(entry=entry)
    roll_obj.entry = entry
    return entry


def landing_token(roll_obj, token_id):
    """The token ``token_id`` names on a table of the roll's campaign if the roll may land
    on it, else None (also for a malformed id): a foe token, which the GM's foe panel sends
    as ``foe_token`` with its rolls, or a token of the pet the roll is for
    (``Roll.character_foe``), which the pet's panel names. A roll never lands on another
    pet's or a character's token by its id."""
    campaign = roll_obj.campaign
    if campaign is None or not isinstance(token_id, str):
        return None
    for table in bridge.tables_of(campaign):
        try:
            token = api.get_object(table, token_id)
        except api.ProtocolError:
            continue
        ref = api.source_of(token)
        if (
            token.kind != api.KIND_TOKEN
            or ref is None
            or ref.provider != bridge.PROVIDER_ID
        ):
            return None
        if ref.kind == "foe":
            return token
        if ref.kind == "pet" and ref.id == str(roll_obj.character_foe_id):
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
