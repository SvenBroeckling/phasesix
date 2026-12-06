"""Vehicles and drones (extension ``vehicles``) as documents, on the shared ``rules_objects`` spec:
``/vehicles/<id>.md`` with their protection pool, mounts and stations as lists and their image, the vehicle
types (``/vehicle-types/<id>.md``) and the machinery for the mounts (``/vehicle-machinery/<id>.md``). Superusers
create canon in ``/extensions/<identifier>/<segment>/index.md``; vehicles also have homebrew lists for campaigns,
characters and master plots. A character's vehicles are a relation in ``character_gear``.
"""

from dataclasses import dataclass

from django.core.exceptions import ValidationError

from apps.armory.models import Item, ProtectionType, Weapon
from apps.knowledge.kinds.rules_objects import (
    Choice,
    ObjectDoc,
    ObjectSpec,
    RowList,
    canon_list_patterns,
    everything,
    homebrew_list_patterns,
    object_patterns,
    object_searcher,
)
from apps.vehicles.models import (
    MOUNT_KIND_CHOICES,
    MOUNT_POSITION_CHOICES,
    Vehicle,
    VehicleMachinery,
    VehicleMachineryProtection,
    VehicleMount,
    VehicleProtection,
    VehicleStation,
    VehicleType,
)

SIZE_HINT = "1 (small), 2 (medium) or 3 (large)"


@dataclass(frozen=True)
class OrderedRowList(RowList):
    """A :class:`RowList` whose rows keep their ids when the list is written: the first rows are updated in
    place, in the list's order, the rest are added or deleted. Characters' installed machinery points at a
    vehicle's mounts, so rewriting the mounts keeps it on the mounts that stay."""

    def rows(self, obj):
        return self.model.objects.filter(**{self.owner: obj}).order_by("ordering", "pk")

    def replace(self, obj, rows):
        current = list(self.rows(obj))
        for position, values in enumerate(rows, start=1):
            fresh = self.model(**{self.owner: obj}, **values, ordering=position)
            if position <= len(current):
                row = current[position - 1]
                for field in self.model._meta.concrete_fields:
                    if not field.primary_key:
                        setattr(row, field.attname, getattr(fresh, field.attname))
                row.save()
            else:
                fresh.save()
        for row in current[len(rows) :]:
            row.delete()


def _check_default_machinery(name, row):
    """A mount's default machinery fits it (same kind, not larger)."""
    machinery = row.get("default_machinery")
    if machinery is None:
        return
    mount = VehicleMount(kind=row["kind"], size=row.get("size") or 2)
    if not mount.fits(machinery):
        raise ValidationError(
            f"{name}.default_machinery: {machinery} ({machinery.get_kind_display()}, "
            f"{machinery.get_size_display()}) does not fit a {mount.get_kind_display()} "
            f"mount of size {mount.get_size_display()}"
        )


def canon_only(model):
    """A :class:`Choice` of ``model``'s canon rows, not named in the hint (long lists)."""
    return Choice(lambda user, obj: model.objects.without_homebrew(), listed=False)


VEHICLE_TYPE = ObjectSpec(
    key="vehicle-type",
    segment="vehicle-types",
    model=VehicleType,
    singular="vehicle type",
    fields={
        "name": "The type's name, such as car, motorbike or sailing ship.",
        "description": "What it is, as Markdown.",
        "kind": "What it moves on.",
        "ordering": "Its place among the types, 0 to 1000 (lower first).",
    },
    translated=("name", "description"),
    codes={"kind": VehicleType.KIND_CHOICES},
    ranges={"ordering": (0, 1000)},
    required=("name", "kind"),
    category=None,
    lore=False,
    values=lambda vehicle_type: {"kind": vehicle_type.get_kind_display()},
)

