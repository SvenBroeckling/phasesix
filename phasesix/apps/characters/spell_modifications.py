"""What the "Add Modification" modal (modals/add_spell_template.html) shows for one spell.

For every spell template the character may add: what it changes on this spell (each value
before and after adding it, by the model's rules, including what the templates it replaces took
away), what it costs against the free spell points, which applied templates it replaces and how
often the spell already has it.
"""

from collections import Counter
from dataclasses import dataclass, field

from django.utils.translation import gettext_lazy as _

from apps.characters.models.magic import replacing_kinds, spell_values
from apps.magic.models import SPELL_ATTRIBUTE_CHOICES

ATTRIBUTE_LABELS = dict(SPELL_ATTRIBUTE_CHOICES)

# The spell's values in the strip's order: the SpellValues field, its label and, for a kind a
# template sets (affinity, school, shape), the modifier field that sets it.
STATS = (
    ("power", ATTRIBUTE_LABELS["power"], None),
    ("range", ATTRIBUTE_LABELS["range"], None),
    ("actions", ATTRIBUTE_LABELS["actions"], None),
    ("arcana_cost", ATTRIBUTE_LABELS["arcana_cost"], None),
    ("variant", _("Affinity"), "variant_change"),
    ("spell_type", _("School"), "type_change"),
    ("shape", _("Shape"), "shape_change"),
)


@dataclass
class Effect:
    """One value a template changes on this spell, ``before`` and ``after`` adding it (the
    model's rules: spell_values). ``amount`` is the template's own modifier of a number,
    ``active`` marks an affinity, school or shape the spell has already."""

    label: str
    before: object
    after: object
    amount: int | None = None
    active: bool = False


@dataclass
class Offer:
    template: object
    effects: list = field(default_factory=list)
    applied: int = 0
    over_budget: bool = False
    # The names of the applied templates this one replaces (CharacterSpell.add_template).
    replaces: list = field(default_factory=list)
    # Its rules only say what the before → after line shows (a template that sets an
    # affinity, school or shape and nothing else): the tile keeps them for screen readers.
    rules_restate: bool = False
    # Just added (the modal after adding one): the tile says so and keeps the focus.
    added: bool = False

    @property
    def dom_id(self):
        return f"spellmod-{self.template.pk}"


@dataclass
class OfferGroup:
    category: object
    offers: list
    # The category the modal opens with: the first, or the one of a just added template.
    open: bool = False

    @property
    def dom_id(self):
        return f"spellmod-category-{self.category.pk}"


@dataclass
class SpellModificationMenu:
    stats: list
    applied: list
    groups: list
    points_available: int

    @property
    def any_over_budget(self):
        return any(offer.over_budget for group in self.groups for offer in group.offers)


def spell_modification_menu(character_spell, templates, added_pk=None):
    """The modal's content for ``character_spell``; ``templates`` are the ones offered
    (``SpellTemplate.objects.offered_to``), with their category and modifiers loaded.
    ``added_pk`` is the template just added, if the modal shows the result of adding."""
    spell = character_spell.spell
    rows = character_spell.applied_rows()
    now = spell_values(spell, [row.spell_template for row in rows])
    points_available = character_spell.character.spell_points_available
    applied_counts = Counter(row.spell_template_id for row in rows)

    groups = {}
    for template in templates:
        # As CharacterSpell.add_template: the rows setting a kind this one sets go.
        kinds = replacing_kinds(template)
        replaced = [
            row for row in rows if kinds and kinds & replacing_kinds(row.spell_template)
        ]
        kept = [row.spell_template for row in rows if row not in replaced]
        then = spell_values(spell, [*kept, template])
        freed = sum(row.spell_template.spell_point_cost for row in replaced)
        offer = Offer(
            template=template,
            added=template.pk == added_pk,
            applied=applied_counts[template.pk],
            over_budget=template.spell_point_cost - freed > points_available,
            replaces=list(
                dict.fromkeys(
                    row.spell_template.name
                    for row in replaced
                    if row.spell_template_id != template.pk
                )
            ),
        )
        amounts = Counter()
        for modifier in template.spelltemplatemodifier_set.all():
            if modifier.attribute:
                amounts[modifier.attribute] += modifier.attribute_modifier or 0
        offer.rules_restate = bool(kinds) and not amounts
        for name, label, change_field in STATS:
            before, after = getattr(now, name), getattr(then, name)
            touched = name in amounts or (change_field and change_field in kinds)
            if touched or before != after:
                offer.effects.append(
                    Effect(
                        label=label,
                        before=before,
                        after=after,
                        amount=amounts.get(name) or None,
                        active=bool(change_field) and before == after,
                    )
                )
        groups.setdefault(template.category, []).append(offer)

    applied = []
    for row in rows:
        name = row.spell_template.name
        if name not in [applied_name for applied_name, _count in applied]:
            applied.append((name, applied_counts[row.spell_template_id]))
    ordered = [
        OfferGroup(category, offers)
        for category, offers in sorted(groups.items(), key=lambda item: item[0].pk)
    ]
    if ordered:
        open_group = next(
            (g for g in ordered if any(o.added for o in g.offers)), ordered[0]
        )
        open_group.open = True
    return SpellModificationMenu(
        stats=[(label, getattr(now, name)) for name, label, _field in STATS],
        applied=applied,
        groups=ordered,
        points_available=points_available,
    )
