"""The values of a character's vehicle: the catalog vehicle's, changed by its machinery and its damage.

The rule (VH4): every installed machinery that is operational adds its modifiers (``VehicleMachinery.*_modifier``
and ``VehicleMachineryProtection``) to the vehicle's values; failed machinery (the damage table's "a mount fails")
adds nothing. Then the instance's damage applies: engine hits lower the tempo, steering hits the handling, structure
damage and spent shields are taken from the maximum. Tempo stays 0 to 6, size 1 to 5, sensors, shields, structure
and each protection type at least 0.

``vehicle_values`` is the one place this is computed; ``CharacterVehicle`` (its properties and checks), the MCP's
row documents and later the sheet read it.
"""

from dataclasses import dataclass, field

MODIFIED = ("handling", "speed", "size", "structure", "sensors", "shields")


@dataclass(frozen=True)
class VehicleValues:
    """The effective values of a ``CharacterVehicle``.

    ``speed`` (the top speed) and ``handling`` are after engine and steering hits; ``current_speed`` is the
    tracked tempo the vehicle goes at now, at most ``speed``; ``structure_max``, ``shields_max`` and
    ``protection`` (``{ProtectionType: value}`` by type order) are the pool with the machinery; ``structure`` and
    ``shields`` are what is left of them. ``sources`` lists ``(machinery name, {value: amount})`` of the
    machinery that counts.
    """

    handling: int
    speed: int
    size: int
    structure: int
    structure_max: int
    sensors: int
    shields: int
    shields_max: int
    current_speed: int = 0
    protection: dict = field(default_factory=dict)
    sources: tuple = ()


def _clamp(value, low, high=None):
    value = max(value, low)
    return value if high is None else min(value, high)


def installed_machinery(character_vehicle):
    """The ``CharacterVehicleMachinery`` rows of ``character_vehicle`` with their
    machinery and its protection, as ``vehicle_values`` reads them."""
    if not character_vehicle.pk:
        return []
    return list(
        character_vehicle.charactervehiclemachinery_set.select_related(
            "machinery"
        ).prefetch_related("machinery__vehiclemachineryprotection_set__protection_type")
    )


def vehicle_values(character_vehicle, installed=None, base_protection=None):
    """The ``VehicleValues`` of ``character_vehicle``; ``installed`` is
    ``installed_machinery(character_vehicle)`` and ``base_protection`` the
    vehicle's ``get_protection()`` (both read when left out)."""
    vehicle = character_vehicle.vehicle
    if installed is None:
        installed = installed_machinery(character_vehicle)
    if base_protection is None:
        base_protection = vehicle.get_protection()
    totals = {name: getattr(vehicle, name) for name in MODIFIED}
    protection = {row.protection_type: row.value for row in base_protection}
    sources = []
    for row in installed:
        if not row.is_operational:
            continue
        machinery = row.machinery
        changes = {
            name: getattr(machinery, f"{name}_modifier")
            for name in MODIFIED
            if getattr(machinery, f"{name}_modifier")
        }
        for name, amount in changes.items():
            totals[name] += amount
        for extra in machinery.vehiclemachineryprotection_set.all():
            protection[extra.protection_type] = (
                protection.get(extra.protection_type, 0) + extra.value
            )
            changes[f"protection {extra.protection_type}"] = extra.value
        if changes:
            sources.append((str(machinery), changes))

    structure_max = _clamp(totals["structure"], 0)
    shields_max = _clamp(totals["shields"], 0)
    speed = _clamp(_clamp(totals["speed"], 0, 6) - character_vehicle.engine_hits, 0)
    return VehicleValues(
        handling=totals["handling"] - character_vehicle.steering_hits,
        speed=speed,
        current_speed=_clamp(character_vehicle.current_speed, 0, speed),
        size=_clamp(totals["size"], 1, 5),
        structure=_clamp(structure_max - character_vehicle.structure_damage, 0),
        structure_max=structure_max,
        sensors=_clamp(totals["sensors"], 0),
        shields=_clamp(shields_max - character_vehicle.shields_used, 0),
        shields_max=shields_max,
        protection={
            protection_type: _clamp(value, 0)
            for protection_type, value in sorted(
                protection.items(), key=lambda item: (item[0].ordering, item[0].pk)
            )
        },
        sources=tuple(sources),
    )
