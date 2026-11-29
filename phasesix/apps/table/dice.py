"""Dice rolls on the virtual table: the ``dice.rolled`` broadcast and the
rolling user's dice preferences (skin, effects and their colour).

Every roll goes through ``apps.campaigns.consumers.roll_and_send``, which calls
``broadcast_roll`` once the ``Roll`` is saved, so rolls made on the sheet or
the campaign page play on the open tables of the campaign too.

A die placed on the table (``TableObject.KIND_DIE``) is table state only:
``roll_die`` draws its value with the campaign roller's RNG, without a
``Roll``, a log entry or exploding sixes.
"""

import random
import uuid

from django.db import transaction
from django.utils.translation import gettext as _

from apps.campaigns.models import Roll
from apps.table import protocol
from apps.table.models import DicePreferences, Table, TableObject, TablePreferences
from apps.table.preferences import COLOR_RE

# The client keeps the matching registries (skins and effects); a name that
# is not listed here is never stored or sent.
SKINS = (
    "light",
    "dark",
    "wood",
    "obsidian",
    "bronze",
    "jade",
    "pearl",
    "lacquer",
    "frost",
    "galaxy",
    "molten",
    "glass",
    "bone",
    "clockwork",
    "ruby",
    "neon",
    "marble",
    "amethyst",
    "sapphire",
    "gold",
    "stone",
    "aurora",
    "carbon",
    "toxic",
    "parchment",
    "bloodmoon",
    "sakura",
    "tigerseye",
    "opal",
    "malachite",
    "amber",
    "meteorite",
    "titanium",
    "rust",
    "ammonite",
    "honeycomb",
    "dragonscale",
    "sigil",
    "cloisonne",
    "porcelain",
    "kintsugi",
    "circuit",
    "pixel",
    "seaglass",
    "driftwood",
    "doubloon",
    "whalebone",
    "krakenink",
    "coralreef",
    "barnacle",
    "seachart",
    "jollyroger",
)
EFFECTS = (
    "none",
    "glow",
    "burst",
    "shake",
    "flash",
    "embers",
    "runes",
    "shockwave",
    "crack",
    "lightning",
    "frostbloom",
    "starfall",
    "vortex",
    "confetti",
    "halo",
    "tendrils",
    "petals",
    "tidalwave",
    "cannonfire",
    "doubloons",
)
EVENTS = ("one", "six", "explode", "crit", "megacrit")
# The colour of the effects: each event's own, or the roller's player colour
# as the base, shaded per event on the client.
EFFECT_TINTS = ("event", "player")
DEFAULT_SKIN = "light"
DEFAULT_EFFECT_TINT = "event"
DEFAULT_EFFECTS = {
    "one": "none",
    "six": "glow",
    "explode": "burst",
    "crit": "glow",
    "megacrit": "flash",
}
ROLL_HISTORY_PAGE_SIZE = 20


class PreferencesError(ValueError):
    pass


def dice_preferences(user):
    """The user's skin, effects and effect colour, defaults filling whatever
    is not stored."""
    prefs = None
    if user is not None and user.is_authenticated:
        prefs = DicePreferences.objects.filter(user=user).first()
    effects = dict(DEFAULT_EFFECTS)
    skin = DEFAULT_SKIN
    effect_tint = DEFAULT_EFFECT_TINT
    if prefs is not None:
        if prefs.skin in SKINS:
            skin = prefs.skin
        if prefs.effect_tint in EFFECT_TINTS:
            effect_tint = prefs.effect_tint
        effects.update(
            (event, name)
            for event, name in (prefs.effects or {}).items()
            if event in EVENTS and name in EFFECTS
        )
    return {"skin": skin, "effects": effects, "effect_tint": effect_tint}


def die_skin(user):
    """The skin a new die of ``user`` gets: their dice skin, else the default."""
    return dice_preferences(user)["skin"]


