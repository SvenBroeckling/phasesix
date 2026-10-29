"""A character's attributes, skills, languages, quirks, status effects and
reputation awards, changed only as far as the sheet allows.

Attributes and skills are fixed rows: an attribute takes the sheet's
bonus/malus ``modifier``, a skill's value is computed and read-only. Languages
and quirks are added like in the sheet's object modal, within the open
language slots and the quirks left to choose. Status effects take the
strength the sheet's +/- buttons set. Reputation awards are logged with the
awarding user, as in the sheet's reputation sidebar, and cannot be removed.
"""

from django.core.exceptions import ValidationError
from django.urls import path
from django.utils.translation import get_language
from transmeta import get_real_fieldname_in_each_language

from apps.characters.character_objects import LanguageObject, QuirkObject
from apps.characters.models import (
    CharacterAttribute,
    CharacterLanguage,
    CharacterQuirk,
    CharacterReputationAward,
    CharacterSkill,
    CharacterStatusEffect,
)
from apps.knowledge.docs import assign, check_ranges
from apps.knowledge.kinds.character_relations import (
    Relation,
    RelationIndex,
    SheetObjectRelation,
    editable_character,
    relation_patterns,
)
from apps.knowledge.kinds.data import _short
from apps.rules.models import StatusEffect


def sheet_limit(character, name):
    """``character.<name>`` (e.g. ``max_languages``); ``None`` if it cannot be
    computed, e.g. for a character without the attributes it counts."""
    try:
        return getattr(character, name)
    except CharacterAttribute.DoesNotExist:
        return None


class AttributesRelation(Relation):
    name = "attributes"
    title = "Attributes"
    singular = "attribute"
    model = CharacterAttribute
    catalog_field = "attribute"
    addable = False
    fields = {
        "modifier": "The sheet's bonus (positive) or malus (negative), -10 to 10; "
        "value = base value + modifier.",
    }

    def rows(self, character):
        # Through the related manager, so all rows share the character and its
        # cache of attribute modifiers.
        return character.characterattribute_set.select_related("attribute")

    def row_title(self, row):
        return str(row.attribute.name)

    def describe_row(self, row):
        return f"value {row.value} (base {row.base_value}, modifier {row.modifier:+d})"

    def row_values(self, row):
        return {
            "value": row.value,
            "base_value": row.base_value,
            "modifier": row.modifier,
        }

    def row_body(self, row):
        return (
            "The base value comes from templates, armor, quirks and body "
            "modifications; the modifier is the sheet's bonus or malus."
        )

    def update(self, character, row, fields):
        assign(row, fields, tuple(self.fields))
        check_ranges(row, fields, {"modifier": (-10, 10)})
        row.save()


def skill_values(character):
    """``{skill id: value}`` of ``character``, computed once per character object."""
    values = getattr(character, "_knowledge_skill_values", None)
    if values is None:
        base_values = CharacterSkill.base_values(character)
        attributes = {
            a.attribute_id: a.value
            for a in character.characterattribute_set.select_related("attribute")
        }
        values = {
            skill.skill_id: base_values[skill.skill_id]
            + attributes.get(skill.skill.reference_attribute_1_id, 0)
            for skill in character.characterskill_set.select_related("skill")
        }
        character._knowledge_skill_values = values
    return values


class SkillsRelation(Relation):
    name = "skills"
    title = "Skills"
    singular = "skill"
    model = CharacterSkill
    catalog_field = "skill"
    addable = False

    def rows(self, character):
        return character.characterskill_set.select_related(
            "skill__reference_attribute_1"
        )

    def row_title(self, row):
        return str(row.skill.name)

    def describe_row(self, row):
        value = skill_values(row.character).get(row.skill_id, 0)
        attribute = row.skill.reference_attribute_1
        return f"value {value}" + (f" (with {attribute.name})" if attribute else "")

    def row_values(self, row):
        return {"value": skill_values(row.character).get(row.skill_id, 0)}

    def row_body(self, row):
        return (
            "Read-only: the value is the bonus of templates, armor, quirks and "
            "body modifications plus the reference attribute."
        )


