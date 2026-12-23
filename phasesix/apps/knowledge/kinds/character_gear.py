"""A character's gear, as on the sheet: weapons, armor, items, body modifications, vehicles, money.

Weapons, armor (riot gear), items and body modifications are added like in the
sheet's object modal and can be bought (``buy``). Weapon modifications are a
row field of the weapon, scoped like the sheet's modification modal. Items
take a quantity and a container, which the modal leaves to later clicks.
Currencies are the units of the character's currency map with their amounts,
as in the sheet's currency sidebar; the currency map itself is chosen only at
character creation, so it stays read-only. Counters the sheet changes during
play (charges, ammunition, protection used) are not written here, except a
vehicle's: its state in play (damage, shields, fuel, the damage table's
results, spent protection) and its installed machinery are its row's fields,
as the sheet has no vehicle controls yet (VH3).
"""

from functools import cached_property

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import get_language

from apps.armory.models import CurrencyMapUnit, ProtectionType, WeaponModification
from apps.body_modifications.models import BodyModificationSocketLocation
from apps.characters.character_objects import (
    BodyModificationObject,
    ItemObject,
    RiotGearObject,
    VehicleObject,
    WeaponObject,
)
from apps.characters.energy import energy_use, is_switched_on
from apps.characters.models import (
    CharacterBodyModification,
    CharacterCurrency,
    CharacterItem,
    CharacterRiotGear,
    CharacterVehicle,
    CharacterVehicleMachinery,
    CharacterVehicleProtectionUsed,
    CharacterWeapon,
)
from apps.characters.vehicle_sheet import offered_machinery
from apps.characters.wire_pilot import (
    can_wire_pilot,
    is_jacked_in,
    jack_in,
    jack_out_if_unplugged,
)
from apps.knowledge.docs import assign, check_range, check_ranges, link
from apps.knowledge.kinds.character_relations import (
    Relation,
    SheetObjectRelation,
    catalog_object,
    relation_patterns,
)
from apps.knowledge.kinds.rules_objects import (
    Choice,
    RowList,
    object_link,
    readable_ids,
)
from apps.rules.models import filter_for_extensions
from apps.vehicles.models import VehicleMount
from apps.vehicles.rules import uses_fuel

CONDITION_HINT = (
    "Condition in percent, 0 to 100; the sheet's damage and repair buttons "
    "change it by 10. Above 0 it changes no value. At 0 the piece is broken "
    "until repaired: a weapon can neither attack nor parry, armor gives no "
    "protection but still encumbers, a shield gives no cover."
)


# Far below the database's integer limit, which would fail unreadably.
MAX_QUANTITY = 1_000_000
CONDITION_RANGE = {"condition": (0, 100)}


def price_text(obj):
    return f"price {obj.price}"


class GearRelation(SheetObjectRelation):
    """Gear from the sheet's object modal, which can be bought."""

    buyable = True
    type_ordering = "type__ordering"

    def catalog(self, character):
        return (
            super()
            .catalog(character)
            .select_related("type")
            .order_by(self.type_ordering, f"name_{get_language()}")
        )

    def section(self, obj):
        return str(obj.type)

    def describe_catalog(self, obj):
        return f"{obj.type}, {price_text(obj)}"

    def update(self, character, row, fields):
        assign(row, fields, tuple(self.field_hints(row)))
        check_ranges(row, fields, CONDITION_RANGE)
        row.save()


