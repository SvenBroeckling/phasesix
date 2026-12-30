"""A character with everything its sheet needs, but nothing chosen yet."""

from django.db import transaction

from apps.armory.models import CurrencyMapUnit
from apps.characters.models import Character, CharacterAttribute, CharacterSkill
from apps.rules.models import Attribute, Skill


@transaction.atomic
def create_bare_character(extensions, currency_map, lineage, variant=None, **fields):
    """Create a character of ``lineage`` in ``extensions``, with the lineage's
    health and arcana, every skill and attribute, and no money. ``fields`` are
    the character's other fields, ``variant`` one of the lineage's variants."""
    character = Character.objects.create(
        lineage=lineage,
        health=lineage.base_max_health,
        arcana=lineage.base_max_arcana,
        currency_map=currency_map,
        may_appear_on_start_page=False,
        **fields,
    )
    character.extensions.add(*extensions)
    common_unit = CurrencyMapUnit.objects.filter(
        currency_map=currency_map, is_common=True
    ).first()
    if common_unit is not None:
        character.charactercurrency_set.create(
            currency_map_unit=common_unit, quantity=0
        )
    CharacterSkill.objects.bulk_create(
        CharacterSkill(character=character, skill=skill)
        for skill in Skill.objects.all()
    )
    CharacterAttribute.objects.bulk_create(
        CharacterAttribute(character=character, attribute=attribute)
        for attribute in Attribute.objects.all()
    )
    if variant is not None:
        character.set_variant(variant)
    return character
