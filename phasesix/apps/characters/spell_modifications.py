"""What the "Add Modification" modal (modals/add_spell_template.html) shows for one spell.

For every spell template the character may add: what it changes on this spell (a value before
and after, or the affinity, school or shape it sets), what it costs against the free spell
points, and how often the spell already has it.
"""

from collections import Counter
from dataclasses import dataclass, field

from django.utils.translation import gettext_lazy as _

from apps.magic.models import SPELL_ATTRIBUTE_CHOICES

ATTRIBUTE_LABELS = dict(SPELL_ATTRIBUTE_CHOICES)

# Values the rules keep at 1 or more ("mindestens jedoch 1": Einfach auszuführen, Schnelle Ausführung).
AT_LEAST_ONE = ("actions", "arcana_cost")

# A modifier that sets a kind: its field, the spell's own value of it (BaseSpell), label.
CHANGE_KINDS = (
    ("variant_change", "variant", _("Affinity")),
    ("type_change", "type", _("School")),
    ("shape_change", "shape", _("Shape")),
)


@dataclass
class Effect:
    """One change of a template on this spell. A value (``attribute``) has ``before`` and
    ``after``; a kind (affinity, school, shape) the ``after`` it sets, ``active`` when the spell
    has it already and ``changed_by`` the applied template that already sets this kind."""

    label: str
    before: object
    after: object
    amount: int | None = None
    active: bool = False
    changed_by: str | None = None


@dataclass
class Offer:
    template: object
    effects: list = field(default_factory=list)
    applied: int = 0
    over_budget: bool = False

    @property
    def dom_id(self):
        return f"spellmod-{self.template.pk}"


@dataclass
class OfferGroup:
    category: object
    offers: list

    @property
    def dom_id(self):
        return f"spellmod-category-{self.category.pk}"


@dataclass
class SpellModificationMenu:
    stats: list
    applied: list
    groups: list
    points_available: int


def spell_modification_menu(character_spell, templates):
    """The modal's content for ``character_spell``; ``templates`` are the ones offered
    (``SpellTemplate.objects.offered_to``), with their category and modifiers loaded."""
    applied_rows = list(
        character_spell.characterspelltemplate_set.select_related(
            "spell_template"
        ).prefetch_related(
            "spell_template__spelltemplatemodifier_set__variant_change",
            "spell_template__spelltemplatemodifier_set__type_change",
            "spell_template__spelltemplatemodifier_set__shape_change",
        )
    )
    # The spell's values now, as CharacterSpell.power, .range, .actions, .arcana_cost,
    # .variant, .spell_type and .shape read them, from the rows loaded above (the properties
    # query each applied template again).
    spell = character_spell.spell
    modifiers = [
        (row.spell_template, modifier)
        for row in applied_rows
        for modifier in row.spell_template.spelltemplatemodifier_set.all()
    ]

    def total(attribute):
        return sum(
            modifier.attribute_modifier or 0
            for _template, modifier in modifiers
            if modifier.attribute == attribute
        )

    current = {
        "power": 1 + total("power"),
        "range": spell.range + total("range"),
        "actions": spell.actions + total("actions"),
        "arcana_cost": spell.arcana_cost + total("arcana_cost"),
    }
    kinds = {}
    for change_field, spell_field, label in CHANGE_KINDS:
        # The first applied template that sets this kind wins, as in the properties.
        changed_by, target = next(
            (
                (template, getattr(modifier, change_field))
                for template, modifier in modifiers
                if getattr(modifier, f"{change_field}_id")
            ),
            (None, None),
        )
        now = target if changed_by is not None else getattr(spell, spell_field)
        kinds[change_field] = (now, changed_by, label)

    points_available = character_spell.character.spell_points_available
    applied_counts = Counter(row.spell_template_id for row in applied_rows)

    groups = {}
    for template in templates:
        offer = Offer(
            template=template,
            applied=applied_counts[template.pk],
            over_budget=template.spell_point_cost > points_available,
        )
        for modifier in template.spelltemplatemodifier_set.all():
            if modifier.attribute and modifier.attribute_modifier:
                before = current.get(modifier.attribute, 0)
                after = before + modifier.attribute_modifier
                if modifier.attribute in AT_LEAST_ONE:
                    after = max(after, 1)
                offer.effects.append(
                    Effect(
                        label=ATTRIBUTE_LABELS.get(
                            modifier.attribute, modifier.attribute
                        ),
                        before=before,
                        after=after,
                        amount=modifier.attribute_modifier,
                    )
                )
            for change_field, _prop, _label in CHANGE_KINDS:
                target = getattr(modifier, change_field)
                if target is None:
                    continue
                now, changed_by, label = kinds[change_field]
                offer.effects.append(
                    Effect(
                        label=label,
                        before=now,
                        after=target,
                        active=now == target,
                        changed_by=(
                            changed_by.name
                            if changed_by is not None and now != target
                            else None
                        ),
                    )
                )
        groups.setdefault(template.category, []).append(offer)

    stats = [
        (ATTRIBUTE_LABELS["power"], current["power"]),
        (ATTRIBUTE_LABELS["range"], current["range"]),
        (ATTRIBUTE_LABELS["actions"], current["actions"]),
        (ATTRIBUTE_LABELS["arcana_cost"], current["arcana_cost"]),
        *((label, value) for value, _changed_by, label in kinds.values()),
    ]
    applied = []
    for row in applied_rows:
        if row.spell_template.name not in [name for name, _count in applied]:
            applied.append(
                (row.spell_template.name, applied_counts[row.spell_template_id])
            )
    return SpellModificationMenu(
        stats=stats,
        applied=applied,
        groups=[
            OfferGroup(category, offers)
            for category, offers in sorted(groups.items(), key=lambda item: item[0].pk)
        ],
        points_available=points_available,
    )
