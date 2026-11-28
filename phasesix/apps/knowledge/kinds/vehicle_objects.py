"""Vehicles and drones (extension ``vehicles``) as documents, on the shared ``rules_objects`` spec:
``/vehicles/<id>.md`` with their protection pool, mounts and stations as lists and their image, the vehicle
types (``/vehicle-types/<id>.md``) and the machinery for the mounts (``/vehicle-machinery/<id>.md``). Superusers
create canon in ``/extensions/<identifier>/<segment>/index.md``; vehicles also have homebrew lists for campaigns,
characters and master plots. A character's vehicles are a relation in ``character_gear``.
"""

from dataclasses import dataclass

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
    Vehicle,
    VehicleMachinery,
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
        "speed": "The tempo, 1 to 6: a step, not a speed (bicycle 1, city car 3, jet 6).",
        "size": "1 to 5 (motorbike 1, car 2, van 3, truck 4, tank or ship 5): ramming and cover.",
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
            },
            codes={"kind": MOUNT_KIND_CHOICES},
            ranges={"size": (1, 3)},
            required=("kind",),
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
    },
    translated=("name", "description"),
    choices={"weapon": canon_only(Weapon), "item": canon_only(Item)},
    codes={
        "kind": MOUNT_KIND_CHOICES,
        "rarity": VehicleMachinery._meta.get_field("rarity").choices,
    },
    ranges={"size": (1, 3)},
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
