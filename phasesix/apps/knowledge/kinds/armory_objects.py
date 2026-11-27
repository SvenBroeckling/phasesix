"""Weapons and riot gear as documents (``/weapons/<id>.md``,
``/riot-gear/<id>.md``), on the shared ``rules_objects`` spec.

A weapon has keywords (rows with a value) and attack modes; riot gear has
its protection per protection type and modifiers. Whoever may change one
(``rules_objects.may_write``) writes its values, those lists, its German and
English text and, for a weapon, its image.
"""

from apps.armory.models import (
    AttackMode,
    Keyword,
    ProtectionType,
    RiotGear,
    RiotGearModifier,
    RiotGearProtection,
    RiotGearType,
    Weapon,
    WeaponKeyword,
    WeaponType,
)
from apps.knowledge.kinds.rules_objects import (
    ObjectDoc,
    ObjectSpec,
    RowList,
    everything,
    modifier_rows,
    object_patterns,
    object_searcher,
)


def _yes(value):
    return "yes" if value else "no"


WEAPON = ObjectSpec(
    key="weapon",
    segment="weapons",
    model=Weapon,
    singular="weapon",
    fields={
        "name": "The weapon's name.",
        "description": "What the weapon is, as Markdown.",
        "type": "The weapon type, by name or id.",
        "is_hand_to_hand_weapon": "true for a weapon of close combat.",
        "is_throwing_weapon": "true for a weapon that is thrown.",
        "weight": "Weight in kg, 0 to 9999.99.",
        "price": "The price, 0 to 999999.99, as in the rules' weapon lists.",
        "attack_modes": "The attack modes, a list of names or ids, replacing "
        "the current ones.",
        "keywords": "",
    },
    translated=("name", "description"),
    choices={"type": everything(WeaponType)},
    many={"attack_modes": everything(AttackMode)},
    rows=(
        RowList(
            name="keywords",
            model=WeaponKeyword,
            owner="weapon",
            hint="The weapon's keywords with their values.",
            fields={
                "keyword": "A keyword, by name or id.",
                "value": "Its value, 0 to 10000 (1 if left out).",
            },
            choices={"keyword": everything(Keyword)},
            ranges={"value": (0, 10000)},
            required=("keyword",),
            unique="keyword",
        ),
    ),
    required=("name", "type"),
    defaults={"weight": 1, "price": 10},
    category_key="weapon_type",
    values=lambda weapon: {
        "weight": weapon.weight,
        "price": weapon.price,
        "hand to hand": _yes(weapon.is_hand_to_hand_weapon),
        "throwing": _yes(weapon.is_throwing_weapon),
    },
    related=("type",),
)

RIOT_GEAR = ObjectSpec(
    key="riot-gear",
    segment="riot-gear",
    model=RiotGear,
    singular="riot gear",
    fields={
        "name": "The armor's name.",
        "description": "What the armor is, as Markdown.",
        "type": "The armor type, by name or id.",
        "encumbrance": "How much it hinders, 0 to 100.",
        "concealment": "How well it can be hidden, 0 to 100.",
        "shield_cover": "A shield's cover, 0 to 100.",
        "weight": "Weight in kg, 0 to 9999.99.",
        "price": "The price, 0 to 999999.99, as in the rules' armor lists.",
        "protection": "",
        "modifiers": "",
    },
    translated=("name", "description"),
    choices={"type": everything(RiotGearType)},
    ranges={"encumbrance": (0, 100), "concealment": (0, 100), "shield_cover": (0, 100)},
    rows=(
        RowList(
            name="protection",
            model=RiotGearProtection,
            owner="riot_gear",
            hint="The protection it gives, per protection type.",
            fields={
                "protection_type": "A protection type, by name or id.",
                "value": "The protection, 0 to 100 (1 if left out).",
            },
            choices={"protection_type": everything(ProtectionType)},
            ranges={"value": (0, 100)},
            required=("protection_type",),
            unique="protection_type",
        ),
        modifier_rows(RiotGearModifier, "riot_gear"),
    ),
    required=("name", "type"),
    defaults={"weight": 1, "price": 10},
    category_key="armor_type",
    values=lambda riot_gear: {
        "encumbrance": riot_gear.encumbrance,
        "concealment": riot_gear.concealment,
        "shield cover": riot_gear.shield_cover or None,
        "weight": riot_gear.weight,
        "price": riot_gear.price,
    },
    related=("type",),
)


class WeaponDoc(ObjectDoc):
    spec = WEAPON


class RiotGearDoc(ObjectDoc):
    spec = RIOT_GEAR


search_weapons = object_searcher(WEAPON)
search_riot_gear = object_searcher(RIOT_GEAR)

patterns = [
    *object_patterns(WEAPON, WeaponDoc),
    *object_patterns(RIOT_GEAR, RiotGearDoc),
]