class WeaponsRelation(GearRelation):
    name = "weapons"
    title = "Weapons"
    singular = "weapon"
    model = CharacterWeapon
    catalog_field = "weapon"
    character_object = WeaponObject

    def rows(self, character):
        return super().rows(character).with_weapon()

    @cached_property
    def readable_modifications(self):
        """The ids of the modifications whose documents ``user`` may read."""
        return readable_ids(WeaponModification, self.user)

    def modification_link(self, mod):
        """The path of ``mod``'s document, None if it is closed to the reader."""
        return object_link(mod) if mod.pk in self.readable_modifications else None

    def modification_choices(self, row):
        """The modifications of the sheet's modal for ``row``'s weapon."""
        return (
            filter_for_extensions(
                WeaponModification.objects.all(), row.character.extensions
            )
            .filter(available_for_weapon_types=row.weapon.type_id)
            .select_related("type")
            .distinct()
            .order_by("type_id", f"name_{get_language()}")
        )

    def field_hints(self, row):
        choices = "; ".join(
            f"{mod.pk} ({mod}, {mod.type}"
            + (", one per weapon" if mod.type.unique_equip else "")
            + f", {price_text(mod)})"
            + (f": {path}" if (path := self.modification_link(mod)) else "")
            for mod in self.modification_choices(row)
        )
        return {
            "condition": CONDITION_HINT,
            "modifications": (
                "The list of the weapon's modification ids; it replaces the "
                f"current ones. Choices: {choices or 'none'}."
            ),
        }

    def update(self, character, row, fields):
        fields = dict(fields)
        modifications = None
        if "modifications" in fields:
            modifications = self.modifications(row, fields.pop("modifications"))
        assign(row, fields, ("condition",))
        check_ranges(row, fields, CONDITION_RANGE)
        row.save()
        if modifications is not None:
            row.modifications.set(modifications)

    def modifications(self, row, ids):
        if not isinstance(ids, list):
            raise ValidationError("modifications: expected a list of ids")
        source = f"the modifications hint of {self.row_link(row)}"
        choices = self.modification_choices(row)
        modifications = [
            catalog_object(choices, pk, "modifications", source) for pk in ids
        ]
        unique_types = [mod.type for mod in modifications if mod.type.unique_equip]
        for mod_type in unique_types:
            if unique_types.count(mod_type) > 1:
                raise ValidationError(
                    f"modifications: a weapon takes only one modification of "
                    f"the type {mod_type}"
                )
        return modifications

    def row_values(self, row):
        return {
            "weapon_type": str(row.weapon.type),
            "condition": row.condition,
            "modifications": [str(mod) for mod in row.modifications.all()],
        }

    def row_body(self, row):
        """The weapon's modifications, linked where the reader may read them."""
        lines = [
            f"* [{mod}]({path})"
            if (path := self.modification_link(mod))
            else f"* {mod}"
            for mod in row.modifications.all()
        ]
        return "## Modifications\n\n" + "\n".join(lines) if lines else ""


class ArmorRelation(GearRelation):
    name = "armor"
    title = "Armor"
    singular = "armor"
    model = CharacterRiotGear
    catalog_field = "riot_gear"
    character_object = RiotGearObject
    fields = {
        "is_equipped": (
            "true if the character wears it; only equipped armor protects and "
            "brings its modifiers."
        ),
        "condition": CONDITION_HINT,
    }

    def rows(self, character):
        return super().rows(character).with_gear()

    def row_values(self, row):
        return {
            "armor_type": str(row.riot_gear.type),
            "is_equipped": row.is_equipped,
            "condition": row.condition,
        }


