"""What the sheet's vehicle tab shows of a character's vehicles (``characters/fragments/vehicles.html``).

Every value comes from ``CharacterVehicle.values()`` (``apps.vehicles.values.vehicle_values``): the vehicle's,
changed by its operational machinery and its damage. The tab draws each vehicle in the center of a plate with its
mounts around it (``SLOT_PLACES``), and next to it the values, the protection pool, the shields, the fuel gauge, the
damage table's results and the rolls of the rules (rulebook "Fahrzeuge und Drohnen"): Fahren with the handling, the
sensors, the autopilot, and the attacks of installed weapons.
"""

from dataclasses import dataclass, field

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, pgettext

from apps.characters.models import CharacterVehicle

#: Where the mounts sit around the vehicle, in order; more mounts line up below it.
SLOT_PLACES = (
    "top",
    "right",
    "bottom",
    "left",
    "top-left",
    "top-right",
    "bottom-right",
    "bottom-left",
)

#: The places a mount with a side (``VehicleMount.position``) takes on the plate, the first free one: the
#: front at the top, the rear at the bottom, the left (port) on the left, the right (starboard) on the right.
#: The other positions (top, bottom, center) and mounts without one fill the free places in ``SLOT_PLACES``.
POSITION_PLACES = {
    "front": ("top", "top-left", "top-right"),
    "rear": ("bottom", "bottom-left", "bottom-right"),
    "left": ("left", "top-left", "bottom-left"),
    "right": ("right", "top-right", "bottom-right"),
}


def slot_places(mounts):
    """The plate place of each of ``mounts`` (in order), or "extra" for those below the plate.

    Mounts with a side take the first free place of their side first, in their order; when their side is full
    they go below the plate rather than on another side. Then the others fill the free places in today's
    order (``SLOT_PLACES``), so a vehicle without positions looks as before.
    """
    places = [None] * len(mounts)
    taken = set()
    for index, mount in enumerate(mounts):
        preferred = POSITION_PLACES.get(mount.position)
        if preferred:
            place = next((p for p in preferred if p not in taken), "extra")
            places[index] = place
            taken.add(place)
    free = [place for place in SLOT_PLACES if place not in taken]
    for index, place in enumerate(places):
        if place is None:
            places[index] = free.pop(0) if free else "extra"
    return places


#: The Game Icon of a vehicle type's kind, when the vehicle has no image.
KIND_ICONS = {
    "ground": "gi-delapouite-city-car",
    "air": "gi-delapouite-helicopter",
    "water": "gi-delapouite-sailboat",
    "space": "gi-delapouite-spaceship",
    "drone": "gi-delapouite-delivery-drone",
}

#: The Game Icon of a mount's kind.
MOUNT_ICONS = {
    "weapon": "gi-delapouite-crosshair",
    "equipment": "gi-delapouite-toolbox",
    "armor": "gi-delapouite-attached-shield",
}

#: The knowledge each kind's drivers need (rules: "Fahren"); without it the minimum roll rises by 2.
KIND_KNOWLEDGE = {
    "air": gettext_lazy("Aviation"),
    "water": gettext_lazy("Seafaring"),
    "space": gettext_lazy("Astronomy"),
}

#: The fuel gauge from empty to full, so it fills to the right.
FUEL_LEVELS = (0, 1, 2, 3)


@dataclass
class Slot:
    mount: object
    place: str
    icon: str
    installed: object = None
    #: The mount's position named for the vehicle's kind (Backbord, Fahrerseite), "" without one.
    position_label: str = ""

    @property
    def place_text(self):
        """Where the mount sits: its position's name and its own name, once if they're the same."""
        name = self.mount.name or ""
        # A name that says the position already ("Steuerbordrumpf" at Steuerbord) needs no prefix.
        if not self.position_label or self.position_label.casefold() in name.casefold():
            return name
        return f"{self.position_label}, {name}" if name else self.position_label

    @property
    def machinery(self):
        return self.installed.machinery if self.installed else None

    @property
    def is_operational(self):
        return self.installed is None or self.installed.is_operational


@dataclass
class Roll:
    key: str
    label: str
    dice: int
    header: str
    description: str = ""
    icon: str = "fas fa-dice-five"
    #: False for a weapon's attack mode without crits (burst fire).
    can_crit: bool = True


@dataclass
class ProtectionPool:
    protection_type: object
    total: int
    used: int

    @property
    def available(self):
        return max(self.total - self.used, 0)