def roll_die(sides):
    """One throw of a placed die: 1 to ``sides``, drawn like a throw of the
    campaign roller (``apps.characters.dice``, Python's ``random``), but never
    exploding."""
    return random.randint(1, sides)


def clean_preferences(data):
    """Validate a (partial) update ``{skin?, effects?: {event: effect},
    effect_tint?}``."""
    if not isinstance(data, dict):
        raise PreferencesError(_("Expected a JSON object."))
    unknown = set(data) - {"skin", "effects", "effect_tint"}
    if unknown:
        raise PreferencesError(
            _("Unknown field: %(field)s") % {"field": sorted(unknown)[0]}
        )
    cleaned = {}
    if "skin" in data:
        if data["skin"] not in SKINS:
            raise PreferencesError(_("Unknown dice skin."))
        cleaned["skin"] = data["skin"]
    if "effect_tint" in data:
        if data["effect_tint"] not in EFFECT_TINTS:
            raise PreferencesError(_("Unknown effect colour."))
        cleaned["effect_tint"] = data["effect_tint"]
    if "effects" in data:
        effects = data["effects"]
        if not isinstance(effects, dict):
            raise PreferencesError(_("effects must be a JSON object."))
        for event, name in effects.items():
            if event not in EVENTS:
                raise PreferencesError(_("Unknown dice event."))
            if name not in EFFECTS:
                raise PreferencesError(_("Unknown dice effect."))
        cleaned["effects"] = dict(effects)
    return cleaned


def save_preferences(user, data):
    """Apply a validated update and return the resulting preferences."""
    cleaned = clean_preferences(data)
    with transaction.atomic():
        prefs, _created = DicePreferences.objects.select_for_update().get_or_create(
            user=user, defaults={"skin": DEFAULT_SKIN}
        )
        if "skin" in cleaned:
            prefs.skin = cleaned["skin"]
        if "effect_tint" in cleaned:
            prefs.effect_tint = cleaned["effect_tint"]
        if "effects" in cleaned:
            prefs.effects = {**(prefs.effects or {}), **cleaned["effects"]}
        prefs.save()
    return dice_preferences(user)