class ItemsRelation(GearRelation):
    """Items; ``add`` replaces the sheet's, which adds one and ignores containers.

    Like the sheet, an item that is no container is stacked onto the row of
    the same item, here only in the same container.
    """

    name = "items"
    title = "Items"
    singular = "item"
    model = CharacterItem
    catalog_field = "item"
    character_object = ItemObject

    def rows(self, character):
        return super().rows(character).with_item().select_related("in_container__item")

    def containers(self, character):
        return character.characteritem_set.containers()

    def container_hint(self, character):
        choices = ", ".join(
            f"{row.pk} ({row.item})" for row in self.containers(character)
        )
        return (
            "The id of the item row of a container to put it into, or null; "
            f"containers: {choices or 'none'}. Containers cannot be put into "
            "containers."
        )

    def create_hints(self, character):
        return {
            "quantity": f"How many, 1 to {MAX_QUANTITY}; defaults to 1.",
            "container": self.container_hint(character),
            **super().create_hints(character),
        }

    def field_hints(self, row):
        hints = {"quantity": f"How many, 1 to {MAX_QUANTITY}."}
        if not row.item.is_container:
            hints["container"] = self.container_hint(row.character)
        return hints

    def container(self, character, value, item):
        """The container row with id ``value`` to put ``item`` into, or ``None``."""
        if value is None:
            return None
        if item.is_container:
            raise ValidationError(
                f"container: {item} is a container and cannot be put into another one"
            )
        return catalog_object(
            self.containers(character),
            value,
            "container",
            f"the container hint of {self.index_link(character)}",
        )

    def add(self, character, obj, fields):
        fields = dict(fields)
        buy = fields.pop("buy", False)
        if not isinstance(buy, bool):
            raise ValidationError("buy: expected true or false")
        quantity = check_range("quantity", fields.pop("quantity", 1), 1, MAX_QUANTITY)
        container = self.container(character, fields.pop("container", None), obj)
        money = self.budget(character) if buy else None
        with transaction.atomic():
            if buy:
                price = obj.price * quantity
                if price and not character.subtract_currency(price):
                    raise ValidationError(
                        f"Not enough money to buy {quantity} {obj} (price {price}). "
                        + (money or "")
                    )
            if not obj.is_container:
                stack = (
                    character.characteritem_set.filter(item=obj, in_container=container)
                    .order_by("pk")
                    .last()
                )
                if stack is not None:
                    if stack.quantity + quantity > MAX_QUANTITY:
                        raise ValidationError(
                            f"quantity: {character.name} already has "
                            f"{stack.quantity} {obj}; at most {MAX_QUANTITY} fit in "
                            "one row"
                        )
                    stack.quantity += quantity
                    stack.save()
                    return stack
            return character.characteritem_set.create(
                item=obj, quantity=quantity, in_container=container
            )

    def update(self, character, row, fields):
        fields = dict(fields)
        if "container" in fields:
            row.in_container = self.container(
                character, fields.pop("container"), row.item
            )
        assign(row, fields, ("quantity",))
        check_ranges(row, fields, {"quantity": (1, MAX_QUANTITY)})
        row.save()

    def describe_row(self, row):
        text = f"quantity {row.quantity}"
        if row.in_container_id:
            text += f", in {row.in_container.item}"
        return text

    def row_values(self, row):
        return {
            "item": link("item", id=row.item_id),
            "item_type": str(row.item.type),
            "quantity": row.quantity,
            "is_container": row.item.is_container,
            "container": self.row_link(row.in_container) if row.in_container else None,
        }


class BodyModificationsRelation(GearRelation):
    name = "body-modifications"
    title = "Body modifications"
    singular = "body modification"
    model = CharacterBodyModification
    catalog_field = "body_modification"
    character_object = BodyModificationObject
    type_ordering = "type_id"
    create_fields = {
        "socket_location": (
            "The id of one of the modification's socket locations, as listed "
            "in available.md."
        ),
    }
    fields = {
        "is_active": (
            "true if the activatable modification is switched on; passive ones "
            "are always on."
        ),
        "power_priority": (
            "Who keeps power in an energy deficit: 1 last to go offline, 0 "
            "normal, -1 first to go offline; within one priority the most "
            "recently installed goes offline first."
        ),
    }

    def update(self, character, row, fields):
        super().update(character, row, fields)
        character.clear_aspect_modifiers_cache()
        # A data jack switched off or out of power jacks its wire pilot out.
        jack_out_if_unplugged(character)

    def remove(self, character, row):
        super().remove(character, row)
        character.clear_aspect_modifiers_cache()
        jack_out_if_unplugged(character)

    def rows(self, character):
        # Through the character, so every row shares its body_modification_power.
        return character.characterbodymodification_set.select_related(
            "body_modification__type", "socket_location"
        )

    def field_hints(self, row):
        hints = dict(self.fields)
        if not row.is_switchable:
            del hints["is_active"]
        return hints

    def summary(self, character):
        """The energy balance and what an energy deficit takes offline."""
        power = character.body_modification_power()
        text = f"Energy: {power.supply} mA supplied, {power.demand} mA drawn."
        if power.offline:
            names = ", ".join(str(row) for row in power.offline)
            text += (
                f" Offline for lack of energy ({power.shortfall} mA short), so "
                f"their modifiers don't count: {names}."
            )
        return text

    def catalog(self, character):
        return (
            super()
            .catalog(character)
            .filter(
                pk__in=BodyModificationSocketLocation.objects.values(
                    "body_modification"
                )
            )
            .prefetch_related("bodymodificationsocketlocation_set__socket_location")
        )

    def sockets(self, obj):
        return obj.bodymodificationsocketlocation_set.all()

    def socket_text(self, obj):
        return ", ".join(
            f"{socket.socket_location} (id {socket.socket_location_id}, "
            f"{socket.socket_amount} sockets)"
            for socket in self.sockets(obj)
        )

    def describe_catalog(self, obj):
        return f"{super().describe_catalog(obj)}; sockets: {self.socket_text(obj)}"

    def sheet_post(self, character, obj, fields):
        """``socket_location_pk``, checked against the modification's sockets."""
        value = fields.get("socket_location")
        choices = f"socket locations of {obj}: {self.socket_text(obj) or 'none'}"
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError(f"socket_location: expected an id; {choices}")
        if value not in {socket.socket_location_id for socket in self.sockets(obj)}:
            raise ValidationError(f"socket_location: no id {value}; {choices}")
        return {"socket_location_pk": str(value)}

    def describe_row(self, row):
        state = {
            "on": "",
            "off": ", switched off",
            "offline": ", offline (not enough energy)",
        }[row.power_state]
        return f"{row.socket_location}, {energy_use(row)} mA{state}"

    def row_values(self, row):
        return {
            "modification_type": str(row.body_modification.type),
            "socket_location": str(row.socket_location),
            "socket_amount": row.socket_amount,
            "activation": row.body_modification.get_activation_display(),
            "is_active": is_switched_on(row),
            "energy_consumption_ma": energy_use(row),
            "power": row.power_state,
            "power_priority": row.power_priority,
        }


