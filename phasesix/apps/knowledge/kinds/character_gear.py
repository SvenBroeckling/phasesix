"""A character's gear, as on the sheet: weapons, armor, items, body modifications, money.

Weapons, armor (riot gear), items and body modifications are added like in the
sheet's object modal and can be bought (``buy``). Weapon modifications are a
row field of the weapon, scoped like the sheet's modification modal. Items
take a quantity and a container, which the modal leaves to later clicks.
Currencies are the units of the character's currency map with their amounts,
as in the sheet's currency sidebar; the currency map itself is chosen only at
character creation, so it stays read-only. Counters the sheet changes during
play (charges, ammunition, protection used) are not written here.
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import get_language

from apps.armory.models import CurrencyMapUnit, WeaponModification
from apps.body_modifications.models import BodyModificationSocketLocation
from apps.characters.character_objects import (
    BodyModificationObject,
    ItemObject,
    RiotGearObject,
    WeaponObject,
)
from apps.characters.energy import energy_use, is_switched_on
from apps.characters.models import (
    CharacterBodyModification,
    CharacterCurrency,
    CharacterItem,
    CharacterRiotGear,
    CharacterWeapon,
)
from apps.knowledge.docs import assign, check_range, check_ranges, link
from apps.knowledge.kinds.character_relations import (
    Relation,
    SheetObjectRelation,
    catalog_object,
    relation_patterns,
)
from apps.rules.models import filter_for_extensions

CONDITION_HINT = (
    "Condition in percent, 0 to 100; the sheet's damage and repair buttons "
    "change it by 10."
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


patterns = relation_patterns(
    WeaponsRelation,
    ArmorRelation,
    ItemsRelation,
    BodyModificationsRelation,
    CurrenciesRelation,
)