@dataclass
class VehiclePanel:
    row: CharacterVehicle
    values: object
    slots: list
    extra_slots: list
    protection: list
    rolls: list
    kind_icon: str
    sources: tuple = ()
    fuel_levels: list = field(default_factory=list)
    #: Kabelpilot (apps.characters.wire_pilot): whether the character could jack in now (a working data jack),
    #: and whether they steer this vehicle jacked in.
    can_wire_pilot: bool = False
    jacked_in: bool = False

    @property
    def vehicle(self):
        return self.row.vehicle

    @property
    def catalog_name(self):
        """The catalog vehicle's name for the subtitle, or None: only beside
        the character's own name, and only if it says something the own name
        and the type don't (a "Van" of the type "Van" shows no "Van Van")."""
        own = self.row.name.strip().casefold()
        catalog = self.vehicle.name.strip()
        if not own or catalog.casefold() in (own, str(self.vehicle.type).casefold()):
            return None
        return catalog

    @property
    def tempo_steps(self):
        """The tempo gauge: ``(step, reached)`` for each step 1 to the top
        speed; the current tempo fills them from the left."""
        values = self.values
        return [(n, n <= values.current_speed) for n in range(1, values.speed + 1)]

    @property
    def structure_percent(self):
        values = self.values
        if not values.structure_max:
            return 0
        return round(100 * values.structure / values.structure_max)


def _skill_value(character, name_en):
    row = (
        character.characterskill_set.with_skill().filter(skill__name_en=name_en).first()
    )
    return row.value if row else 0


def _damage_potential(weapon):
    for row in weapon.weaponkeyword_set.all():
        if row.keyword.identifier == "damage_potential":
            return row.value
    return 0


def vehicle_rolls(row, values, driving, shooting, jacked_in=False):
    """The rolls of a character's vehicle: Fahren with the handling, the
    sensors, the autopilot and an attack per mode of each installed,
    operational weapon. A wire pilot (``jacked_in``) rolls one die more on
    Fahren, the sensors and the mounts' weapons (rulebook, Kabelpiloten)."""
    from apps.characters.wire_pilot import DRIVING_BONUS

    vehicle = row.vehicle
    name = row.display_name
    bonus = DRIVING_BONUS if jacked_in else 0
    wired = (". " + str(_("Wire pilot: +1 die"))) if jacked_in else ""
    rolls = []
    description = _("Driving with handling %(handling)+d") % {
        "handling": values.handling
    }
    knowledge = KIND_KNOWLEDGE.get(vehicle.type.kind)
    if knowledge:
        description += ". " + _(
            "Without the knowledge %(knowledge)s: minimum roll +2"
        ) % {"knowledge": knowledge}
    rolls.append(
        Roll(
            "drive",
            _("Driving"),
            max(driving + values.handling, 0) + bonus,
            f"{name}: {_('Driving')}",
            description + wired,
            "gi gi-delapouite-steering-wheel",
        )
    )
    if values.sensors:
        rolls.append(
            Roll(
                "sensors",
                _("Sensors"),
                values.sensors + bonus,
                f"{name}: {_('Sensors')}",
                str(_("The vehicle's own perception")) + wired,
                "gi gi-lorc-radar-sweep",
            )
        )
    if vehicle.autopilot:
        rolls.append(
            Roll(
                "autopilot",
                _("Autopilot"),
                vehicle.autopilot,
                f"{name}: {_('Autopilot')}",
                _("Without a driver, one action per round"),
                "gi gi-delapouite-mono-wheel-robot",
            )
        )
    # Shooting from a moving vehicle counts the tempo it goes at now, not its
    # top speed (rulebook decision 12); standing, it costs nothing.
    if values.current_speed >= 4:
        from_vehicle = _(
            "Shooting from the vehicle: minimum roll +2 (current speed 4 or more)"
        )
    elif values.current_speed:
        from_vehicle = _("Shooting from the vehicle: minimum roll +1")
    else:
        from_vehicle = _("Shooting from the standing vehicle: no penalty")
    for installed in row.charactervehiclemachinery_set.all():
        weapon = installed.machinery.weapon
        if weapon is None or not installed.is_operational:
            continue
        potential = _damage_potential(weapon)
        for mode in weapon.attack_modes.all():
            rolls.append(
                Roll(
                    f"attack-{installed.pk}-{mode.pk}",
                    f"{installed.machinery}: {mode}",
                    max(shooting + mode.dice_bonus + potential, 0) + bonus,
                    f"{name}: {installed.machinery} ({mode})",
                    str(from_vehicle) + wired,
                    "gi gi-delapouite-crosshair",
                    can_crit=mode.can_crit,
                )
            )
    return rolls


