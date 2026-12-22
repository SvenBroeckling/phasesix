"""Lineages as documents (``/lineages/<id>.md``) with their canon lists per
extension, on the shared ``rules_objects`` spec: the values a character starts
from (``Lineage.base_*``), its template points and its variants, the templates
of which a new character gets one (``Template.variant_of``). There are no
homebrew lists, a homebrew lineage is read and changed through its document. No
document deletes one: ``Character.lineage`` cascades, so its characters would
go with it.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Prefetch

from apps.homebrew.models import exclude_foreign_homebrew
from apps.knowledge.docs import image_url
from apps.knowledge.kinds.rules_objects import (
    ObjectDoc,
    ObjectSpec,
    _unlisted_choice,
    canon_list_patterns,
    may_write,
    object_link,
    object_patterns,
    object_searcher,
    visible_objects,
)
from apps.knowledge.kinds.template_objects import readable_world_images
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
    "once. Templates, gear and the like add to them. variants are templates: a "
    "character has exactly one of its lineage's variants, and gets it when it is "
    "created, so another list of variants changes no existing character. "
    "rules is read live too and holds for every variant. Attribute and skill "
    "modifiers, cost and the rules of one variant belong to the variant's "
    "template, and changing them there does reach the characters that have it. "
    "So does the variant's image, which character creation shows: upload it to "
    "the template's document. "
    "Most lineages have one variant; several are for a lineage that comes in "
    "kinds, such as the models of an android. Which ones a new character may "
    "have depends on the variant's own document: those whose extensions "
    "include the character's world, epoch or another of its extensions, or the "
    "core. If none fits, all of the lineage's variants count. A variant with "
    "the character's world in hidden_in_worlds, or with npc_only for a player "
    "character, never counts. If several count, whoever creates the "
    "character chooses one; NPCs made from a list of names get the one with the "
    "lowest id. No template list offers a variant or accepts "
    "it, whatever its category. A lineage is offered to new characters "
    "whose world, epoch or chosen extensions include one of its extensions; a "
    "core lineage is always offered. npc_only keeps it from players. Lineages "
    "cannot be deleted here, as their characters would be deleted with them."
)


def _value_hint(name):
    text, (minimum, maximum) = VALUES[name]
    default = Lineage._meta.get_field(name).default
    return f"{text} {minimum} to {maximum}; a new lineage starts with {default}."


def variant_scope(user, lineage):
    """The templates the field ``variants`` of ``lineage`` is about: canon for
    a canon lineage, for a homebrew one the homebrew of its own campaign,
    character or master plot that ``user`` sees."""
    if not lineage.is_homebrew:
        return Template.objects.without_homebrew()
    return exclude_foreign_homebrew(
        visible_objects(Template, user).filter(is_homebrew=True),
        character=lineage.homebrew_character,
        campaign=lineage.homebrew_campaign,
        plot=lineage.homebrew_plot,
        secrets=True,
    )


class LineageSpec(ObjectSpec):
    """``variants`` is the reverse side of ``Template.variant_of``: a list of
    templates that replaces the current ones."""

    def assign(self, obj, fields, user):
        fields = dict(fields)
        if "template" in fields:
            raise ValidationError(
                "template: a lineage has no single template any more; write "
                "variants, a list of template ids or exact names (one entry for "
                "a lineage with one template)."
            )
        if "variants" not in fields:
            return super().assign(obj, fields, user)
        chosen = self.choose_variants(obj, fields.pop("variants"), user)
        write_later = super().assign(obj, fields, user)

        def write_variants(saved):
            write_later(saved)
            for variant in variant_scope(user, saved).filter(variant_of=saved):
                if variant not in chosen:
                    self.set_lineage(variant, None, user)
            for variant in chosen:
                if variant.variant_of_id != saved.pk:
                    self.set_lineage(variant, saved, user)

        return write_variants

    @staticmethod
    def choose_variants(obj, value, user):
        if not isinstance(value, list):
            raise ValidationError(
                "variants: expected a list of template ids or exact names"
            )
        chosen = {}
        for entry in value:
            variant = _unlisted_choice(variant_scope(user, obj), entry, "variants")
            if variant.variant_of_id and variant.variant_of_id != obj.pk:
                raise ValidationError(
                    f"variants: '{variant}' ({variant.pk}) is already a variant of "
                    "another lineage; its document names it as variant_of. Take "
                    "it off that lineage's variants first."
                )
            chosen[variant.pk] = variant
        return list(chosen.values())

    @staticmethod
    def set_lineage(variant, lineage, user):
        if not may_write(variant, user):
            raise PermissionDenied(
                f"variants: you may not edit the template '{variant}' ({variant.pk})."
            )
        variant.variant_of = lineage
        variant.save(update_fields=["variant_of", "modified_at"])


LINEAGE = LineageSpec(
    key="lineage",
    segment="lineages",
    model=Lineage,
    singular="lineage",
    fields={
        "name": "The lineage's name.",
        "description": (
            "Who they are, as Markdown. Players read it when they choose a "
            "lineage; what they can do in the rules belongs in rules."
        ),
        "rules": (
            "The rules text that holds for all variants of the lineage, in every "
            "world that offers it, as Markdown; null for none, the usual case. "
            "Creation, the sheets of its characters and its variants' pages show "
            "it once, on top of the variant's own rules, so take it out of "
            "those. What only one variant has, or what is only true in one "
            "world, belongs in the rules of those variants' templates, and who "
            "they are in description."
        ),
        "variants": (
            "The lineage's variants: the templates of which each of its "
            "characters has exactly one. Usually one, of the category Lineage "
            "(Abstammung). A list of template ids (best, as names may repeat) or "
            "exact names, replacing the current ones; [] removes all, and a "
            "template taken off the list is an ordinary template again. Create "
            "the templates first, in "
            "/extensions/<identifier>/templates/index.md of the extension the "
            "variant is for. A variant of another lineage is refused. A canon "
            "lineage takes canon templates, and homebrew variants of it stay as "
            "they are; a homebrew lineage takes homebrew of its own campaign, "
            "character or master plot."
        ),
        "npc_only": (
            "true if only NPCs may have it: players are not offered it when "
            "they create a character, game masters can give it to the NPCs of "
            "a plot. A new lineage starts with false."
        ),
        **{name: _value_hint(name) for name in VALUES},
    },
    translated=("name", "description", "rules"),
    sections=("rules",),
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
)


class LineageDoc(ObjectDoc):
    spec = LINEAGE

    def extra(self, obj):
        """The variants the reader may read, and for whoever may change the
        lineage what a change reaches."""
        variants = list(
            visible_objects(Template, self.user)
            .filter(variant_of=obj)
            .prefetch_related(
                Prefetch(
                    "world_images",
                    queryset=readable_world_images(self.user),
                    to_attr="readable_world_images",
                )
            )
            .order_by("pk")
        )
        names = ", ".join(
            f"[{variant.name}]({object_link(variant)})"
            + image_links(variant, variant.readable_world_images)
            for variant in variants
        )
        return [f"* variants: {names}"] if variants else [], {
            "variants": [object_link(variant) for variant in variants],
            "note": NOTE if may_write(obj, self.user) else None,
        }


def image_links(variant, world_images):
    """Links to the images of ``variant`` in brackets, its own first and then
    ``world_images`` by the identifiers of their worlds; empty without any."""
    images = [("image", variant)] if variant.image else []
    images += [(f"image in {row.world.identifier}", row) for row in world_images]
    links = ", ".join(f"[{text}]({image_url(row.image)})" for text, row in images)
    return f" ({links})" if links else ""


search_lineages = object_searcher(LINEAGE)

patterns = [
    *object_patterns(LINEAGE, LineageDoc),
    *canon_list_patterns(LINEAGE),
]
