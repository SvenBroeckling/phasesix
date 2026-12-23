"""Weapon modifications as documents (``/weapon-modifications/<id>.md``) with
their canon lists per extension, on the shared ``rules_objects`` spec: what a
character fits to a weapon, such as a scope or a silencer, with its text, type,
price, keywords and the weapon types it fits. There is no homebrew of them, so
only superusers write them, and who may not see any of a modification's worlds
does not see the modification.
"""

from django.core.exceptions import ValidationError

from apps.armory.models import (
    Keyword,
    WeaponModification,
    WeaponModificationKeyword,
    WeaponModificationType,
    WeaponType,
)
from apps.knowledge.kinds.rules_objects import (
    ObjectDoc,
    ObjectSpec,
    RowList,
    canon_list_patterns,
    everything,
    object_patterns,
    object_searcher,
)


class WeaponModificationSpec(ObjectSpec):
    """A modification fits at least one weapon type, as in the admin."""

    def assign(self, obj, fields, user):
        if fields.get("available_for_weapon_types") == []:
            raise ValidationError(
                "available_for_weapon_types: needs at least one weapon type"
            )
        return super().assign(obj, fields, user)


WEAPON_MODIFICATION = WeaponModificationSpec(
    key="weapon-modification",
    segment="weapon-modifications",
    model=WeaponModification,
    singular="weapon modification",
    fields={
        "name": "The weapon modification's name, at most 40 characters.",
        "description": "What the modification is, as Markdown.",
        "rules": (
            "What it does in the rules, beyond its keywords, as Markdown. May "
            "stay empty if it only changes keywords."
        ),
        "type": (
            "The weapon modification type, by name or id. Of some types a "
            "weapon takes only one modification."
        ),
        "price": "The price, 0 to 9999.99.",
        "available_for_weapon_types": (
            "The weapon types it fits, a list of at least one name or id, "
            "replacing the current ones."
        ),
        "keywords": "",
    },
    translated=("name", "description", "rules"),
    sections=("rules",),
    choices={"type": everything(WeaponModificationType)},
    many={"available_for_weapon_types": everything(WeaponType)},
    rows=(
        RowList(
            name="keywords",
            model=WeaponModificationKeyword,
            owner="weapon_modification",
            hint=(
                "The keywords it changes on the weapon: each value is added to "
                "the weapon's own."
            ),
            fields={
                "keyword": "A keyword, by name or id.",
                "value": "The amount added, -1000 to 1000 (0 if left out).",
            },
            choices={"keyword": everything(Keyword)},
            ranges={"value": (-1000, 1000)},
            required=("keyword",),
            unique="keyword",
        ),
    ),
    required=("name", "type", "price", "available_for_weapon_types"),
    category_key="weapon_modification_type",
    values=lambda modification: {
        "price": modification.price,
        "one of its type per weapon": (
            "yes" if modification.type.unique_equip else "no"
        ),
    },
    related=("type",),
    note=(
        "Fit it to a weapon of a character by writing the list `modifications` "
        "(ids) in the document of the character's weapon."
    ),
)


class WeaponModificationDoc(ObjectDoc):
    spec = WEAPON_MODIFICATION


search_weapon_modifications = object_searcher(WEAPON_MODIFICATION)

patterns = [
    *object_patterns(WEAPON_MODIFICATION, WeaponModificationDoc),
    *canon_list_patterns(WEAPON_MODIFICATION),
]
