"""What the vehicle rules say for one vehicle, in one place: whether it keeps a fuel gauge, and the short rule
texts the sheet's vehicle sidebar shows (rulebook "Fahrzeuge", chapters/vehicles_{de,en}.tex).

Only vehicles with an engine (combustion, electricity, hydrogen, reactor) keep a fuel gauge. Coaches, carts, rowing
boats and sailing ships (muscle power and draught animals, wind) have none: draught animals need feed, sails need
wind. The damage table's first result is the drive's for every vehicle ("Antrieb: Tempo −1"; decided with the
rulebook 2026-11-29). The sheet, the table's panels, the MCP rows and the character sheet PDF all ask ``uses_fuel``.
"""

from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from apps.vehicles.models import Vehicle

#: Drives without an engine, and so without a fuel gauge.
UNPOWERED_DRIVES = frozenset({Vehicle.DRIVE_MUSCLE, Vehicle.DRIVE_WIND})


def uses_fuel(vehicle):
    """Whether the vehicle keeps a fuel gauge: only one with an engine does."""
    return vehicle.drive not in UNPOWERED_DRIVES


@dataclass(frozen=True)
class Rule:
    """One rule of the vehicle sidebar: ``key`` (the topic a panel's help button opens), an icon and the text."""

    key: str
    title: str
    icon: str
    text: str


def vehicle_rules(vehicle, values, wire_pilot=False):
    """The rules that apply to ``vehicle`` with its effective ``values`` (``vehicle_values``), in the panel's order.
    Shields, fuel and the autopilot only where the vehicle has them, the wire pilot's only for a character with a
    data jack (``wire_pilot``)."""
    rules = [
        Rule(
            "structure",
            pgettext_lazy("vehicle", "Structure"),
            "gi gi-lorc-cracked-shield",
            _(
                "How much the vehicle takes before it is a wreck, like a character's wounds. At half its structure "
                "or below the game master rolls once on the damage table. At 0 it is a wreck; if it is moving, it "
                "crashes, and everyone inside takes as many hits as its current speed was. A Mechanics roll repairs one "
                "structure per success, on the road at most half of what is missing."
            ),
        ),
        Rule(
            "protection",
            _("Protection"),
            "gi gi-lorc-checked-shield",
            _(
                "Armour and body catch hits like armour does: hits go against the protection pool first, then "
                "against the structure. After the fight the pool is full again; the structure has to be repaired."
            ),
        ),
    ]
    if values.shields_max:
        rules.append(
            Rule(
                "shields",
                _("Shields"),
                "gi gi-lorc-energy-shield",
                _(
                    "A second protection pool in front of the vehicle's protection. It recovers one point at the "
                    "start of every round while the engine runs."
                ),
            )
        )
    rules += [
        Rule(
            "handling",
            _("Handling"),
            "gi gi-delapouite-steering-wheel",
            _(
                "How well it steers, −3 to +3: as many dice are added to or taken from every Driving roll."
            ),
        ),
        Rule(
            "speed",
            _("Speed"),
            "gi gi-delapouite-speedometer",
            _(
                "Its top speed, 1 to 6, not in kilometres per hour. The sheet tracks how fast it goes now, from "
                "0 (standing still) up to the top speed; shooting from the vehicle counts that current speed. In a "
                "chase the vehicle with the higher current speed rolls one die more per level of difference."
            ),
        ),
        Rule(
            "size",
            _("Size"),
            "gi gi-delapouite-resize",
            _(
                "1 to 5 (motorbike 1, car 2, van 3, lorry 4, tank or ship 5). It counts for ramming, where the "
                "impact is the difference of the sizes, and for cover."
            ),
        ),
        Rule(
            "sensors",
            _("Sensors"),
            "gi gi-lorc-radar-sweep",
            _("The dice the vehicle perceives with itself, through cameras or radar."),
        ),
    ]
    if vehicle.autopilot:
        rules.append(
            Rule(
                "autopilot",
                _("Autopilot"),
                "gi gi-delapouite-mono-wheel-robot",
                _(
                    "The dice it acts with when nobody steers, with one action per round. It follows only simple "
                    "orders, such as “drive there” or “follow that car”."
                ),
            )
        )
    if uses_fuel(vehicle):
        rules.append(
            Rule(
                "fuel",
                _("Fuel"),
                "gi gi-delapouite-jerrycan",
                _(
                    "Kept on a gauge of four steps: full, half, reserve and empty. After a long drive or a chase it "
                    "drops one step. On reserve the minimum roll for manoeuvres is 1 higher; an empty vehicle "
                    "stops at the end of the scene."
                ),
            )
        )
    elif vehicle.drive == Vehicle.DRIVE_MUSCLE:
        rules.append(
            Rule(
                "fuel",
                vehicle.get_drive_display(),
                "gi gi-delapouite-horse-head",
                _(
                    "No fuel gauge: draught animals need feed. They scare easily: after a shot, an explosion or a "
                    "fire nearby the driver rolls Driving; if it fails, they bolt, current speed +1 and handling −2, until "
                    "someone calms them with another roll."
                ),
            )
        )
    else:
        rules.append(
            Rule(
                "fuel",
                vehicle.get_drive_display(),
                "gi gi-delapouite-sailboat",
                _(
                    "No fuel gauge: sails need wind. The game master sets its top speed to 1 to 3 by the weather."
                ),
            )
        )
    rules += [
        Rule(
            "damage",
            _("Damage table"),
            "gi gi-lorc-cog",
            _(
                "Rolled with one d6 when the structure falls to half or below: 1–2 drive, top speed −1 (the engine, "
                "the team, the rowers or the rigging); 3–4 steering, handling −1; 5 a machinery fails; 6 fire, one "
                "structure per round until someone puts it out. Results add up. A Mechanics roll with minimum roll "
                "+1 mends one."
            ),
        ),
        Rule(
            "mounts",
            pgettext_lazy("vehicle", "Machinery"),
            "gi gi-lorc-gears",
            _(
                "Mounts hold weapons or equipment, such as a gun on the roof. Machinery adds to the vehicle's "
                "values while it works; a failed one counts for nothing until it is mended."
            ),
        ),
        Rule(
            "rolls",
            _("Rolls"),
            "fas fa-dice-five",
            _(
                "Driving: the skill plus the handling. Aircraft, ships and spaceships also need the knowledge "
                "Aviation, Seafaring or Astronomy, else minimum roll +2. Shooting from a moving vehicle: minimum roll "
                "+1, from current speed 4 +2, nothing while it stands; the driver who shoots has +2 on the shot and on the next Driving roll."
            ),
        ),
    ]
    if wire_pilot:
        rules.append(
            Rule(
                "wire_pilot",
                _("Wire pilot"),
                "gi gi-delapouite-plug",
                _(
                    "With a data jack the character jacks into the vehicle; jacking in costs an action, and so does "
                    "jacking out. Jacked in, they steer without the remote-control penalty and roll one die more on "
                    "Driving and on rolls with the vehicle's sensors and the weapons on its mounts, and the vehicle "
                    "gets an extra action. A wire pilot is jacked into one vehicle at a time. If the vehicle crashes, "
                    "the wire pilot gains Geschockt 2; if the data jack fails (ICE, an energy deficit), they are "
                    "jacked out at once."
                ),
            )
        )
    return rules
