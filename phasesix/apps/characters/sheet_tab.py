"""What the sheet tab (fragments/character.html) shows of knowledge and shadows.

Shadows are the rules of the character's templates (and its horror quirks) and of its
lineage, which hold for each of the lineage's variants. A template
whose rules show on the combat tab (``Template.show_rules_in_combat``) counts as active:
it is what a player does or triggers in play. The rules text is free text, so how often a
shadow may be used is read from it (``usage_limit``): "zweimal pro Sitzung", "Einmal am
Tag", "once per combat" and the like.
"""

import re
from dataclasses import dataclass, field

_GERMAN_COUNTS = {"einmal": 1, "zweimal": 2, "dreimal": 3, "viermal": 4, "fünfmal": 5}
_ENGLISH_COUNTS = {"once": 1, "twice": 2, "thrice": 3}

_USAGE_DE = re.compile(
    r"\b(?P<count>einmal|zweimal|dreimal|viermal|fünfmal|\d+\s*-?\s*mal)\s+"
    r"(?P<per>pro|je|am|in jeder|jede[nrs]?)\s+"
    r"(?P<unit>Kampfrunde|Runde|Kampf|Spielsitzung|Sitzung|Szene|Rast|Tag|Abenteuer)\b",
    re.IGNORECASE,
)
_USAGE_EN = re.compile(
    r"\b(?P<count>once|twice|thrice|\d+\s+times|three times)\s+"
    r"(?P<per>per|each|every|a)\s+"
    r"(?P<unit>combat round|round|combat|fight|session|scene|rest|day|adventure)\b",
    re.IGNORECASE,
)
# "As an reaction" is tolerated: a typo the site's English rules texts had.
_REACTION = re.compile(r"\b(als (eine )?Reaktion|as an? reaction)\b", re.IGNORECASE)


def usage_limit(text):
    """``"2× pro Sitzung"`` for "zweimal pro Sitzung" in ``text``, None without a limit.

    The preposition and unit keep the text's own words and language.
    """
    if not text:
        return None
    for pattern, counts in ((_USAGE_DE, _GERMAN_COUNTS), (_USAGE_EN, _ENGLISH_COUNTS)):
        match = pattern.search(text)
        if match is None:
            continue
        word = match["count"].lower()
        digits = re.match(r"\d+", word)
        count = int(digits.group()) if digits else counts.get(word, 3)
        unit = match["unit"]
        if pattern is _USAGE_DE:
            unit = unit[0].upper() + unit[1:]
        return f"{count}× {match['per'].lower()} {unit}"
    return None


def is_reaction(text):
    return bool(text and _REACTION.search(text))


@dataclass
class Shadow:
    """One entry of the sheet's shadow list."""

    name: str
    source: str
    text: str
    sidebar_template: str
    pk: int
    active: bool = False
    usage: str | None = None
    reaction: bool = False
    effects: list = field(default_factory=list)

    @property
    def dom_id(self):
        """The prefix of the card's element ids (its button's name and description)."""
        return f"sheet-shadow-{self.sidebar_template}-{self.pk}"


def template_shadow(character_template):
    """A template with rules as a shadow card; active when its rules show in combat."""
    template = character_template.template
    rules = template.rules or ""
    return Shadow(
        name=template.name,
        source=str(template.category),
        text=rules,
        sidebar_template="template_shadow",
        pk=character_template.pk,
        active=template.show_rules_in_combat,
        usage=usage_limit(rules),
        reaction=is_reaction(rules),
    )


def lineage_shadow(character):
    """The rules of the character's lineage as a shadow card, None without any; active
    when those of its variant are."""
    lineage = character.lineage
    if not lineage.rules:
        return None
    variant = character.variant
    return Shadow(
        name=lineage.name,
        source="lineage",
        text=lineage.rules,
        sidebar_template="lineage_rules",
        pk=character.pk,
        active=variant is not None and variant.show_rules_in_combat,
        usage=usage_limit(lineage.rules),
        reaction=is_reaction(lineage.rules),
    )


def template_shadows(character, rows):
    """The shadows of the character's template ``rows``, that of its lineage directly
    before the variant's, or first without one."""
    rows = list(rows)
    shadows = [template_shadow(row) for row in rows]
    lineage = lineage_shadow(character)
    if lineage is not None:
        place = next((i for i, row in enumerate(rows) if row.is_variant), 0)
        shadows.insert(place, lineage)
    return shadows


def sheet_shadows(character):
    """The character's shadows, actives first: lineage and templates with rules, then
    quirks."""
    shadows = template_shadows(
        character, character.templates_with_rules.select_related("template__category")
    )
    for character_quirk in character.characterquirk_set.select_related("quirk"):
        quirk = character_quirk.quirk
        shadows.append(
            Shadow(
                name=quirk.name,
                source="quirk",
                text=quirk.description or "",
                sidebar_template="quirk",
                pk=character_quirk.pk,
                effects=[
                    effect
                    for effect in (
                        ("positive", quirk.positive_effects),
                        ("negative", quirk.negative_effects),
                    )
                    if effect[1]
                ],
            )
        )
    # Stable: within actives and passives the templates keep their order.
    return sorted(shadows, key=lambda shadow: not shadow.active)


def combat_shadows(character):
    """The combat tab's shadows: the templates whose rules show in combat, and the
    lineage if its variant is one of them."""
    shadows = template_shadows(
        character,
        character.templates_with_combat_rules.select_related("template__category"),
    )
    return [shadow for shadow in shadows if shadow.active]


@dataclass
class KnowledgeEntry:
    knowledge: object
    value: int
    skill: object = None
    skill_value: int = 0

    @property
    def total(self):
        """The dice a roll on this knowledge uses (``Character.knowledge_breakdown``)."""
        return self.value + self.skill_value


def sheet_knowledge(character):
    """The character's knowledge with the value of its skill, sorted by name."""
    knowledge = character.knowledge_dict()
    if not knowledge:
        return []
    skill_ids = {item.skill_id for item in knowledge if item.skill_id}
    skill_values = {
        character_skill.skill_id: character_skill.value
        for character_skill in character.characterskill_set.filter(
            skill_id__in=skill_ids
        ).select_related("skill")
    }
    entries = []
    for item, value in knowledge.items():
        skill_value = skill_values.get(item.skill_id, 0) if item.skill_id else 0
        entries.append(
            KnowledgeEntry(
                knowledge=item,
                value=value,
                skill=item.skill if item.skill_id else None,
                skill_value=skill_value,
            )
        )
    return sorted(entries, key=lambda entry: str(entry.knowledge).lower())
