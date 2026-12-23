"""Weapons and riot gear as documents (``/weapons/<id>.md``,
``/riot-gear/<id>.md``) with their homebrew lists (``/campaigns/<slug>/weapons/``,
``/characters/<slug>/homebrew-weapons/``, ``/plots/<id>/weapons/``, the same
for ``riot-gear``), on the shared ``rules_objects`` spec.

A weapon has keywords (rows with a value) and attack modes; riot gear has
its protection per protection type and modifiers. Whoever may change one
(``rules_objects.may_write``) writes its values, those lists, its German and
English text and, for a weapon, its image.
"""

from apps.armory.models import (
    RARITY_CHOICES,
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
    canon_list_patterns,
    everything,
    homebrew_list_patterns,
    modifier_rows,
    object_patterns,
    object_searcher,
)

#: The attack modes a new weapon gets without a list of its own, by its kind,
#: as the site's homebrew form gives them (``CreateWeaponForm.save``).
DEFAULT_ATTACK_MODES = {
    "hand to hand": ("Hand to Hand",),
    "throwing": ("Throwing",),
    "ranged": ("Burst mode", "Single shot"),
}


def _default_attack_modes(weapon, fields, user):
    """Give a new weapon the attack modes of its kind, unless ``fields``
    named its own."""
    if "attack_modes" in fields:
        return
    if weapon.is_hand_to_hand_weapon:
        kind = "hand to hand"
    elif weapon.is_throwing_weapon:
        kind = "throwing"
    else:
        kind = "ranged"
    weapon.attack_modes.set(
        AttackMode.objects.filter(name_en__in=DEFAULT_ATTACK_MODES[kind])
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
        "rules": "What the weapon does in the rules, beyond its values and "
        "keywords, as Markdown.",
        "type": "The weapon type, by name or id.",
        "is_hand_to_hand_weapon": "true for a weapon of close combat.",
        "is_throwing_weapon": "true for a weapon that is thrown.",
        "rarity": "The rarity, by code or name.",
        "weight": "Weight in kg, 0 to 9999.99.",
        "price": "The price, 0 to 999999.99, as in the rules' weapon lists.",
        "attack_modes": "The attack modes, a list of names or ids, replacing "
        "the current ones. A new weapon without them gets those of its kind: "
        "Hand to Hand, Throwing, or Burst mode and Single shot.",
        "keywords": "",
    },
    translated=("name", "description", "rules"),
    sections=("rules",),
    choices={"type": everything(WeaponType)},
    codes={"rarity": RARITY_CHOICES},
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
    plural="weapons",
    relation="weapons",
    after_create=_default_attack_modes,
    values=lambda weapon: {
        "rarity": f"{weapon.get_rarity_display()} ({weapon.rarity})",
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
        "rules": "What the armor does in the rules, beyond its protection and "
        "modifiers, as Markdown.",
        "type": "The armor type, by name or id.",
        "encumbrance": "How much it hinders, 0 to 100.",
        "concealment": "How well it can be hidden, 0 to 100.",
        "shield_cover": "A shield's cover, 0 to 100.",
        "weight": "Weight in kg, 0 to 9999.99.",
        "price": "The price, 0 to 999999.99, as in the rules' armor lists.",
        "protection": "",
        "modifiers": "",
    },
    translated=("name", "description", "rules"),
    sections=("rules",),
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
    plural="riot gear",
    relation="armor",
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
    *homebrew_list_patterns(WEAPON),
    *canon_list_patterns(WEAPON),
    *object_patterns(RIOT_GEAR, RiotGearDoc),
    *homebrew_list_patterns(RIOT_GEAR),
    *canon_list_patterns(RIOT_GEAR),
]
