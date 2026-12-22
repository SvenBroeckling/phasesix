"""Character templates as documents (``/templates/<id>.md``) with their
homebrew lists (``/campaigns/<slug>/templates/``,
``/characters/<slug>/homebrew-templates/``, ``/plots/<id>/templates/``), on
the shared ``rules_objects`` spec: their rules, cost, category and modifiers.
A lineage's variant names its lineage (``variant_of``), which the lineage's
document sets (``lineage_objects.py``).
"""

from django.core.exceptions import PermissionDenied, ValidationError

from apps.knowledge.docs import lineage_rules
from apps.knowledge.kinds.rules_objects import (
    ObjectDoc,
    ObjectSpec,
    canon_list_patterns,
    everything,
    homebrew_list_patterns,
    may_write,
    modifier_rows,
    object_link,
    object_patterns,
    object_searcher,
    visible_objects,
)
from apps.rules.models import (
    Extension,
    Lineage,
    Template,
    TemplateCategory,
    TemplateModifier,
)

HIDDEN_HINT = (
    "The identifiers of the worlds (from /extensions/index.md) that leave the "
    "template out of their lists, pickers and rulebook, though its extensions, "
    "say their epoch, include them; new characters there do not get it as a "
    "lineage's variant either. A list replacing the current ones, [] for none. "
    "Characters that have the template keep it."
)


IMAGE_NOTE = (
    "The image slot main is for a typical representative as a whole figure on a "
    "transparent background: a PNG with an alpha channel (WebP works too), "
    "portrait 2:3, best 1024 x 1536 pixels and at least 832 x 1248, the figure "
    "centred with a little margin, at most 10 MB. The site never crops it. The "
    "image of a lineage's variant is shown when a character is created, next to "
    "the lineage and where the variant is chosen."
)


class TemplateSpec(ObjectSpec):
    """``hidden_in_worlds`` is writable where ``extensions`` are: for superusers,
    on canon."""

    def field_hints(self, user, obj=None):
        hints = super().field_hints(user, obj)
        if self.writes_extensions(obj, user):
            hints["hidden_in_worlds"] = HIDDEN_HINT
        return hints

    def assign(self, obj, fields, user):
        fields = dict(fields)
        if "hidden_in_worlds" not in fields:
            return super().assign(obj, fields, user)
        worlds = self.worlds(obj, fields.pop("hidden_in_worlds"), user)
        write_later = super().assign(obj, fields, user)

        def write_worlds(saved):
            write_later(saved)
            saved.hidden_in_worlds.set(worlds)

        return write_worlds

    def worlds(self, obj, value, user):
        if not self.writes_extensions(obj, user):
            raise PermissionDenied(
                "hidden_in_worlds: only a superuser sets it, on core content."
            )
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValidationError(
                "hidden_in_worlds: expected a list of world identifiers"
            )
        worlds = Extension.objects.filter(type=Extension.TYPE_WORLD)
        found = {world.identifier: world for world in worlds}
        for identifier in value:
            if identifier not in found:
                raise ValidationError(
                    f"hidden_in_worlds: no world '{identifier}'; see "
                    "/extensions/index.md"
                )
        return [found[identifier] for identifier in value]


TEMPLATE = TemplateSpec(
    key="template",
    segment="templates",
    model=Template,
    singular="template",
    fields={
        "name": "The template's name.",
        "rules": (
            "What the template gives, as Markdown. What holds for every variant "
            "of a lineage belongs in the rules of the lineage's document."
        ),
        "category": "The template category, by name or id.",
        "cost": "Its cost in reputation, -1000 to 1000.",
        "show_rules_in_combat": "true to show its rules in combat.",
        "show_in_attack_dice_rolls": "true to show it with attack dice rolls.",
        "is_mastery": "true for a mastery.",
        "npc_only": "true if only NPCs may take it.",
        "quote": "A quote shown with it.",
        "quote_author": "Who said the quote.",
        "modifiers": "",
    },
    translated=("name", "rules"),
    choices={"category": everything(TemplateCategory)},
    ranges={"cost": (-1000, 1000)},
    rows=(modifier_rows(TemplateModifier, "template"),),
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
    related=("category", "variant_of"),
    note=IMAGE_NOTE,
)


class TemplateDoc(ObjectDoc):
    spec = TEMPLATE

    def readable_lineage(self, obj):
        """The lineage it is a variant of, None if the reader may not read it."""
        lineage = obj.variant_of
        if (
            lineage is None
            or not visible_objects(Lineage, self.user).filter(pk=lineage.pk).exists()
        ):
            return None
        return lineage

    def further_sections(self, obj):
        """The rules of its lineage, which hold for the variant too."""
        return filter(None, [lineage_rules(self.readable_lineage(obj))])

    def extra(self, obj):
        """The lineage the template is a variant of, if the reader may read it,
        and for whoever may change them the worlds it is hidden in and what its
        image should be."""
        lines, values = [], {}
        if may_write(obj, self.user):
            values["note"] = IMAGE_NOTE
        if (lineage := self.readable_lineage(obj)) is not None:
            path = object_link(lineage)
            lines.append(f"* variant of: [{lineage.name}]({path})")
            values["variant_of"] = path
        if self.spec.writes_extensions(obj, self.user):
            values["hidden_in_worlds"] = [
                world.identifier for world in obj.hidden_in_worlds.order_by("pk")
            ]
        return lines, values


search_templates = object_searcher(TEMPLATE)

patterns = [
    *object_patterns(TEMPLATE, TemplateDoc),
    *homebrew_list_patterns(TEMPLATE),
    *canon_list_patterns(TEMPLATE),
]