def matches_language(language, value):
    """Whether ``value`` is the id or, in any language, the name of ``language``."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return language.pk == value
    if not isinstance(value, str):
        return False
    names = (
        getattr(language, field)
        for field in get_real_fieldname_in_each_language("name")
    )
    return value.strip().casefold() in {name.casefold() for name in names if name}


class LanguagesRelation(SheetObjectRelation):
    name = "languages"
    title = "Languages"
    singular = "language"
    model = CharacterLanguage
    catalog_field = "language"
    character_object = LanguageObject

    def catalog(self, character):
        return (
            super()
            .catalog(character)
            .select_related("group")
            .order_by(f"name_{get_language()}")
        )

    def add(self, character, obj, fields, check_slots=True):
        """Add like the sheet; ``check_slots=False`` skips the slot limit.

        The game master skips it when creating a plot NPC with its
        languages, as a fresh NPC's attributes give it no slots yet.
        """
        limit = sheet_limit(character, "max_languages")
        count = character.characterlanguage_set.count()
        if check_slots and limit is not None and count >= limit:
            raise ValidationError(
                f"{character.name} already knows {count} of {limit} languages; "
                f"the sheet has no open language slot."
            )
        return super().add(character, obj, fields)

    def choose(self, character, values):
        """The languages of ``catalog()`` that ``values`` name, by id or name.

        A wrong value raises a ``ValidationError`` listing the choices.
        """
        if not isinstance(values, list):
            raise ValidationError("languages: expected a list of language ids or names")
        catalog = list(self.catalog(character))
        chosen = []
        for value in values:
            language = next(
                (obj for obj in catalog if matches_language(obj, value)), None
            )
            if language is None:
                choices = ", ".join(f"{obj.pk} ({obj})" for obj in catalog)
                raise ValidationError(
                    f"languages: no language {value!r}; choices: {choices or 'none'}"
                )
            if language not in chosen:
                chosen.append(language)
        return chosen

    def section(self, obj):
        return str(obj.group or "Other")

    def describe_catalog(self, obj):
        return obj.country_name or None

    def budget(self, character):
        limit = sheet_limit(character, "max_languages")
        if limit is None:
            return None
        count = character.characterlanguage_set.count()
        return f"Language slots used: {count} of {limit}."


class QuirksRelation(SheetObjectRelation):
    name = "quirks"
    title = "Quirks"
    singular = "quirk"
    model = CharacterQuirk
    catalog_field = "quirk"
    character_object = QuirkObject

    def catalog(self, character):
        return super().catalog(character).select_related("category")

    def add(self, character, obj, fields):
        if not character.quirks_need_to_be_chosen:
            raise ValidationError(
                f"{character.name} has no quirk to choose; the sheet offers one "
                f"only for quirks gained from stress."
            )
        return super().add(character, obj, fields)

    def remove(self, character, row):
        character.remove_quirk(row.quirk)

    def section(self, obj):
        return str(obj.category)

    def describe_catalog(self, obj):
        return _short(obj.description, 120)

    def row_body(self, row):
        quirk = row.quirk
        parts = [
            quirk.description or "",
            f"Positive: {quirk.positive_effects}" if quirk.positive_effects else "",
            f"Negative: {quirk.negative_effects}" if quirk.negative_effects else "",
        ]
        return "\n\n".join(part for part in parts if part)

    def budget(self, character):
        return f"Quirks to choose: {character.quirks_need_to_be_chosen}."


STRENGTH_HINT = "The effect's strength, 1 to 20; delete the row to end the effect."


class StatusEffectsRelation(Relation):
    name = "status-effects"
    title = "Status effects"
    singular = "status-effect"
    model = CharacterStatusEffect
    catalog_field = "status_effect"
    fields = {"base_value": STRENGTH_HINT}
    create_fields = {"base_value": "The effect's strength, 1 to 20; default 1."}

    def catalog(self, character):
        # The sheet's wound sidebar offers every active status effect.
        owned = character.characterstatuseffect_set.values("status_effect")
        return StatusEffect.objects.filter(is_active=True).exclude(pk__in=owned)

    def is_owned(self, character, pk):
        if isinstance(pk, bool) or not isinstance(pk, int):
            return False  # the catalog lookup names the expected id
        return character.characterstatuseffect_set.filter(status_effect=pk).exists()

    def add(self, character, obj, fields):
        row = CharacterStatusEffect(
            character=character, status_effect=obj, base_value=1
        )
        self.update(character, row, fields)
        return row

    def update(self, character, row, fields):
        assign(row, fields, tuple(self.fields))
        check_ranges(row, fields, {"base_value": (1, 20)})
        row.save()

    def describe_catalog(self, obj):
        return _short(obj.rules, 120)

    def describe_row(self, row):
        return f"strength {row.base_value}"

    def row_values(self, row):
        return {"base_value": row.base_value}

    def row_body(self, row):
        return row.status_effect.rules or ""


class ReputationAwardsRelation(Relation):
    name = "reputation-awards"
    title = "Reputation awards"
    singular = "reputation-award"
    model = CharacterReputationAward
    create_fields = {
        "amount": "Reputation to award, -100 to 100 and not 0; a negative "
        "amount corrects a mistake.",
        "reason": "What for, at most 200 characters, e.g. 'Session 12: saved "
        "the mill'.",
    }

    def award(self, character, fields, user):
        """Award reputation like the sheet's reputation sidebar, by ``user``."""
        award = CharacterReputationAward(character=character)
        assign(award, fields, tuple(self.create_fields))
        if "amount" not in fields:
            raise ValidationError("amount: required")
        check_ranges(award, fields, {"amount": (-100, 100)})
        if award.amount == 0:
            raise ValidationError("amount: must not be 0")
        return character.award_reputation(
            award.amount, reason=" ".join(award.reason.split()), awarded_by=user
        )

    def create(self, character, fields):
        raise NotImplementedError("ReputationAwardsIndex awards with the user.")

    def remove(self, character, row):
        raise ValidationError(
            "Reputation awards cannot be removed; award a negative amount to "
            "correct one."
        )

    def row_title(self, row):
        return f"{row.amount:+d}" + (f": {row.reason}" if row.reason else "")

    def describe_row(self, row):
        text = f"{row.created_at:%Y-%m-%d}"
        return text + (f", awarded by {row.awarded_by}" if row.awarded_by else "")

    def row_values(self, row):
        return {
            "amount": row.amount,
            "reason": row.reason or None,
            "created_at": row.created_at.isoformat(),
            "awarded_by": str(row.awarded_by) if row.awarded_by else None,
        }

    def budget(self, character):
        return (
            f"Reputation {character.reputation}, available "
            f"{character.reputation_available}."
        )


class ReputationAwardsIndex(RelationIndex):
    """The awards; ``write`` awards reputation, logged with the writing user."""

    def editing_hint(self, character):
        hints = "; ".join(
            f"`{name}`: {hint}" for name, hint in self.relation.create_fields.items()
        )
        return (
            f"Write {hints} to award reputation, logged with you as the awarding "
            f"user; awards cannot be removed. {self.relation.budget(character)}"
        )

    def write(self, fields):
        character = editable_character(self.user, self.character, "change")
        award = self.relation.award(character, fields, self.user)
        return self.relation.row_link(award)


def _award_patterns():
    """The relation's paths, with an index that knows the awarding user."""
    patterns = relation_patterns(ReputationAwardsRelation)
    index = patterns[0]  # relation_patterns puts index.md first
    patterns[0] = path(
        str(index.pattern), ReputationAwardsIndex, index.default_args, name=index.name
    )
    return patterns


patterns = [
    *relation_patterns(
        AttributesRelation,
        SkillsRelation,
        LanguagesRelation,
        QuirksRelation,
        StatusEffectsRelation,
    ),
    *_award_patterns(),
]
