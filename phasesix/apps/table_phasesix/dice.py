"""PhaseSix's dice rules for Taflor: the ``phasesix`` dice system.

Taflor's core rolls plain ``NdS±M``. PhaseSix adds its own rules here
(Taflor S4-E7/E7b, SPEC §8.5):

- A D6 explodes: every 6 rolls again, and the die is the sum of its throws
  (6 + 5 = 11). Other dice are one throw.
- A roll's dice are faces ``{value, sides, exploded}`` in throw order. A die's
  faces come in a row with the exploded ones first, so a die is its faces up to
  the first one not marked ``exploded``.
- A D6 die of 11 or more is a crit, of 17 or more a megacrit, unless the roll
  cannot crit (burst fire). A die reaching the roll's minimum is a success.
  The roll's ``classes`` name each kind that occurs (megacrit, crit, success),
  or ``fail`` when no die reaches the minimum.
- ``ext.phasesix`` carries ``{minimum, can_crit}`` for the client plugin's chips
  and its successes line.
- A table roll's ``context`` comes from the sender. It may rule out crits
  (``{"can_crit": False}``, burst fire), never choose the minimum: that is the
  minimum of the roll's actor, which Taflor checks and puts under
  ``context["taflor"]["actor"]`` (``roll_context``, ``context_actor``).
- Initiative: a character rolls its quickness in D6, a foe or a pet its
  dexterity, at least one die. Where the campaign rolls with real dice, it is
  entered by hand.

The functions here work on plain data and need nothing from ``taflor_server``.
``dice_system.PhaseSixDice``, the ``DiceSystem`` the host returns, wraps them
into ``RollResult`` and ``InitiativeSpec``.
"""

import re
from dataclasses import dataclass

from django.utils.translation import gettext as _

SYSTEM_ID = "phasesix"
#: Only this die explodes, on its highest face.
EXPLODING_SIDES = 6
CRIT = 11
MEGACRIT = 17
#: The minimum of a roll that names none (``campaigns.Roll.minimum_roll``).
DEFAULT_MINIMUM = 5
#: At most this many dice per roll, as Taflor's core allows without a dice
#: system (``campaigns.Roll.results_csv`` has room for them).
MAX_DICE = 100
#: A die explodes at most this often, and the rest of its chain is cut off.
MAX_CHAIN = 20
#: The classes from best to worst, the order of a roll's ``classes``.
CLASSES = ("megacrit", "crit", "success", "fail")

#: The declarative spec the client gets with the system (``DiceSystem.spec``).
SPEC = {
    "explode": {"sides": EXPLODING_SIDES, "on": EXPLODING_SIDES},
    "crit": CRIT,
    "megacrit": MEGACRIT,
    "minimum": DEFAULT_MINIMUM,
}

ROLL_RE = re.compile(
    r"^\s*(\d{1,3})?\s*[dDwW]\s*(\d{1,4})\s*(?:([+-])\s*(\d{1,4}))?\s*$"
)


@dataclass(frozen=True)
class RollPlan:
    """A parsed expression: ``count`` dice of ``sides`` plus ``modifier``."""

    count: int
    sides: int
    modifier: int = 0

    @property
    def expression(self):
        if not self.modifier:
            return f"{self.count}d{self.sides}"
        return f"{self.count}d{self.sides}{self.modifier:+d}"


def parse(expression):
    """``"3d6+1"`` (also ``W``, ``d6`` for one die) as a ``RollPlan``.
    ValueError for anything else and for more than ``MAX_DICE``. ``0d6`` is
    no die, as a sheet rolls an attribute of 0."""
    match = ROLL_RE.match(expression if isinstance(expression, str) else "")
    if match is None:
        raise ValueError(f"not a PhaseSix roll: {expression!r}")
    count = int(match[1] or 1)
    sides = int(match[2])
    if not 0 <= count <= MAX_DICE or sides < 2:
        raise ValueError(f"not a PhaseSix roll: {expression!r}")
    modifier = int(match[4] or 0) * (-1 if match[3] == "-" else 1)
    return RollPlan(count, sides, modifier)


def throw_die(sides, rng):
    """The throws of one die: a D6 rolls again on every 6."""
    throws = [rng.randint(1, sides)]
    while (
        sides == EXPLODING_SIDES
        and throws[-1] == EXPLODING_SIDES
        and len(throws) <= MAX_CHAIN
    ):
        throws.append(rng.randint(1, sides))
    return throws


