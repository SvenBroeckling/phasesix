"""Body modifications as documents (``/body-modifications/<id>.md``) with
their homebrew lists (``/campaigns/<slug>/body-modifications/``,
``/characters/<slug>/homebrew-body-modifications/``; master plots have none,
as on the site), on the shared ``rules_objects`` spec: their values, the
socket locations they take, their modifiers and their image.
"""

from apps.body_modifications.models import (
    BodyModification,
    BodyModificationModifier,
    BodyModificationSocketLocation,
    BodyModificationType,
    SocketLocation,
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
from apps.rules.models import Attribute, Knowledge, Skill

BODY_MODIFICATION = ObjectSpec(
    key="body-modification",
    segment="body-modifications",
    model=BodyModification,
    singular="body modification",
    fields={
        "name": "The body modification's name.",
        "description": "What it is, as Markdown.",
        "rules": "What it does in the rules, as Markdown.",
        "type": "The body modification type, by name or id.",
        "activation": "Active or passive, by code or name.",
        "price": "The price, 0 to 9999.99.",
        "rarity": "The rarity, by code or name.",
        "bio_strain": "The strain on the body, 0 to 100.",
        "energy_consumption_ma": (
            "Energy use in mA, -1000 to 1000; negative means it produces "
            "energy (a generator)."
        ),
        "charges": "Charges, 0 to 1000, or null.",
        "usable_in_combat": "true if it can be used in combat.",
        "allows_wire_piloting": (
            "true if its wearer can jack into a vehicle or drone as a wire pilot "
            "while it works (a data jack)."
        ),
        "attribute": "The attribute of its roll, by name or id, or null.",
        "skill": "The skill of its roll, by name or id, or null.",
        "knowledge": "The knowledge of its roll, by name or id, or null.",
        "dice_roll_string": "A fixed dice roll, such as 2d6, or null.",
        "quote": "A quote shown with it.",
        "quote_author": "Who said the quote.",
        "socket_locations": "",
        "modifiers": "",
    },
    translated=("name", "description", "rules"),
    choices={
        "type": everything(BodyModificationType),
        "attribute": everything(Attribute),
        "skill": everything(Skill),
        "knowledge": everything(Knowledge),
    },
    codes={
        "activation": BodyModification._meta.get_field("activation").choices,
        "rarity": BodyModification._meta.get_field("rarity").choices,
    },
    ranges={
        "bio_strain": (0, 100),
        "energy_consumption_ma": (-1000, 1000),
        "charges": (0, 1000),
    },
    rows=(
        RowList(
            name="socket_locations",
            model=BodyModificationSocketLocation,
            owner="body_modification",
            hint=(
                "Where it is fitted and how many sockets it takes there; a "
                "character adds it at one of them."
            ),
            fields={
                "socket_location": "A socket location, by name or id.",
                "socket_amount": "Sockets it takes there, 1 to 10 (1 if left out).",
            },
            choices={"socket_location": everything(SocketLocation)},
            ranges={"socket_amount": (1, 10)},
            required=("socket_location",),
            unique="socket_location",
            minimum=1,
        ),
        modifier_rows(BodyModificationModifier, "body_modification"),
    ),
    required=("name", "description", "type", "socket_locations"),
    defaults={"price": 10},
    category_key="body_modification_type",
    plural="body modifications",
    relation="body-modifications",
    lore=False,
    sections=("rules",),
    values=lambda mod: {
        "activation": mod.get_activation_display(),
        "rarity": f"{mod.get_rarity_display()} ({mod.rarity})",
        "price": mod.price,
        "bio strain": mod.bio_strain,
        "energy consumption (mA)": mod.energy_consumption_ma,
        "charges": mod.charges,
        "usable in combat": "yes" if mod.usable_in_combat else None,
        "allows wire piloting": "yes" if mod.allows_wire_piloting else None,
        "roll": " + ".join(
            str(part) for part in (mod.attribute, mod.skill, mod.knowledge) if part
        )
        or mod.dice_roll_string
        or None,
        "quote": mod.quote or None,
        "quote author": mod.quote_author or None,
    },
    related=("type", "attribute", "skill", "knowledge"),
)


class BodyModificationDoc(ObjectDoc):
    spec = BODY_MODIFICATION


search_body_modifications = object_searcher(BODY_MODIFICATION)

patterns = [
    *object_patterns(BODY_MODIFICATION, BodyModificationDoc),
    *homebrew_list_patterns(BODY_MODIFICATION),
    *canon_list_patterns(BODY_MODIFICATION),
]