def offered_machinery(character, user):
    """The machinery ``user`` may install on the character's vehicles (the
    sheet's slots and the MCP): canon of its extensions, and the homebrew of the
    character, its campaign and its master plot, the campaign's hidden homebrew
    only for its game master (as ``CharacterObject.sees_secrets``)."""
    from apps.homebrew.models import lore_plot_of
    from apps.homebrew.visibility import sees_campaign_secrets
    from apps.vehicles.models import VehicleMachinery

    campaign = character.pc_or_npc_campaign
    canon = VehicleMachinery.objects.without_homebrew().for_extensions(
        character.extensions.all()
    )
    homebrew = VehicleMachinery.objects.homebrew(
        character=character,
        campaign=campaign,
        plot=lore_plot_of(character),
        secrets=campaign is None or sees_campaign_secrets(campaign, user),
    )
    return VehicleMachinery.objects.filter(
        pk__in=canon.values("pk").union(homebrew.values("pk"))
    )


def fitting_machinery(character, user, mount):
    """The offered machinery that fits ``mount``: its kind, not larger; the
    largest first."""
    return (
        offered_machinery(character, user)
        .filter(kind=mount.kind, size__lte=mount.size)
        .select_related("weapon")
        .prefetch_related("vehiclemachineryprotection_set__protection_type")
        .order_by("-size", "name_de", "pk")
    )


def source_labels(sources):
    """The machinery that changes the values (``VehicleValues.sources``), with
    readable labels: ``[(machinery, [(label, amount), ...]), ...]``."""
    labels = {
        "handling": _("Handling"),
        "speed": _("Speed"),
        "size": _("Size"),
        "structure": pgettext("vehicle", "Structure"),
        "sensors": _("Sensors"),
        "shields": _("Shields"),
    }
    return [
        (
            name,
            [
                (labels.get(key, key.removeprefix("protection ")), amount)
                for key, amount in changes.items()
            ],
        )
        for name, changes in sources
    ]


def machinery_effects(machinery):
    """What ``machinery`` changes on a vehicle while installed and operational,
    as ``[(label, amount), ...]`` (``source_labels``'s labels)."""
    from apps.vehicles.values import MODIFIED

    changes = {
        name: getattr(machinery, f"{name}_modifier")
        for name in MODIFIED
        if getattr(machinery, f"{name}_modifier")
    }
    for extra in machinery.vehiclemachineryprotection_set.all():
        changes[f"protection {extra.protection_type}"] = extra.value
    return source_labels([(str(machinery), changes)])[0][1]


def vehicle_panels(character):
    """The ``VehiclePanel`` of each of the character's vehicles, in order."""
    rows = list(
        character.charactervehicle_set.with_vehicle()
        .select_related("vehicle__type")
        .prefetch_related(
            "vehicle__vehiclemount_set",
            "charactervehicleprotectionused_set",
            "charactervehiclemachinery_set__machinery__weapon__attack_modes",
            "charactervehiclemachinery_set__machinery__weapon__weaponkeyword_set__keyword",
        )
    )
    if not rows:
        return []
    from apps.characters.wire_pilot import can_wire_pilot

    driving = _skill_value(character, "Driving")
    shooting = _skill_value(character, "Shooting")
    # Whether the jack works, once per character (it is a power state of the body modifications).
    can_pilot = can_wire_pilot(character)
    panels = []
    for row in rows:
        values = row.values()
        jacked_in = row.jacked_in and can_pilot
        installed = {
            item.mount_id: item for item in row.charactervehiclemachinery_set.all()
        }
        mounts = list(row.vehicle.vehiclemount_set.all())
        kind = row.vehicle.type.kind
        slots = [
            Slot(
                mount,
                place,
                MOUNT_ICONS.get(mount.kind, "gi-lorc-cog"),
                installed.get(mount.pk),
                mount.position_label(kind),
            )
            for mount, place in zip(mounts, slot_places(mounts), strict=True)
        ]
        used = {
            spent.protection_type_id: spent.value
            for spent in row.charactervehicleprotectionused_set.all()
        }
        panels.append(
            VehiclePanel(
                row=row,
                values=values,
                slots=[slot for slot in slots if slot.place != "extra"],
                extra_slots=[slot for slot in slots if slot.place == "extra"],
                protection=[
                    ProtectionPool(
                        protection_type, total, used.get(protection_type.pk, 0)
                    )
                    for protection_type, total in values.protection.items()
                    if total
                ],
                rolls=vehicle_rolls(row, values, driving, shooting, jacked_in),
                kind_icon=KIND_ICONS.get(
                    row.vehicle.type.kind, "gi-delapouite-city-car"
                ),
                sources=source_labels(values.sources),
                fuel_levels=[
                    (level, dict(CharacterVehicle.FUEL_CHOICES)[level])
                    for level in FUEL_LEVELS
                ],
                can_wire_pilot=can_pilot,
                jacked_in=jacked_in,
            )
        )
    return panels