def die_chain(value, sides=EXPLODING_SIDES):
    """The throws of a die stored as their sum (``campaigns.Roll.results_csv``).

    A D6 explodes on every 6, so its stored value is never a multiple of 6:
    11 can only be 6 + 5, 17 only 6 + 6 + 5."""
    if sides != EXPLODING_SIDES or value < 1 or value % EXPLODING_SIDES == 0:
        return [value]
    return [EXPLODING_SIDES] * (value // EXPLODING_SIDES) + [value % EXPLODING_SIDES]


def faces(throws, sides):
    """One die's throws as faces, ``exploded`` on every throw that rolled
    again."""
    last = len(throws) - 1
    return [
        {"value": value, "sides": sides, "exploded": index < last}
        for index, value in enumerate(throws)
    ]


def die_values(dice):
    """The dice of a list of faces, each as the sum of its faces: a die ends
    at the first face not marked ``exploded``."""
    values = []
    running = 0
    for face in dice:
        running += face["value"]
        if not face.get("exploded"):
            values.append(running)
            running = 0
    if running:
        values.append(running)
    return values


def can_crit(sides, crits_allowed=True):
    """Whether a die of 11 or more is a crit: only an exploded D6 reaches it,
    and only in a mode that can crit."""
    return crits_allowed and sides == EXPLODING_SIDES


def roll_classes(values, minimum, crits):
    """The classes of a roll of dice ``values``, best first: ``megacrit`` and
    ``crit`` when a die reaches 17 or 11 (``crits`` from ``can_crit``),
    ``success`` when one reaches ``minimum``, else ``fail``."""
    found = set()
    for value in values:
        if crits and value >= MEGACRIT:
            found.add("megacrit")
        if crits and value >= CRIT:
            found.add("crit")
        if value >= minimum:
            found.add("success")
    if "success" not in found:
        found.add("fail")
    return [name for name in CLASSES if name in found]


def ext(minimum, crits):
    """The roll's ``ext``: what the client plugin needs to class single dice
    and count the successes."""
    return {SYSTEM_ID: {"minimum": int(minimum), "can_crit": bool(crits)}}


#: Taflor's key in a roll's context: the server's checked ``{"actor", "token"}``
#: (``taflor_server.dice.CONTEXT_SERVER_KEY``), never the sender's.
CONTEXT_SERVER_KEY = "taflor"


def context_actor(context):
    """The ``SourceRef`` dict of the actor Taflor checked for a roll and put
    into its ``context``, or None: a roll for nobody, and Taflor 0.10, which
    passes an empty context."""
    server = context.get(CONTEXT_SERVER_KEY) if isinstance(context, dict) else None
    actor = server.get("actor") if isinstance(server, dict) else None
    return actor if isinstance(actor, dict) else None


def roll_context(context, minimum=DEFAULT_MINIMUM):
    """The context ``evaluate`` rolls a table roll with: ``minimum`` (the
    actor's), and ``can_crit`` False only when the sender's ``context`` rules
    crits out. The sender's own ``minimum`` and a ``can_crit`` of True count
    for nothing."""
    checked = {"minimum": minimum}
    if isinstance(context, dict) and context.get("can_crit") is False:
        checked["can_crit"] = False
    return checked


def clean_context(context):
    """The roll's minimum and whether it may crit, from a checked context
    (``roll_context``) or a roll's ``ext.phasesix``
    (``{"minimum": 4, "can_crit": False}``), with the defaults for what it
    lacks. A minimum below 1 is 1: every die succeeds either way."""
    context = context if isinstance(context, dict) else {}
    minimum = context.get("minimum")
    if isinstance(minimum, bool) or not isinstance(minimum, int):
        minimum = DEFAULT_MINIMUM
    return max(minimum, 1), context.get("can_crit") is not False


def evaluate(plan, context, rng):
    """Roll ``plan`` with ``rng`` (``random`` or a ``random.Random``) and a
    checked ``context`` (``roll_context``): the fields of a ``RollResult`` as
    a dict."""
    minimum, crits_allowed = clean_context(context)
    throws = [throw_die(plan.sides, rng) for _die in range(plan.count)]
    crits = can_crit(plan.sides, crits_allowed)
    values = [sum(die) for die in throws]
    return {
        "expression": plan.expression,
        "dice": [face for die in throws for face in faces(die, plan.sides)],
        "total": sum(values) + plan.modifier,
        "classes": roll_classes(values, minimum, crits),
        "detail": {"modifier": plan.modifier},
        "ext": ext(minimum, crits),
    }


#: Markdown emphasis, ``*word*`` or ``**word**``: the campaign page renders it, the table
#: shows a roll's texts as they are.
EMPHASIS_RE = re.compile(r"(\*{1,2})(?=\S)(.+?)(?<=\S)\1")


def plain_text(text):
    """``text`` without Markdown emphasis, a space kept where the emphasis ran into a
    word: "Initiative (*Quickness*d6)" becomes "Initiative (Quickness d6)"."""
    if not text:
        return text

    def plain(match):
        rest = text[match.end() : match.end() + 1]
        return match.group(2) + (" " if rest.isalnum() else "")

    return EMPHASIS_RE.sub(plain, text)


def initiative(source, roll_on_site=True):
    """How ``source`` rolls initiative, as the fields of an ``InitiativeSpec``:
    ``{"expression", "tiebreak", "label"}``, ``{"manual": True}`` when the
    campaign rolls with real dice (``roll_on_site`` off), or None for a source
    PhaseSix has no rule for.

    A character (``characters.Character``) rolls its quickness in D6 and
    breaks a tie on quickness, then deftness. A foe (``rules.Foe``) or a pet
    (``characters.CharacterFoe``) rolls its dexterity and breaks a tie on
    it. Without the attribute, or at 0, it rolls one die, as the old table
    did."""
    from apps.characters.models import Character, CharacterFoe
    from apps.rules.models import Foe

    if isinstance(source, Character):
        quickness = _attribute(source, "quickness")
        dice, tiebreak = quickness, (quickness, _attribute(source, "deftness"))
        label = plain_text(_("Initiative (*Quickness*d6)"))
    elif isinstance(source, CharacterFoe | Foe):
        dice = (source.foe if isinstance(source, CharacterFoe) else source).dexterity
        tiebreak = (dice, dice)
        label = plain_text(_("Initiative (*Dexterity*d6)"))
    else:
        return None
    if not roll_on_site:
        return {"manual": True}
    return {
        "expression": f"{min(max(dice or 0, 1), MAX_DICE)}d{EXPLODING_SIDES}",
        "tiebreak": tiebreak,
        "label": label,
    }


def _attribute(character, identifier):
    from apps.characters.models import CharacterAttribute

    try:
        return character.get_attribute_value(identifier) or 0
    except CharacterAttribute.DoesNotExist:
        return 0