VEHICLE = ObjectSpec(
    key="vehicle",
    segment="vehicles",
    model=Vehicle,
    singular="vehicle",
    fields={
        "name": "The vehicle's name.",
        "description": "What it is, as Markdown.",
        "type": "The vehicle type, by name or id.",
        "handling": "-3 to 3: dice added to or taken from rolls on Driving.",
        "speed": "The top speed, 1 to 6: a level, not in km/h (bicycle 1, city car 3, jet 6).",
        "size": "1 to 5 (motorbike 1, car 2, van 3, lorry 4, tank or ship 5): ramming and cover.",
        "structure": "Its health, 0 to 1000.",
        "sensors": "Dice for its own perception, 0 to 20.",
        "autopilot": "Dice it acts with without a driver, 0 to 20; 0 means it needs a driver.",
        "seats": "People it carries, 0 to 10000.",
        "cargo": "Cargo in kg, 0 to 10000000.",
        "drive": "What drives it.",
        "shields": (
            "A second protection pool before its protection that recovers 1 per round while the engine "
            "runs, 0 to 100; 0 means none (big vehicles and spaceships)."
        ),
        "concealment": "How well it can be hidden, 0 to 100.",
        "price": "The price, 0 to 99999999.99.",
        "rarity": "The rarity, by code or name.",
        "protection": "",
        "mounts": "",
        "stations": "",
    },
    translated=("name", "description"),
    choices={"type": Choice(lambda user, obj: VehicleType.objects.without_homebrew())},
    codes={
        "drive": Vehicle.DRIVE_CHOICES,
        "rarity": Vehicle._meta.get_field("rarity").choices,
    },
    ranges={
        "handling": (-3, 3),
        "speed": (1, 6),
        "size": (1, 5),
        "structure": (0, 1000),
        "sensors": (0, 20),
        "autopilot": (0, 20),
        "seats": (0, 10000),
        "cargo": (0, 10_000_000),
        "shields": (0, 100),
        "concealment": (0, 100),
    },
    rows=(
        RowList(
            name="protection",
            model=VehicleProtection,
            owner="vehicle",
            hint="Its protection pool, per protection type, as on armor.",
            fields={
                "protection_type": "A protection type, by name or id.",
                "value": "The protection, 0 to 100 (1 if left out).",
            },
            choices={"protection_type": everything(ProtectionType)},
            ranges={"value": (0, 100)},
            required=("protection_type",),
            unique="protection_type",
        ),
        OrderedRowList(
            name="mounts",
            model=VehicleMount,
            owner="vehicle",
            hint=(
                "The points where machinery is installed, in order. Rows keep their place: rewriting "
                "the list keeps the machinery characters installed on the mounts that stay, and a "
                "mount you leave out takes its installed machinery with it."
            ),
            fields={
                "name_de": "Where it sits, in German (e.g. Dach); optional.",
                "name_en": "Where it sits, in English (e.g. roof); optional.",
                "kind": "What it carries.",
                "size": f"Its size, {SIZE_HINT} (2 if left out); machinery fits if it is not larger.",
                "position": (
                    "Where on the vehicle it sits, for the sheet's blueprint: front (bow) at the top, "
                    "rear (stern) at the bottom, left (port, driver's side) on the left, right "
                    "(starboard, passenger side) on the right; top (roof, deck), bottom (underside) "
                    "and center take the next free place. Empty or null (the default): no side."
                ),
                "default_machinery": (
                    "The machinery a character's vehicle comes with on this mount (it must fit), "
                    "by exact name or id of a canon machinery, or null for an empty mount."
                ),
            },
            choices={"default_machinery": canon_only(VehicleMachinery)},
            codes={"kind": MOUNT_KIND_CHOICES, "position": MOUNT_POSITION_CHOICES},
            ranges={"size": (1, 3)},
            required=("kind",),
            check=_check_default_machinery,
        ),
        RowList(
            name="stations",
            model=VehicleStation,
            owner="vehicle",
            hint=(
                "Stations of a big vehicle or spaceship, where a character acts for it (steering, "
                "gunnery, engineering, sensors); empty for ordinary vehicles."
            ),
            fields={
                "kind": "The station.",
                "count": "How many there are, 1 to 20 (1 if left out).",
            },
            codes={"kind": VehicleStation.KIND_CHOICES},
            ranges={"count": (1, 20)},
            required=("kind",),
            unique="kind",
        ),
    ),
    required=("name", "type"),
    category="type",
    category_key="vehicle_type",
    relation="vehicles",
    values=lambda vehicle: {
        "handling": f"{vehicle.handling:+d}",
        "speed": vehicle.speed,
        "size": vehicle.size,
        "structure": vehicle.structure,
        "shields": vehicle.shields or None,
        "sensors": vehicle.sensors,
        "autopilot": vehicle.autopilot or "none (needs a driver)",
        "seats": vehicle.seats,
        "cargo (kg)": vehicle.cargo,
        "drive": vehicle.get_drive_display(),
        "concealment": vehicle.concealment,
        "price": vehicle.price,
        "rarity": f"{vehicle.get_rarity_display()} ({vehicle.rarity})",
    },
    related=("type",),
)

