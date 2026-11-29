"""The combat tracker: who takes part, initiative order, round and active turn.

A table has at most one ``Combat``. Its participants are tokens
(``Combatant``), so two tokens of one foe are two participants. Clients never
patch the tracker themselves: after every change ``broadcast`` sends the whole
snapshot, filtered per group like the objects (players never learn about
tokens hidden from them, by the GM or by fog of war).

The consumer calls the functions here with the acting user and whether they
are the GM; they validate, lock the combat row, change it and broadcast.
"""

import random
import uuid

from django.db import transaction
from django.utils.translation import gettext as _

from apps.table import protocol
from apps.table.models import Combat, Combatant, TableObject
from apps.table.protocol import ProtocolError

MIN_INITIATIVE = -99
MAX_INITIATIVE = 999
# Bound for the token ids of one message.
MAX_TOKENS = 200
# Each part of the tiebreak (Schnelligkeit, Geschick, random) gets this many
# steps; the random part ranks below both attributes.
TIEBREAK_SPREAD = 1000
TIEBREAK_LIMIT = 2000
# The error code that asks the client for a manual initiative.
MANUAL = "combat.manual"


def ordered(combat):
    """The combatants in turn order.

    Before the start that is join order. Once started: initiative descending,
    then tiebreak descending, unrolled combatants last in join order.
    """
    combatants = list(combat.combatants.all())
    if not combat.started:
        return combatants
    rolled = sorted(
        (c for c in combatants if c.initiative is not None),
        key=lambda c: (-c.initiative, -c.tiebreak, c.pk),
    )
    return rolled + [c for c in combatants if c.initiative is None]


def snapshot(combat, for_gm):
    """The ``combat`` payload for the GM or the players, None without combat."""
    if combat is None:
        return None
    combatants = [
        c for c in ordered(combat) if for_gm or not c.token.hidden_from_players
    ]
    active = None
    if combat.active_id is not None:
        token = next(
            (c.token for c in combat.combatants.all() if c.pk == combat.active_id),
            None,
        )
        if token is not None:
            hidden = token.hidden_from_players and not for_gm
            active = "hidden" if hidden else str(token.pk)
    return {
        "round": combat.round,
        "started": combat.started,
        "active": active,
        "combatants": [
            {
                "token_id": str(c.token_id),
                "initiative": c.initiative,
                "rolled": c.initiative is not None,
            }
            for c in combatants
        ],
    }


def get_combat(table):
    return (
        Combat.objects.filter(table=table).prefetch_related("combatants__token").first()
    )


def broadcast(table, groups=("gm", "players")):
    """Send the current snapshot to the table's groups once committed."""

    def send():
        combat = get_combat(table)
        if "gm" in groups:
            protocol.group_send(
                table.gm_group, {"type": "combat", "combat": snapshot(combat, True)}
            )
        if "players" in groups:
            protocol.group_send(
                table.players_group,
                {"type": "combat", "combat": snapshot(combat, False)},
            )

    transaction.on_commit(send)


def lock(table):
    """The table's combat, locked for this transaction; raise without one."""
    combat = Combat.objects.select_for_update().filter(table=table).first()
    if combat is None:
        raise ProtocolError(_("no combat is running"))
    return combat


def require_gm(is_gm):
    if not is_gm:
        raise ProtocolError(_("only the game master may do this"))


