"""Dice rolls on the virtual table: the ``dice.rolled`` broadcast and the
rolling user's dice preferences (skin and effects).

Every roll goes through ``apps.campaigns.consumers.roll_and_send``, which calls
``broadcast_roll`` once the ``Roll`` is saved, so rolls made on the sheet or
the campaign page play on the open tables of the campaign too.
"""

from django.db import transaction
from django.utils.translation import gettext as _

from apps.table import protocol
from apps.table.models import DicePreferences, Table, TableObject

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
)
EVENTS = ("one", "six", "explode", "crit", "megacrit")
DEFAULT_SKIN = "light"
DEFAULT_EFFECTS = {
    "one": "none",
    "six": "glow",
    "explode": "burst",
    "crit": "glow",
    "megacrit": "flash",
}


class PreferencesError(ValueError):
    pass


def dice_preferences(user):
    """The user's skin and effects, defaults filling whatever is not stored."""
    prefs = None
    if user is not None and user.is_authenticated:
        prefs = DicePreferences.objects.filter(user=user).first()
    effects = dict(DEFAULT_EFFECTS)
    skin = DEFAULT_SKIN
    if prefs is not None:
        if prefs.skin in SKINS:
            skin = prefs.skin
        effects.update(
            (event, name)
            for event, name in (prefs.effects or {}).items()
            if event in EVENTS and name in EFFECTS
        )
    return {"skin": skin, "effects": effects}


def clean_preferences(data):
    """Validate a (partial) update ``{skin?, effects?: {event: effect}}``."""
    if not isinstance(data, dict):
        raise PreferencesError(_("Expected a JSON object."))
    unknown = set(data) - {"skin", "effects"}
    if unknown:
        raise PreferencesError(
            _("Unknown field: %(field)s") % {"field": sorted(unknown)[0]}
        )
    cleaned = {}
    if "skin" in data:
        if data["skin"] not in SKINS:
            raise PreferencesError(_("Unknown dice skin."))
        cleaned["skin"] = data["skin"]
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


def _sides(roll_string):
    try:
        kind = (roll_string or "").split("d", 1)[1]
        return int(kind.replace("-", "+").split("+", 1)[0])
    except (IndexError, ValueError):
        return None


def roll_message(roll_obj, user=None, campaign_foe_id=None, character_foe_id=None):
    """The ``dice.rolled`` message as the GM gets it.

    A pet rolls as its owner's character; ``character_foe_id`` names the pet,
    so the dice land on its token.
    """
    sides = _sides(roll_obj.roll_string)
    prefs = dice_preferences(user)
    return {
        "type": "dice.rolled",
        "roll_id": roll_obj.pk,
        "at": int(roll_obj.created_at.timestamp() * 1000),
        "by_user_id": user.pk if user is not None and user.is_authenticated else None,
        "character_id": roll_obj.character_id,
        "campaign_foe_id": campaign_foe_id,
        "character_foe_id": character_foe_id,
        "header": roll_obj.header,
        "description": roll_obj.description,
        "roll_string": roll_obj.roll_string,
        "modifier": roll_obj.modifier,
        "minimum_roll": roll_obj.minimum_roll,
        "total": roll_obj.get_sum(),
        "dice": [
            {"value": value, "chain": die_chain(value, sides)}
            for value in roll_obj.get_dice_list()
        ],
        "skin": prefs["skin"],
        "effects": prefs["effects"],
    }


def _hidden_anchors(tables, field, target_id):
    """Ids of the tables where every token of ``target_id`` is hidden.

    The players' clients never get hidden objects, but the id alone would
    still tell them that such a token is on the table (and which one it is
    once it is revealed), so the players' copy of the roll drops it there.
    """
    if target_id is None:
        return set()
    tokens = TableObject.objects.filter(table__in=tables, **{field: target_id})
    hidden = set()
    visible = set()
    for table_id, is_hidden in tokens.values_list("table_id", "hidden"):
        (hidden if is_hidden else visible).add(table_id)
    return hidden - visible


def broadcast_roll(
    roll_obj,
    user=None,
    campaign_foe_id=None,
    token=None,
    character_foe_id=None,
    batch=None,
):
    """Send a saved roll to both groups of every table of its campaign.

    Players get the same roll, except that a character, foe or pet whose
    tokens on that table are all hidden is not named (``character_id`` /
    ``campaign_foe_id`` / ``character_foe_id`` are null), so the dice never
    point at a hidden token.

    An initiative roll for ``token`` (a combatant) carries
    ``"initiative": true`` and, on the token's table, its ``token_id``.
    The roll for a hidden token goes to the GM groups only: players get no
    dice, no card and no hint that it happened. ``batch`` is the id shared
    by the initiative rolls of one request.
    """
    if roll_obj.campaign_id is None:
        return
    tables = list(Table.objects.filter(campaign_id=roll_obj.campaign_id))
    if not tables:
        return
    message = roll_message(roll_obj, user, campaign_foe_id, character_foe_id)
    if token is not None:
        message["initiative"] = True
        message["token_id"] = None
    if batch is not None:
        message["batch"] = batch
    secret = token is not None and token.hidden
    hidden_character = _hidden_anchors(tables, "character_id", roll_obj.character_id)
    hidden_foe = _hidden_anchors(tables, "campaign_foe_id", campaign_foe_id)
    hidden_pet = _hidden_anchors(tables, "character_foe_id", character_foe_id)

    def send():
        for table in tables:
            gm_message = message
            if token is not None and table.pk == token.table_id:
                gm_message = {**message, "token_id": str(token.pk)}
            protocol.group_send(table.gm_group, gm_message)
            if secret:
                continue
            players_message = gm_message
            hidden = {
                "character_id": table.pk in hidden_character,
                "campaign_foe_id": table.pk in hidden_foe,
                "character_foe_id": table.pk in hidden_pet,
            }
            if any(hidden.values()):
                players_message = {
                    **players_message,
                    **{field: None for field, is_hidden in hidden.items() if is_hidden},
                }
            protocol.group_send(table.players_group, players_message)

    transaction.on_commit(send)


def campaign_foe_of(campaign, campaign_foe_id):
    """``campaign_foe_id`` if it names a foe of ``campaign``, else None."""
    if campaign is None or campaign_foe_id is None or isinstance(campaign_foe_id, bool):
        return None
    try:
        campaign_foe_id = int(campaign_foe_id)
    except (TypeError, ValueError):
        return None
    if not 0 < campaign_foe_id <= protocol.MAX_ID:
        return None
    return (
        campaign.campaignfoe_set.filter(pk=campaign_foe_id)
        .values_list("pk", flat=True)
        .first()
    )