class CurrenciesRelation(Relation):
    """The amounts of the units of the character's currency map."""

    name = "currencies"
    title = "Currencies"
    singular = "currency"
    model = CharacterCurrency
    catalog_field = "currency_map_unit"
    create_fields = {"quantity": f"The amount, 0 to {MAX_QUANTITY}."}
    fields = {"quantity": f"The amount, 0 to {MAX_QUANTITY}."}

    def units(self, character):
        return CurrencyMapUnit.objects.filter(currency_map=character.currency_map_id)

    def catalog(self, character):
        owned = self.rows(character).values("currency_map_unit")
        return self.units(character).exclude(pk__in=owned)

    def is_owned(self, character, pk):
        return self.rows(character).filter(currency_map_unit=pk).exists()

    def add(self, character, obj, fields):
        quantity = check_range("quantity", fields.get("quantity", 0), 0, MAX_QUANTITY)
        return character.charactercurrency_set.create(
            currency_map_unit=obj, quantity=quantity
        )

    def update(self, character, row, fields):
        assign(row, fields, tuple(self.fields))
        check_ranges(row, fields, {"quantity": (0, MAX_QUANTITY)})
        row.save()

    def describe_catalog(self, obj):
        return f"worth {obj.value}" + (", the common unit" if obj.is_common else "")

    def describe_row(self, row):
        return f"{row.quantity}"

    def row_values(self, row):
        unit = row.currency_map_unit
        return {
            "quantity": row.quantity,
            "value": unit.value,
            "is_common": unit.is_common,
        }


def _check_installation(name, row):
    """The machinery fits its mount (the mount is the vehicle's: its choices)."""
    mount, machinery = row["mount"], row["machinery"]
    if not mount.fits(machinery):
        raise ValidationError(
            f"{name}: {machinery} ({machinery.get_kind_display()}, "
            f"{machinery.get_size_display()}) does not fit the mount {mount}"
        )


#: The installed machinery of a character's vehicle (``CharacterVehicleMachinery``), written as a whole list.
INSTALLED_MACHINERY = RowList(
    name="machinery",
    model=CharacterVehicleMachinery,
    owner="character_vehicle",
    hint="The machinery installed on its mounts, one per mount.",
    fields={
        "mount": "A mount of the vehicle, by id (see `mounts`).",
        "machinery": (
            "A machinery that fits the mount (same kind, not larger), by exact name or id."
        ),
        "is_operational": "false once it failed (the damage table); true if left out.",
    },
    choices={
        # The row's document lists them (``mounts``), so the hints don't.
        "mount": Choice(
            lambda user, row: VehicleMount.objects.filter(vehicle=row.vehicle_id),
            listed=False,
        ),
        "machinery": Choice(
            lambda user, row: offered_machinery(row.character, user), listed=False
        ),
    },
    required=("mount", "machinery"),
    unique="mount",
    check=_check_installation,
)