VEHICLE_MACHINERY = ObjectSpec(
    key="vehicle-machinery",
    segment="vehicle-machinery",
    model=VehicleMachinery,
    singular="vehicle machinery",
    fields={
        "name": "The machinery's name, such as a roof machine gun or a jump drive.",
        "description": "What it is and does, as Markdown.",
        "kind": "The kind of mount it needs.",
        "size": f"Its size, {SIZE_HINT}; it fits mounts of its kind that are not smaller.",
        "weapon": "The weapon it fires (a weapon mount), by exact name or id, or null.",
        "item": "The item it is (equipment), by exact name or id, or null.",
        "price": "The price, 0 to 99999999.99.",
        "rarity": "The rarity, by code or name.",
        "handling_modifier": "Added to the vehicle's handling while installed and working, -6 to 6.",
        "speed_modifier": "Added to the vehicle's top speed, -5 to 5 (the top speed stays 0 to 6).",
        "size_modifier": "Added to its size for ramming and cover, -4 to 4 (the size stays 1 to 5).",
        "structure_modifier": "Added to its structure, -1000 to 1000.",
        "sensors_modifier": "Added to its sensor dice, -20 to 20.",
        "shields_modifier": "Added to its shields, -100 to 100.",
        "protection": "",
    },
    translated=("name", "description"),
    choices={"weapon": canon_only(Weapon), "item": canon_only(Item)},
    codes={
        "kind": MOUNT_KIND_CHOICES,
        "rarity": VehicleMachinery._meta.get_field("rarity").choices,
    },
    ranges={
        "size": (1, 3),
        "handling_modifier": (-6, 6),
        "speed_modifier": (-5, 5),
        "size_modifier": (-4, 4),
        "structure_modifier": (-1000, 1000),
        "sensors_modifier": (-20, 20),
        "shields_modifier": (-100, 100),
    },
    rows=(
        RowList(
            name="protection",
            model=VehicleMachineryProtection,
            owner="machinery",
            hint=(
                "Protection it adds to the vehicle's pool while installed and working, per "
                "protection type (negative takes some away)."
            ),
            fields={
                "protection_type": "A protection type, by name or id.",
                "value": "The protection, -100 to 100 (1 if left out).",
            },
            choices={"protection_type": everything(ProtectionType)},
            ranges={"value": (-100, 100)},
            required=("protection_type",),
            unique="protection_type",
        ),
    ),
    required=("name", "kind"),
    category=None,
    plural="vehicle machinery",
    lore=False,
    values=lambda machinery: {
        "kind": machinery.get_kind_display(),
        "size": machinery.get_size_display(),
        "weapon": str(machinery.weapon) if machinery.weapon_id else None,
        "item": str(machinery.item) if machinery.item_id else None,
        "price": machinery.price,
        "rarity": f"{machinery.get_rarity_display()} ({machinery.rarity})",
        **{
            f"{name} modifier": f"{getattr(machinery, f'{name}_modifier'):+d}"
            for name in ("handling", "speed", "size", "structure", "sensors", "shields")
            if getattr(machinery, f"{name}_modifier")
        },
    },
    related=("weapon", "item"),
)


class VehicleTypeDoc(ObjectDoc):
    spec = VEHICLE_TYPE


class VehicleDoc(ObjectDoc):
    spec = VEHICLE


class VehicleMachineryDoc(ObjectDoc):
    spec = VEHICLE_MACHINERY


search_vehicles = object_searcher(VEHICLE)
search_vehicle_machinery = object_searcher(VEHICLE_MACHINERY)

patterns = [
    *object_patterns(VEHICLE_TYPE, VehicleTypeDoc),
    *canon_list_patterns(VEHICLE_TYPE),
    *object_patterns(VEHICLE, VehicleDoc),
    *homebrew_list_patterns(VEHICLE),
    *canon_list_patterns(VEHICLE),
    *object_patterns(VEHICLE_MACHINERY, VehicleMachineryDoc),
    *canon_list_patterns(VEHICLE_MACHINERY),
]
