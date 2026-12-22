"""Lineages as documents (``/lineages/<id>.md``) with their canon lists per
extension, on the shared ``rules_objects`` spec: the values a character starts
from (``Lineage.base_*``), its template points and the template a new
character gets. There are no homebrew lists, a homebrew lineage is read and
changed through its document. No document deletes one: ``Character.lineage``
cascades, so its characters would go with it.
"""

from apps.homebrew.models import exclude_foreign_homebrew
from apps.knowledge.kinds.rules_objects import (
    Choice,
    ObjectDoc,
    ObjectSpec,
    canon_list_patterns,
    may_write,
    object_link,
    object_patterns,
    object_searcher,
    visible_objects,
)
from apps.rules.models import Lineage, Template

#: The integer fields: what each does on the character, and its range.
VALUES = {
    "template_points": (
        "Points a new character has for templates, on top of its campaign's "
        "starting points. They become its reputation when creation is "
        "finished, so a change leaves the reputation of finished characters "
        "alone and only shifts the reputation their sheet shows as gained.",
        (0, 1000),
    ),
    "base_languages": (
        "Languages it may know, on top of Education plus Logic.",
        (-100, 100),
    ),
    "base_contacts": (
        "Contacts it may have, on top of Charm plus Attractiveness.",
        (-100, 100),
    ),
    "base_max_health": (
        "Maximum health. New characters start with full health; a change "
        "leaves the current health of existing ones as it is.",
        (1, 1000),
    ),
    "base_max_arcana": (
        "Maximum arcana. Above 0 the character counts as magical. A change "
        "leaves the current arcana of existing characters as it is.",
        (0, 1000),
    ),
    "base_spell_points": (
        "Points to learn spells with. Above 0 the character counts as magical.",
        (0, 1000),
    ),
    "base_actions": ("Actions per combat round.", (0, 20)),
    "base_minimum_roll": (
        "What a die must show at least to be a success (5 means 5+), also the "
        "base for rest rolls and spells. Lower is better.",
        (2, 6),
    ),
    "base_bonus_dice": ("Bonus dice.", (0, 100)),
    "base_destiny_dice": ("Destiny dice.", (0, 100)),
    "base_rerolls": ("Rerolls.", (0, 100)),
    "base_evasion": (
        "Added to evasion, which is half of Deftness plus Quickness, minus "
        "the encumbrance of worn riot gear.",
        (-100, 100),
    ),
    "base_protection": (
        "Protection it has without riot gear.",
        (-100, 100),
    ),
    "base_base_stress": (
        "Base stress: stress never drops below it. It adds to the base stress "
        "gained in play.",
        (0, 1000),
    ),
    "base_max_stress": (
        "The most stress it can take; the base stress counts towards it.",
        (1, 1000),
    ),
    "base_bio_strain": (
        "Biostrain it has before any body modification.",
        (-100, 100),
    ),
    "base_energy": (
        "Energy in mA it supplies to its body modifications.",
        (-1000, 1000),
    ),
    **{
        f"base_sockets_{location}": (
            f"Sockets for body modifications, {location.replace('_', ' ')}.",
            (0, 100),
        )
        for location in (
            "head",
            "torso",
            "left_arm",
            "right_arm",
            "left_leg",
            "right_leg",
        )
    },
}

NOTE = (
    "The base_* values are the lineage's share of a character's values and are "
    "read live: a change reaches every existing character of the lineage at "
    "once. Templates, gear and the like add to them. The linked template is "
    "different: a character gets it once, when it is created, so linking "
    "another one changes no existing character. Attribute and skill modifiers, "
    "rules text and cost belong to that template, and changing them there does "
    "reach the characters that have it. A lineage is offered to new characters "
    "whose world, epoch or chosen extensions include one of its extensions; a "
    "core lineage is always offered. npc_only keeps it from players. Lineages "
    "cannot be deleted here, as their characters would be deleted with them."
)


def _value_hint(name):
    text, (minimum, maximum) = VALUES[name]
    default = Lineage._meta.get_field(name).default
    return f"{text} {minimum} to {maximum}; a new lineage starts with {default}."


def linkable_templates(user, obj):
    """The templates ``user`` may link: canon, and for a homebrew lineage also
    the homebrew of its own campaign, character or master plot."""
    if obj is None or not obj.is_homebrew:
        return Template.objects.without_homebrew()
    return exclude_foreign_homebrew(
        visible_objects(Template, user),
        character=obj.homebrew_character,
        campaign=obj.homebrew_campaign,
        plot=obj.homebrew_plot,
        secrets=True,
    )


LINEAGE = ObjectSpec(
    key="lineage",
    segment="lineages",
    model=Lineage,
    singular="lineage",
    fields={
        "name": "The lineage's name.",
        "description": (
            "Who they are, as Markdown. Players read it when they choose a "
            "lineage; rules belong in the template."
        ),
        "template": (
            "The template a new character of this lineage gets, by id or exact "
            "name; use the id, as several templates may share a name. null "
            "links none. It is usually one of the category Lineage "
            "(Abstammung). Create the template first, in "
            "/extensions/<identifier>/templates/index.md."
        ),
        "npc_only": (
            "true if only NPCs may have it: players are not offered it when "
            "they create a character, game masters can give it to the NPCs of "
            "a plot. A new lineage starts with false."
        ),
        **{name: _value_hint(name) for name in VALUES},
    },
    translated=("name", "description"),
    choices={"template": Choice(linkable_templates, listed=False)},
    ranges={name: limits for name, (_text, limits) in VALUES.items()},
    category=None,
    note=NOTE,
    # Lineage.created_by and Character.lineage cascade: deleting the author's
    # account would delete the lineage and every character that has it.
    canon_author=False,
    values=lambda lineage: {
        "npc only": "yes" if lineage.npc_only else "no",
        **{
            name.removeprefix("base_").replace("_", " "): getattr(lineage, name)
            for name in VALUES
        },
    },
    related=("template",),
)


class LineageDoc(ObjectDoc):
    spec = LINEAGE

    def extra(self, obj):
        """The linked template, if the reader may read it, and for whoever
        may change the lineage what a change reaches."""
        template = obj.template
        readable = (
            template is not None
            and visible_objects(Template, self.user).filter(pk=template.pk).exists()
        )
        path = object_link(template) if readable else None
        lines = [f"* template: [{template.name}]({path})"] if readable else []
        return lines, {
            "template": path,
            "note": NOTE if may_write(obj, self.user) else None,
        }


search_lineages = object_searcher(LINEAGE)

patterns = [
    *object_patterns(LINEAGE, LineageDoc),
    *canon_list_patterns(LINEAGE),
]