def clean_token_id(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise ProtocolError(_("unknown object")) from None


def clean_token_ids(value):
    if not isinstance(value, list) or not value or len(value) > MAX_TOKENS:
        raise ProtocolError(_("token_ids must be a list of token ids"))
    return list(dict.fromkeys(clean_token_id(item) for item in value))


def may_act_for(token, user, is_gm):
    """GM always; a player for the visible tokens they control."""
    return is_gm or (not token.hidden_from_players and token.is_controlled_by(user))


def tokens_for(table, token_ids, user, is_gm):
    """The named tokens of ``table`` in message order, permission checked."""
    tokens = {
        token.pk: token
        for token in TableObject.objects.filter(
            table=table, pk__in=token_ids, kind=TableObject.KIND_TOKEN
        ).select_related(
            "character",
            "foe",
            "character_foe__foe",
            "character_foe__character",
            "character_vehicle__vehicle",
            "character_vehicle__character",
        )
    }
    result = []
    for token_id in token_ids:
        token = tokens.get(token_id)
        if token is None or (token.hidden_from_players and not is_gm):
            raise ProtocolError(_("unknown object"))
        if not may_act_for(token, user, is_gm):
            raise ProtocolError(_("not allowed to act for this token"))
        result.append(token)
    return result


def initiative_dice(token):
    """The number of d6 the token rolls for initiative, None without a source.

    Characters roll quickness, foe tokens and pets their foe's dexterity.
    """
    if token.character_id:
        try:
            return token.character.get_attribute_value("quickness")
        except token.character.characterattribute_set.model.DoesNotExist:
            return 0
    if token.foe_id:
        return token.foe.dexterity
    if token.character_foe_id:
        return token.character_foe.foe.dexterity
    return None


def tiebreak_attributes(token):
    """What breaks a tie in initiative, highest first: a character's
    Schnelligkeit, then its Geschick (as the initiative sidebar says); a foe
    or pet has only Gewandtheit (dexterity), which stands for both."""
    if token.character_id:
        values = []
        for identifier in ("quickness", "deftness"):
            try:
                values.append(token.character.get_attribute_value(identifier))
            except token.character.characterattribute_set.model.DoesNotExist:
                values.append(0)
        return tuple(values)
    dexterity = initiative_dice(token) or 0
    return dexterity, dexterity


def tiebreak(token):
    """Schnelligkeit, then Geschick, then chance, as one number: higher goes
    first among combatants with the same initiative."""
    first, second = tiebreak_attributes(token)
    # The second part stays inside its steps, so it never outweighs the first;
    # the first keeps the number inside the integer column.
    first = min(max(first, -TIEBREAK_LIMIT), TIEBREAK_LIMIT)
    second = min(max(second, 0), TIEBREAK_SPREAD - 1)
    return (first * TIEBREAK_SPREAD + second) * TIEBREAK_SPREAD + random.randrange(
        TIEBREAK_SPREAD
    )


def is_pc_token(token):
    """Linked to a player character or its pet: no NPC, owned by a player.

    A pet's player rolls for it, so the GM's "all NPCs" leaves it out.
    """
    if token.character_foe_id:
        return True
    character = token.character
    return (
        character is not None
        and character.npc_campaign_id is None
        and character.created_by_id is not None
    )


def _start(combat):
    combat.started = True
    combat.round = 1
    first = ordered(combat)
    combat.active = first[0] if first else None


def _begin_when_all_rolled(combat):
    """Fix the order once every combatant has its initiative."""
    if combat.started:
        return
    combatants = list(combat.combatants.all())
    if combatants and all(c.initiative is not None for c in combatants):
        _start(combat)


def _step(combat, order, index, direction):
    """Move the turn from ``order[index]`` by ``direction``, counting rounds."""
    target = index + direction
    if target >= len(order):
        target = 0
        combat.round += 1
    elif target < 0:
        target = len(order) - 1
        combat.round = max(1, combat.round - 1)
    combat.active = order[target]


def add(table, token_ids, user, is_gm):
    tokens = tokens_for(table, clean_token_ids(token_ids), user, is_gm)
    with transaction.atomic():
        Combat.objects.get_or_create(table=table)
        combat = lock(table)
        present = set(combat.combatants.values_list("token_id", flat=True))
        Combatant.objects.bulk_create(
            Combatant(
                combat=combat,
                token=token,
                tiebreak=tiebreak(token),
                joined_round=combat.round,
            )
            for token in tokens
            if token.pk not in present
        )
    broadcast(table)


def _drop(combat, combatants):
    """Delete combatants; an active one hands the turn to the next in order."""
    gone = {c.pk for c in combatants}
    if combat.active_id in gone:
        order = ordered(combat)
        index = next(i for i, c in enumerate(order) if c.pk == combat.active_id)
        remaining = [c for c in order if c.pk not in gone]
        combat.active = None
        if remaining:
            # The first remaining combatant after the active one, wrapping.
            following = [c for c in order[index + 1 :] if c.pk not in gone]
            if following:
                combat.active = following[0]
            else:
                combat.active = remaining[0]
                combat.round += 1
    Combatant.objects.filter(pk__in=gone).delete()
    combat.save()


def remove(table, token_ids, user, is_gm):
    tokens = tokens_for(table, clean_token_ids(token_ids), user, is_gm)
    with transaction.atomic():
        combat = lock(table)
        _drop(combat, combat.combatants.filter(token__in=tokens))
    broadcast(table)


def forget_token(table, token):
    """Take a token that is about to be deleted out of the combat.

    Called before the delete, so an active token hands the turn on; the
    snapshot follows with ``broadcast``.
    """
    with transaction.atomic():
        combat = Combat.objects.select_for_update().filter(table=table).first()
        if combat is None:
            return False
        combatants = list(combat.combatants.filter(token=token))
        if not combatants:
            return False
        _drop(combat, combatants)
    return True


def is_combatant(token):
    return Combatant.objects.filter(token=token).exists()


def combatants_to_roll(table, content, user, is_gm):
    """The combatants a ``combat.roll`` names, with their tokens loaded.

    ``who: "npcs"`` (GM only) is every unrolled combatant whose token has a
    source and is no PC token. Combatants that already rolled are skipped.
    """
    combat = get_combat(table)
    if combat is None:
        raise ProtocolError(_("no combat is running"))
    combatants = Combatant.objects.filter(combat=combat).select_related(
        "token__character__plot",
        "token__foe",
        "token__character_foe__foe",
        "token__character_foe__character",
        "token__character_vehicle__vehicle",
        "token__character_vehicle__character",
    )
    if content.get("who") == "npcs":
        require_gm(is_gm)
        return [
            c
            for c in combatants.filter(initiative=None)
            if not is_pc_token(c.token) and initiative_dice(c.token) is not None
        ]
    if "who" in content:
        raise ProtocolError(_("who must be npcs"))
    tokens = tokens_for(table, clean_token_ids(content.get("token_ids")), user, is_gm)
    by_token = {c.token_id: c for c in combatants}
    result = []
    for token in tokens:
        combatant = by_token.get(token.pk)
        if combatant is None:
            raise ProtocolError(_("this token is not in the combat"))
        if combatant.initiative is None:
            result.append(combatant)
    return result


def store_initiative(table, token_id, value, keep_rolled=False):
    """Save a rolled or entered initiative; begin once everyone has one.

    With ``keep_rolled`` an initiative the combatant already has stays, as
    ``combat.roll`` skips those; returns whether ``value`` was stored.
    """
    with transaction.atomic():
        combat = lock(table)
        combatant = combat.combatants.filter(token_id=token_id).first()
        if combatant is None:
            raise ProtocolError(_("this token is not in the combat"))
        if keep_rolled and combatant.initiative is not None:
            return False
        combatant.initiative = value
        combatant.save(update_fields=["initiative", "modified_at"])
        _begin_when_all_rolled(combat)
        combat.save()
    broadcast(table)
    return True


def clean_initiative(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProtocolError(_("value must be a whole number"))
    if not MIN_INITIATIVE <= value <= MAX_INITIATIVE:
        raise ProtocolError(_("value is out of range"))
    return value


def set_initiative(table, content, user, is_gm):
    token_id = clean_token_id(content.get("token_id"))
    value = clean_initiative(content.get("value"))
    (token,) = tokens_for(table, [token_id], user, is_gm)
    store_initiative(table, token.pk, value)


def begin(table, is_gm):
    require_gm(is_gm)
    with transaction.atomic():
        combat = lock(table)
        _start(combat)
        combat.save()
    broadcast(table)


def step(table, direction, user, is_gm):
    """``next`` (+1) or ``prev`` (-1).

    Next is allowed for the GM and for the player controlling the active
    token, prev only for the GM.
    """
    with transaction.atomic():
        combat = lock(table)
        if not combat.started:
            raise ProtocolError(_("the combat has not started yet"))
        order = ordered(combat)
        index = next((i for i, c in enumerate(order) if c.pk == combat.active_id), None)
        if not is_gm:
            active = order[index].token if index is not None else None
            if direction < 0 or active is None or not may_act_for(active, user, False):
                raise ProtocolError(_("only the game master may do this"))
        if not order:
            return
        if index is None:
            combat.active = order[0]
        else:
            _step(combat, order, index, direction)
        combat.save()
    broadcast(table)


def activate(table, token_id, is_gm):
    require_gm(is_gm)
    token_id = clean_token_id(token_id)
    with transaction.atomic():
        combat = lock(table)
        if not combat.started:
            raise ProtocolError(_("the combat has not started yet"))
        combatant = combat.combatants.filter(token_id=token_id).first()
        if combatant is None:
            raise ProtocolError(_("this token is not in the combat"))
        combat.active = combatant
        combat.save()
    broadcast(table)


def end(table, is_gm):
    require_gm(is_gm)
    with transaction.atomic():
        lock(table).delete()
    broadcast(table)
