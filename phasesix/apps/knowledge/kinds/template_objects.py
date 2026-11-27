"""Character templates as documents (``/templates/<id>.md``) with their
homebrew lists (``/campaigns/<slug>/templates/``,
``/characters/<slug>/homebrew-templates/``, ``/plots/<id>/templates/``), on
the shared ``rules_objects`` spec: their rules, cost, category, modifiers and
the templates they require.
"""

from django.db.models import Q

from apps.homebrew.models import own_homebrew_q
from apps.knowledge.kinds.rules_objects import (
    Choice,
    ObjectDoc,
    ObjectSpec,
    RowList,
    canon_list_patterns,
    everything,
    homebrew_list_patterns,
    modifier_rows,
    object_patterns,
    object_searcher,
    visible_objects,
)
from apps.rules.models import (
    Template,
    TemplateCategory,
    TemplateModifier,
    TemplateRequirement,
)


def requirable_templates(user, template):
    """The templates ``template`` may require: canon, and the homebrew it
    belongs with (its character's, its campaign's, or its master plot's
    lore), as far as ``user`` reads them; never itself. Another campaign's
    homebrew would be a requirement nobody in this one can meet."""
    templates = visible_objects(Template, user).filter(
        Q(is_homebrew=False)
        | own_homebrew_q(
            character=getattr(template, "homebrew_character", None),
            campaign=getattr(template, "homebrew_campaign", None),
            plot=getattr(template, "homebrew_plot", None),
        )
    )
    if template is not None and template.pk:
        templates = templates.exclude(pk=template.pk)
    return templates


TEMPLATE = ObjectSpec(
    key="template",
    segment="templates",
    model=Template,
    singular="template",
    fields={
        "name": "The template's name.",
        "rules": "What the template gives, as Markdown.",
        "category": "The template category, by name or id.",
        "cost": "Its cost in reputation, -1000 to 1000.",
        "show_rules_in_combat": "true to show its rules in combat.",
        "show_in_attack_dice_rolls": "true to show it with attack dice rolls.",
        "is_mastery": "true for a mastery.",
        "npc_only": "true if only NPCs may take it.",
        "quote": "A quote shown with it.",
        "quote_author": "Who said the quote.",
        "modifiers": "",
        "requirements": "",
    },
    translated=("name", "rules"),
    choices={"category": everything(TemplateCategory)},
    ranges={"cost": (-1000, 1000)},
    rows=(
        modifier_rows(TemplateModifier, "template"),
        RowList(
            name="requirements",
            model=TemplateRequirement,
            owner="template",
            hint="The templates a character needs before taking this one.",
            fields={"required_template": "A template, by name or id (search for it)."},
            choices={"required_template": Choice(requirable_templates, listed=False)},
            required=("required_template",),
            unique="required_template",
        ),
    ),
    required=("name", "category"),
    category="category",
    category_key="template_category",
    relation="templates",
    text="rules",
    values=lambda template: {
        "cost": template.cost,
        "mastery": "yes" if template.is_mastery else None,
        "npc only": "yes" if template.npc_only else None,
        "rules in combat": "yes" if template.show_rules_in_combat else None,
        "in attack dice rolls": "yes" if template.show_in_attack_dice_rolls else None,
        "quote": template.quote or None,
        "quote author": template.quote_author or None,
    },
    related=("category",),
)


class TemplateDoc(ObjectDoc):
    spec = TEMPLATE


search_templates = object_searcher(TEMPLATE)

patterns = [
    *object_patterns(TEMPLATE, TemplateDoc),
    *homebrew_list_patterns(TEMPLATE),
    *canon_list_patterns(TEMPLATE),
]