#: Spent protection of a character's vehicle, per protection type.
PROTECTION_USED = RowList(
    name="protection_used",
    model=CharacterVehicleProtectionUsed,
    owner="character_vehicle",
    hint=(
        "Protection spent in this fight, per protection type; empty again after the "
        "fight (the protection pool is full again)."
    ),
    fields={
        "protection_type": "A protection type of the vehicle's pool (its document), by name or id.",
        "value": "How much of it is spent, 0 up to the vehicle's protection of that type.",
    },
    choices={
        # The vehicle's pool with its working machinery (``CharacterVehicle.values``).
        "protection_type": Choice(
            lambda user, row: ProtectionType.objects.filter(
                pk__in=[p.pk for p in row.values().protection]
            ),
            listed=False,
        )
    },
    required=("protection_type", "value"),
    unique="protection_type",
)


class VehiclesRelation(GearRelation):
    """A character's vehicles and drones (extension ``vehicles``), with their state in play."""

    name = "vehicles"
    title = "Vehicles"
    singular = "vehicle"
    model = CharacterVehicle
    catalog_field = "vehicle"
    character_object = VehicleObject
    create_fields = {"name": "The character's own name for it; optional."}

    def rows(self, character):
        return super().rows(character).with_vehicle()

    def catalog(self, character):
        sheet = self.sheet_object(character)
        return (
            sheet.catalog()
            .exclude(pk__in=sheet.owned_ids or ())
            .select_related("type")
            .order_by("type__ordering", f"name_{get_language()}")
        )

    def section(self, obj):
        return str(obj.type)

    def describe_catalog(self, obj):
        return (
            f"{obj.type}, speed {obj.speed}, handling {obj.handling:+d}, "
            f"size {obj.size}, structure {obj.structure}, {price_text(obj)}"
        )

    def sheet_post(self, character, obj, fields):
        return {}

    def add(self, character, obj, fields):
        fields = dict(fields)
        name = fields.pop("name", "")
        if not isinstance(name, str):
            raise ValidationError("name: expected a string")
        row = super().add(character, obj, fields)
        if name:
            row.name = name.strip()[:100]
            row.save(update_fields=["name"])
        return row

    def row_title(self, row):
        return row.display_name

    def ranges(self, row):
        values = row.values()
        return {
            "structure_damage": (0, values.structure_max),
            "shields_used": (0, values.shields_max),
            "fuel": (0, 3),
            "current_speed": (0, values.speed),
            "engine_hits": (0, 6),
            "steering_hits": (0, 6),
        }

    def field_hints(self, row):
        values = row.values()
        return {
            "name": "The character's own name for it; empty for the vehicle's name.",
            "structure_damage": (
                f"Damage to its structure, 0 to {values.structure_max}; at half or more the "
                "game master rolls on the damage table, at all of it it is a wreck."
            ),
            "shields_used": f"Shields spent this round, 0 to {values.shields_max}.",
            "current_speed": (
                f"How fast it goes now, 0 (standing) to its top speed {values.speed}; "
                "shooting from it counts the current speed (+1 minimum roll while it "
                "moves, +2 from current speed 4)."
            ),
            # Only a vehicle with an engine keeps a fuel gauge (``apps.vehicles.rules``).
            **(
                {"fuel": "The fuel gauge: 3 full, 2 half, 1 reserve, 0 empty."}
                if uses_fuel(row.vehicle)
                else {}
            ),
            "engine_hits": (
                "Damage results on the drive (engine, team, rowers or rigging), "
                "0 to 6: top speed -1 each."
            ),
            "steering_hits": "Damage results on the steering, 0 to 6: Handling -1 each.",
            "is_burning": "true while it burns: 1 structure per round until put out.",
            "jacked_in": (
                "true: the character steers it as a wire pilot (Kabelpilot), jacked in "
                "through a working data jack (+1 die on driving, sensors and the mounts' "
                "weapons, an extra action); one vehicle at a time, jacking in here jacks "
                "out of the others. false jacks out."
            ),
            "machinery": INSTALLED_MACHINERY.field_hint(self.user),
            "protection_used": PROTECTION_USED.field_hint(self.user),
        }

    def update(self, character, row, fields):
        fields = dict(fields)
        jack = fields.pop("jacked_in", None)
        if jack is not None:
            if not isinstance(jack, bool):
                raise ValidationError("jacked_in: expected true or false")
            if jack and not can_wire_pilot(character):
                raise ValidationError(
                    "jacked_in: the character has no working data jack (a body "
                    "modification that allows wire piloting, switched on and powered)"
                )
        lists = {
            rows.name: rows.parse(fields.pop(rows.name), self.user, row)
            for rows in (INSTALLED_MACHINERY, PROTECTION_USED)
            if rows.name in fields
        }
        if "protection_used" in lists:
            pool = {p.pk: value for p, value in row.values().protection.items()}
            for number, used in enumerate(lists["protection_used"], start=1):
                most = pool.get(used["protection_type"].pk, 0)
                check_range(f"protection_used[{number}].value", used["value"], 0, most)
        assign(row, fields, tuple(self.field_hints(row)))
        check_ranges(row, fields, self.ranges(row))
        with transaction.atomic():
            row.save()
            if jack:
                jack_in(row)
            elif jack is False:
                row.jacked_in = False
                row.save(update_fields=["jacked_in"])
            if "machinery" in lists:
                INSTALLED_MACHINERY.replace(row, lists["machinery"])
                row.refresh_from_db()
            if "protection_used" in lists:
                PROTECTION_USED.replace(row, lists["protection_used"])

    def row_values(self, row):
        vehicle = row.vehicle
        installed = {
            item.mount_id: item
            for item in row.charactervehiclemachinery_set.select_related("machinery")
        }
        values = row.values()
        return {
            "vehicle_type": str(vehicle.type),
            "name": row.name or None,
            # As the rulebook's vehicle sheet names them (speed, structure, structure-max, ...);
            # with the working machinery's modifiers (``apps.vehicles.values``).
            "speed": values.speed,
            # The tempo it goes at now, 0 to ``speed`` (its top speed).
            "current_speed": values.current_speed,
            "handling": values.handling,
            "size": values.size,
            "sensors": values.sensors,
            "structure": values.structure,
            "structure_max": values.structure_max,
            "structure_damage": row.structure_damage,
            "shields": values.shields if values.shields_max else None,
            "shields_max": values.shields_max or None,
            "shields_used": row.shields_used,
            "protection": [
                {"protection_type": str(protection_type), "value": value}
                for protection_type, value in values.protection.items()
            ],
            "machinery_modifiers": [
                {"machinery": name, **changes} for name, changes in values.sources
            ]
            or None,
            # A vehicle without an engine has no fuel gauge.
            "fuel": row.fuel if uses_fuel(vehicle) else None,
            "fuel_gauge": row.get_fuel_display() if uses_fuel(vehicle) else None,
            "engine_hits": row.engine_hits,
            "steering_hits": row.steering_hits,
            "is_burning": row.is_burning,
            # Only while the data jack works (apps.characters.wire_pilot).
            "jacked_in": is_jacked_in(row),
            "is_badly_damaged": row.is_badly_damaged,
            "is_wreck": row.is_wreck,
            "mounts": [
                {
                    "id": mount.pk,
                    "mount": str(mount),
                    "machinery": str(installed[mount.pk].machinery)
                    if mount.pk in installed
                    else None,
                    "is_operational": installed[mount.pk].is_operational
                    if mount.pk in installed
                    else None,
                }
                for mount in vehicle.vehiclemount_set.all()
            ],
            "protection_used": [
                {"protection_type": str(used.protection_type), "value": used.value}
                for used in row.charactervehicleprotectionused_set.select_related(
                    "protection_type"
                )
            ],
        }


patterns = relation_patterns(
    WeaponsRelation,
    ArmorRelation,
    ItemsRelation,
    BodyModificationsRelation,
    VehiclesRelation,
    CurrenciesRelation,
)