def die_chain(value, sides=6):
    """The single throws of an exploding die, stored as their sum.

    A d6 explodes on every 6, so a stored value is never a multiple of 6 and
    11 can only be 6 + 5, 17 only 6 + 6 + 5.
    """
    if sides != 6 or value < 1 or value % 6 == 0:
        return [value]
    return [6] * (value // 6) + [value % 6]


def roll_history(campaign, before=None):
    """A newest-first page of the campaign's saved rolls for a table's dice log.

    ``{"rolls": [roll_entry, ...], "next_before": id | None}``; the id cursor
    keeps new rolls from shifting older pages.
    """
    rolls = Roll.objects.filter(campaign=campaign).select_related(
        "character", "character_foe__foe"
    )
    if before is not None:
        rolls = rolls.filter(pk__lt=before)
    page = list(rolls.order_by("-pk")[: ROLL_HISTORY_PAGE_SIZE + 1])
    has_more = len(page) > ROLL_HISTORY_PAGE_SIZE
    page = page[:ROLL_HISTORY_PAGE_SIZE]
    return {
        "rolls": [roll_entry(roll) for roll in page],
        "next_before": page[-1].pk if has_more else None,
    }


def roll_entry(roll_obj):
    """A saved roll as the table's dice log shows it, live and in its history.

    ``roller`` is the rolling character's name, None for a roll of the
    campaign (the GM, its foes); ``pet`` the name of the pet a roll is for.
    """
    sides = _sides(roll_obj.roll_string)
    return {
        "roll_id": roll_obj.pk,
        "at": int(roll_obj.created_at.timestamp() * 1000),
        "roller": str(roll_obj.character) if roll_obj.character_id else None,
        # Whose colour the row shows (``userColors.js``): the rolling
        # character's player, live and in the history alike; None for the
        # campaign's rolls (GM, foes).
        "color_user_id": roll_obj.character.created_by_id
        if roll_obj.character_id
        else None,
        "pet": str(roll_obj.character_foe) if roll_obj.character_foe_id else None,
        "header": roll_obj.header or "",
        "description": roll_obj.description or "",
        "roll_string": roll_obj.roll_string or "",
        "modifier": roll_obj.modifier,
        "minimum_roll": roll_obj.minimum_roll,
        # False for an attack mode without crits (burst fire): no crit shown.
        "can_crit": roll_obj.can_crit,
        "total": roll_obj.get_sum(),
        "dice": [
            {"value": value, "chain": die_chain(value, sides)}
            for value in roll_obj.get_dice_list()
        ],
    }


def _sides(roll_string):
    try:
        kind = (roll_string or "").split("d", 1)[1]
        return int(kind.replace("-", "+").split("+", 1)[0])
    except (IndexError, ValueError):
        return None


def roll_message(roll_obj, user=None, foe_token_id=None):
    """The ``dice.rolled`` message as the GM gets it: the ``roll_entry`` plus
    what the dice tray needs.

    A pet rolls as its owner's character and the roll keeps the pet
    (``Roll.character_foe``), so the dice land on its token. A foe rolls as
    the campaign; ``foe_token_id`` names the foe token the roll is for.
    """
    prefs = dice_preferences(user)
    return {
        "type": "dice.rolled",
        **roll_entry(roll_obj),
        "by_user_id": user.pk if user is not None and user.is_authenticated else None,
        "character_id": roll_obj.character_id,
        "foe_token_id": foe_token_id,
        "character_foe_id": roll_obj.character_foe_id,
        "skin": prefs["skin"],
        "effects": prefs["effects"],
        "effect_tint": prefs["effect_tint"],
        "player_color": _player_color(user)
        if prefs["effect_tint"] == "player"
        else None,
    }


def _player_color(user):
    """The colour the user chose for the table (``#rrggbb``), or None for the
    automatic one, which every client derives from the user id."""
    if user is None or not user.is_authenticated:
        return None
    color = (
        TablePreferences.objects.filter(user=user)
        .values_list("color", flat=True)
        .first()
    )
    return color if COLOR_RE.fullmatch(color or "") else None


def _hidden_anchors(tables, field, target_id):
    """Ids of the tables where every token of ``target_id`` is hidden from players.

    The players' clients never get hidden (or fogged) objects, but the id
    alone would still tell them that such a token is on the table (and which
    one it is once it is revealed), so the players' copy of the roll drops it
    there.
    """
    if target_id is None:
        return set()
    tokens = TableObject.objects.filter(table__in=tables, **{field: target_id})
    hidden = set()
    visible = set()
    for table_id, is_hidden, fogged in tokens.values_list(
        "table_id", "hidden", "fogged"
    ):
        (hidden if is_hidden or fogged else visible).add(table_id)
    return hidden - visible


def broadcast_roll(
    roll_obj,
    user=None,
    foe_token_id=None,
    token=None,
    batch=None,
    initiative=True,
):
    """Send a saved roll to both groups of every table of its campaign.

    Players get the same roll, except that a character or pet whose tokens on
    that table are all hidden, or a hidden foe token, is not named
    (``character_id`` / ``character_foe_id`` / ``foe_token_id`` are null), so
    the dice never point at a hidden token.

    ``foe_token_id`` is the foe token a roll of the GM's foe panel is for (see
    ``foe_token_of``).

    A roll for ``token`` carries its ``token_id`` on that token's table. The
    ``initiative`` flag distinguishes initiative from an action roll; existing
    token callers default to initiative. Players never get the id of a hidden
    token. ``batch`` groups initiative rolls from one request.
    """
    if roll_obj.campaign_id is None:
        return
    tables = list(Table.objects.filter(campaign_id=roll_obj.campaign_id))
    if not tables:
        return
    message = roll_message(roll_obj, user, foe_token_id)
    if token is not None:
        if initiative:
            message["initiative"] = True
        message["token_id"] = None
    if batch is not None:
        message["batch"] = batch
    hidden_character = _hidden_anchors(tables, "character_id", roll_obj.character_id)
    hidden_foe = _hidden_anchors(tables, "pk", foe_token_id)
    hidden_pet = _hidden_anchors(tables, "character_foe_id", roll_obj.character_foe_id)

    def send():
        for table in tables:
            gm_message = message
            if token is not None and table.pk == token.table_id:
                gm_message = {**message, "token_id": str(token.pk)}
            players_message = gm_message
            if token is not None and token.hidden_from_players:
                players_message = message
            hidden = {
                "character_id": table.pk in hidden_character,
                "foe_token_id": table.pk in hidden_foe,
                "character_foe_id": table.pk in hidden_pet,
            }
            if any(hidden.values()):
                players_message = {
                    **players_message,
                    **{field: None for field, is_hidden in hidden.items() if is_hidden},
                }
            protocol.group_send(table.gm_group, gm_message)
            protocol.group_send(table.players_group, players_message)

    transaction.on_commit(send)


def foe_token_of(campaign, token_id):
    """``token_id`` as a string if it names a foe token on a table of ``campaign``.

    Else None, also for malformed ids (the GM's foe panel sends it as
    ``foe_token`` with its rolls).
    """
    if campaign is None or not isinstance(token_id, str):
        return None
    try:
        token_id = uuid.UUID(token_id)
    except ValueError:
        return None
    exists = TableObject.objects.filter(
        pk=token_id,
        kind=TableObject.KIND_TOKEN,
        foe__isnull=False,
        table__campaign=campaign,
    ).exists()
    return str(token_id) if exists else None


def roll_for_token(token, user, roll_string, batch=None, action=None, attribute=None):
    """Roll for a table token through the campaign's dice; the saved ``Roll``.

    Without ``action`` or ``attribute`` it is the token's initiative: a
    character rolls its quickness (and keeps it as its latest initiative), a
    pet or a foe its foe's dexterity. ``action`` is a pet's foe action,
    ``attribute`` the name of a pet's attribute (strength, dexterity, mind) for
    an attribute test. A pet rolls as its owner's character, a foe as the
    campaign; the dice land on ``token``. None means nothing was rolled (the
    campaign rolls with real dice).
    """
    from apps.campaigns.consumers import send_roll

    if attribute is not None:
        pet = token.character_foe
        return send_roll(
            pet.character_id,
            roll_string,
            f"{pet}: {attribute}",
            _("Attribute test (*%(attribute)s*d6)") % {"attribute": attribute},
            user=user,
            token=token,
            character_foe_id=pet.pk,
            initiative=False,
        )
    if action is not None:
        pet = token.character_foe
        return send_roll(
            pet.character_id,
            roll_string,
            f"{pet}: {action.name}",
            action.effect,
            user=user,
            token=token,
            character_foe_id=pet.pk,
            initiative=False,
        )
    if token.character_id:
        return send_roll(
            token.character_id,
            roll_string,
            _("Initiative"),
            _("Initiative (*Quickness*d6)"),
            save_to="initiative",
            user=user,
            token=token,
            batch=batch,
        )
    if token.character_foe_id:
        pet = token.character_foe
        return send_roll(
            pet.character_id,
            roll_string,
            f"{pet}: {_('Initiative')}",
            _("Initiative (*Dexterity*d6)"),
            user=user,
            token=token,
            batch=batch,
            character_foe_id=pet.pk,
        )
    return send_roll(
        None,
        roll_string,
        f"{token.foe.name}: {_('Initiative')}",
        _("Initiative (*Dexterity*d6)"),
        campaign_id=token.table.campaign_id,
        user=user,
        token=token,
        batch=batch,
    )
