"""The body modification tab (characters/fragments/body_modifications.html): the body
plate with its socket locations around the figure, and the instruments for energy and
biostrain, in the vehicle tab's visual language (``vehicle_sheet``).

The rules come from the rulebook ("Körpermodifikationen"):

- Biostrain: half of it, rounded up, is added to the minimum roll of every healing
  (and of spells where the world has magic). Above 5, 10 and 15 the character's
  Endurance drops by 1, 2 or 3 and every rest roll has as many dice fewer.
- Energy (``apps.characters.energy``): a deficit takes consumers offline; a surplus of
  10 mA or more risks a discharge whenever an activatable modification is switched on
  (a Resistance roll, the minimum roll raised by the surplus).
"""

import math
from dataclasses import dataclass, field

from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from apps.body_modifications.models import SocketLocation

#: Where a socket location sits on the plate (a grid area around the figure).
SOCKET_PLACES = {
    "head": "head",
    "left_arm": "left-arm",
    "right_arm": "right-arm",
    "torso": "torso",
    "left_leg": "left-leg",
    "right_leg": "right-leg",
}
#: The biostrain track's length and its tiers (the rulebook's "greater than").
STRAIN_TRACK = 20
STRAIN_TIERS = (5, 10, 15)
#: From this surplus on, switching on an activatable modification risks a discharge.
SURPLUS_RISK_MA = 10


@dataclass
class Roll:
    """A roll of a powered modification: ``dice_roll`` ("2d6+1") or ``dice`` (d6)."""

    label: str
    header: str
    dice: int = 0
    dice_roll: str = ""


@dataclass
class ModRow:
    """An installed modification: the character's row, its power state and rolls."""

    row: object
    state: str
    rolls: list = field(default_factory=list)

    @property
    def modification(self):
        return self.row.body_modification


@dataclass
class Socket:
    """A socket location of the character's body: what is installed there and how
    many sockets are free (``Character.sockets``, the lineage and its modifiers)."""

    location: object
    place: str
    free: int
    rows: list

    @property
    def used(self):
        return sum(mod.row.socket_amount for mod in self.rows)

    @property
    def total(self):
        return self.free + self.used

    @property
    def pips(self):
        """``True`` per used socket, ``False`` per free one (at most 8 shown)."""
        return ([True] * self.used + [False] * max(self.free, 0))[:8]


@dataclass
class Strain:
    """The biostrain and what it does now."""

    value: int
    magic: bool

    @property
    def tier(self):
        return sum(1 for limit in STRAIN_TIERS if self.value > limit)

    @property
    def minimum_roll(self):
        """Added to the minimum roll of healing (and spells)."""
        return math.ceil(max(self.value, 0) / 2)

    @property
    def cells(self):
        """The track: ``(index, filled, tier_start)`` for 1..20 (more strain fills it)."""
        return [
            (n, n <= self.value, n - 1 in STRAIN_TIERS)
            for n in range(1, STRAIN_TRACK + 1)
        ]

    @property
    def effects(self):
        """The rulebook's effects of the current biostrain, as short lines."""
        lines = []
        if self.minimum_roll:
            lines.append(
                (_("Healing and spells") if self.magic else _("Healing"))
                + ": "
                + str(_("minimum roll +%(amount)s") % {"amount": self.minimum_roll})
            )
        if self.tier:
            lines.append(
                ngettext(
                    "Endurance −%(tier)s, %(tier)s rest die fewer",
                    "Endurance −%(tier)s, %(tier)s rest dice fewer",
                    self.tier,
                )
                % {"tier": self.tier}
            )
        return lines

    @property
    def next_limit(self):
        """The next tier's limit, or None above the last."""
        return next((limit for limit in STRAIN_TIERS if self.value <= limit), None)


@dataclass
class Energy:
    """The energy balance (``Character.body_modification_power``) as a meter."""

    power: object

    @property
    def supply(self):
        return self.power.supply

    @property
    def demand(self):
        return self.power.demand

    @property
    def shortfall(self):
        return self.power.shortfall

    @property
    def free(self):
        return max(self.power.balance, 0)

    @property
    def percent(self):
        """The powered draw as a share of the supply, 0..100."""
        if self.supply <= 0:
            return 100 if self.power.wanted else 0
        return min(round(100 * self.demand / self.supply), 100)

    @property
    def surplus_risk(self):
        return self.free >= SURPLUS_RISK_MA


@dataclass
class BodyPanel:
    sockets: list
    energy: Energy
    strain: Strain

    @property
    def is_empty(self):
        return not any(socket.rows for socket in self.sockets)


def _rolls(character, row):
    """The rolls the sidebar offers for a powered modification (``sidebar/body_modification.html``)."""
    mod = row.body_modification
    rolls = []
    if mod.dice_roll_string:
        rolls.append(
            Roll(
                label=str(_("Roll")),
                header=str(mod),
                dice_roll=mod.dice_roll_string,
            )
        )
    if mod.attribute_id:
        value = character.characterattribute_set.get(attribute=mod.attribute).value
        rolls.append(
            Roll(mod.attribute.name, f"{mod} - {mod.attribute.name}", dice=value)
        )
    if mod.skill_id:
        value = character.characterskill_set.get(skill=mod.skill).value
        rolls.append(Roll(mod.skill.name, f"{mod} - {mod.skill.name}", dice=value))
    if mod.knowledge_id and mod.knowledge in character.knowledge_dict():
        value = character.knowledge_breakdown(mod.knowledge).total
        rolls.append(
            Roll(mod.knowledge.name, f"{mod} - {mod.knowledge.name}", dice=value)
        )
    return rolls


def body_panel(character):
    """The tab's content: every socket location with its installed modifications in
    plate order, the energy meter and the biostrain track."""
    power = character.body_modification_power()
    rows = list(
        character.characterbodymodification_set.select_related(
            "socket_location",
            "body_modification__attribute",
            "body_modification__skill",
            "body_modification__knowledge",
            "body_modification__created_by",
        ).order_by("created_at", "pk")
    )
    sockets = []
    for location in SocketLocation.objects.all():
        here = [row for row in rows if row.socket_location_id == location.pk]
        mods = []
        for row in here:
            state = power.state(row)
            mods.append(
                ModRow(row, state, _rolls(character, row) if state == "on" else [])
            )
        sockets.append(
            Socket(
                location=location,
                place=SOCKET_PLACES.get(location.identifier, "extra"),
                free=character.sockets(location.identifier),
                rows=mods,
            )
        )
    return BodyPanel(
        sockets=sockets,
        energy=Energy(power),
        strain=Strain(
            character.bio_strain, bool(character.extension_enabled.get("magic"))
        ),
    )
