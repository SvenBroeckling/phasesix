"""Where a character's values come from.

A ``Breakdown`` lists the sources of one value (an attribute, a skill, a
knowledge or an aspect-derived value such as max health) and their amounts;
the amounts add up to ``total``, the value the sheet shows. The sheet's
numbers are computed from the same entries, so the list and the number agree.

Every entry has

- ``kind``: one of ``KINDS``: ``base`` (a system base such as an attribute's
  1), ``lineage`` (a flat ``Lineage.base_*`` field), ``lineage_template`` (the
  character's template that is its lineage's template), ``template``,
  ``riot_gear``, ``quirk``, ``body_modification``, ``attribute`` (a term taken
  from an attribute's value), ``skill`` (a term taken from a skill's value),
  ``manual`` (a value stored on the sheet), ``encumbrance``, ``other``;
- ``label``: the source's display name;
- ``amount``: a signed int;
- ``source``: the character's row it comes from (``CharacterTemplate``,
  ``CharacterRiotGear``, ``CharacterQuirk``, ``CharacterBodyModification``,
  ``CharacterAttribute``, ``CharacterSkill``) or None;
- ``note``: a short remark or "".

Entries of the same kind and source are merged; entries with amount 0 are left
out, except a ``base``, ``lineage`` or ``manual`` entry when nothing else is
left.
"""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from django.db.models import F
from django.utils.translation import gettext, pgettext_lazy
from django.utils.translation import gettext_lazy as _

from apps.rules.models import Knowledge, riot_gear_that_counts

BASE = "base"
LINEAGE = "lineage"
LINEAGE_TEMPLATE = "lineage_template"
TEMPLATE = "template"
RIOT_GEAR = "riot_gear"
QUIRK = "quirk"
BODY_MODIFICATION = "body_modification"
ATTRIBUTE = "attribute"
SKILL = "skill"
MANUAL = "manual"
ENCUMBRANCE = "encumbrance"
OTHER = "other"

# In the order a breakdown lists them.
KINDS = (
    BASE,
    LINEAGE,
    LINEAGE_TEMPLATE,
    TEMPLATE,
    RIOT_GEAR,
    QUIRK,
    BODY_MODIFICATION,
    ATTRIBUTE,
    SKILL,
    MANUAL,
    ENCUMBRANCE,
    OTHER,
)
# Kept with amount 0 when a value has no other entry, so it shows one line.
KEPT_WHEN_ALONE = frozenset({BASE, LINEAGE, MANUAL})
# Knowledge modifiers are read from templates only (riot gear, quirks and body
# modifications that carry one are ignored), as they always were.
KNOWLEDGE_KINDS = frozenset({LINEAGE_TEMPLATE, TEMPLATE})


@dataclass(frozen=True)
class BreakdownEntry:
    kind: str
    label: str
    amount: int
    source: object = None
    note: str = ""

    def _merge_key(self):
        if self.source is not None:
            return (self.kind, self.source._meta.label, self.source.pk, self.note)
        return (self.kind, str(self.label), self.note)


@dataclass(frozen=True)
class Breakdown:
    total: int
    entries: tuple

    @classmethod
    def from_entries(cls, entries):
        merged = {}
        for entry in entries:
            key = entry._merge_key()
            if key in merged:
                entry = replace(merged[key], amount=merged[key].amount + entry.amount)
            merged[key] = entry
        total = sum(entry.amount for entry in merged.values())
        kept = [entry for entry in merged.values() if entry.amount]
        if not kept:
            kept = [e for e in merged.values() if e.kind in KEPT_WHEN_ALONE][:1]
        kept.sort(key=lambda e: (KINDS.index(e.kind), str(e.label).casefold()))
        return cls(total=total, entries=tuple(kept))


# The ModifierBase columns the ledger reads, annotated as ``m_<name>``.
MODIFIER_COLUMNS = (
    "id",
    "aspect",
    "aspect_modifier",
    "attribute",
    "attribute_modifier",
    "skill",
    "skill_modifier",
    "knowledge",
    "knowledge_modifier",
)


def _with_modifiers(queryset, modifiers):
    """One row per (character row, modifier); ``modifiers`` is the path from
    the character row to its object's modifiers. Rows without a modifier have
    ``m_id`` None."""
    return queryset.annotate(
        **{f"m_{name}": F(f"{modifiers}__{name}") for name in MODIFIER_COLUMNS}
    )


class ModifierLedger:
    """Every modifier that reaches a character, filed by what it modifies.

    One query per source model (templates, riot gear, quirks, body
    modifications), joined from the character's own rows, so each modifier
    knows the row it came from. It counts what ``for_character`` counts: every
    template and riot gear row (see ``riot_gear_that_counts``),
    every quirk, and each body modification once while one of its rows is
    active.
    """

    def __init__(self, character):
        self.aspects = defaultdict(list)
        self.attributes = defaultdict(list)
        self.skills = defaultdict(list)
        # Knowledge id -> its entries, in the order the templates bring them.
        self.knowledge = defaultdict(list)
        self._knowledge_totals = None
        for entry, row in self._modifier_rows(character):
            self._file(self.aspects, row.m_aspect, entry, row.m_aspect_modifier)
            self._file(
                self.attributes, row.m_attribute, entry, row.m_attribute_modifier
            )
            self._file(self.skills, row.m_skill, entry, row.m_skill_modifier)
            if entry.kind in KNOWLEDGE_KINDS:
                self._file(
                    self.knowledge, row.m_knowledge, entry, row.m_knowledge_modifier
                )

    @staticmethod
    def _file(table, key, entry, amount):
        if key is not None:
            table[key].append(replace(entry, amount=amount or 0))

    @staticmethod
    def _modifier_rows(character):
        """``(entry without amount, row)`` per modifier that reaches ``character``."""
        owners = {}

        def entry(kind, owner, label, note=""):
            key = (owner._meta.label, owner.pk)
            owner = owners.setdefault(key, owner)
            return BreakdownEntry(kind, label, 0, source=owner, note=note)

        templates = _with_modifiers(
            character.charactertemplate_set.select_related("template"),
            "template__templatemodifier",
        ).annotate(m_lineage_template=F("character__lineage__template"))
        for row in templates:
            if row.m_id is not None:
                kind = (
                    LINEAGE_TEMPLATE
                    if row.template_id == row.m_lineage_template
                    else TEMPLATE
                )
                yield entry(kind, row, row.template.name), row

        riot_gear = riot_gear_that_counts(
            character.characterriotgear_set.select_related("riot_gear")
        )
        for row in _with_modifiers(riot_gear, "riot_gear__riotgearmodifier"):
            if row.m_id is not None:
                note = "" if row.is_equipped else _("not equipped")
                yield entry(RIOT_GEAR, row, row.riot_gear.name, note), row

        quirks = _with_modifiers(
            character.characterquirk_set.select_related("quirk"),
            "quirk__quirkmodifier",
        )
        for row in quirks:
            if row.m_id is not None:
                yield entry(QUIRK, row, row.quirk.name), row

        # Two active rows of one body modification count its modifiers once.
        seen = set()
        body_modifications = _with_modifiers(
            character.characterbodymodification_set.filter(
                is_active=True
            ).select_related("body_modification"),
            "body_modification__bodymodificationmodifier",
        )
        for row in body_modifications:
            if row.m_id is not None and row.m_id not in seen:
                seen.add(row.m_id)
                label = row.body_modification.name
                yield entry(BODY_MODIFICATION, row, label), row

    def aspect_entries(self, aspect):
        return list(self.aspects.get(aspect, ()))

    def aspect_total(self, aspect):
        return sum(entry.amount for entry in self.aspects.get(aspect, ()))

    def attribute_entries(self, attribute_id):
        return list(self.attributes.get(attribute_id, ()))

    def attribute_total(self, attribute_id):
        return sum(entry.amount for entry in self.attributes.get(attribute_id, ()))

    def skill_entries(self, skill_id):
        return list(self.skills.get(skill_id, ()))

    def skill_totals(self):
        """``{skill id: modifier sum}``; a skill without modifiers gives 0."""
        totals = Counter()
        for skill_id, entries in self.skills.items():
            totals[skill_id] += sum(entry.amount for entry in entries)
        return totals

    def knowledge_entries(self, knowledge):
        return list(self.knowledge.get(knowledge.pk, ()))

    def knowledge_totals(self):
        """``{Knowledge: modifier sum}`` of every knowledge a template gives;
        the knowledge (with its skill) is loaded on the first call."""
        if self._knowledge_totals is None:
            objects = (
                Knowledge.objects.select_related("skill").in_bulk(list(self.knowledge))
                if self.knowledge
                else {}
            )
            self._knowledge_totals = {
                objects[pk]: sum(entry.amount for entry in entries)
                for pk, entries in self.knowledge.items()
            }
        return self._knowledge_totals


def attribute_term(character_attribute):
    """An attribute's value as one term of another value."""
    return BreakdownEntry(
        ATTRIBUTE,
        character_attribute.attribute.name,
        character_attribute.value,
        source=character_attribute,
    )


class CharacterBreakdownMixin:
    """The breakdown of every modified value of a ``Character``.

    The sheet's properties (``max_health``, ``evasion``, ...) return these
    breakdowns' totals. Each method costs the ledger (loaded once per
    character object, see ``modifier_ledger``) plus the rows it names.
    """

    def modifier_ledger(self):
        ledger = self.__dict__.get("_modifier_ledger")
        if ledger is None:
            ledger = self._modifier_ledger = ModifierLedger(self)
        return ledger

    def _lineage_entry(self, field):
        return BreakdownEntry(LINEAGE, self.lineage.name, getattr(self.lineage, field))

    def _aspect_breakdown(self, aspect, *extra):
        """The lineage's ``base_*`` field of the same name, the modifiers of
        ``aspect`` and the ``extra`` entries."""
        entries = [self._lineage_entry(aspect)]
        entries += self.modifier_ledger().aspect_entries(aspect)
        entries += extra
        return Breakdown.from_entries(entries)

    def _attribute_terms(self, *identifiers):
        """The values of the attributes, one entry each; a missing attribute
        raises ``CharacterAttribute.DoesNotExist`` as ``get_attribute_value``
        does (templates render it as empty)."""
        rows = self.characterattribute_set.select_related("attribute")
        return [
            attribute_term(rows.get(attribute__identifier=identifier))
            for identifier in identifiers
        ]

    def max_health_breakdown(self):
        return self._aspect_breakdown("base_max_health")

    def base_protection_breakdown(self):
        return self._aspect_breakdown("base_protection")

    def actions_breakdown(self):
        return self._aspect_breakdown("base_actions")

    def minimum_roll_breakdown(self):
        return self._aspect_breakdown("base_minimum_roll")

    def rest_minimum_roll_breakdown(self):
        """The minimum roll plus the rest minimum roll modifiers."""
        return self._aspect_breakdown(
            "base_minimum_roll",
            *self.modifier_ledger().aspect_entries("base_rest_minimum_roll"),
        )

    def bonus_dice_breakdown(self):
        return self._aspect_breakdown("base_bonus_dice")

    def destiny_dice_breakdown(self):
        return self._aspect_breakdown("base_destiny_dice")

    def rerolls_breakdown(self):
        return self._aspect_breakdown("base_rerolls")

    def max_stress_breakdown(self):
        return self._aspect_breakdown("base_max_stress")

    def max_arcana_breakdown(self):
        return self._aspect_breakdown("base_max_arcana")

    def spell_points_breakdown(self):
        return self._aspect_breakdown("base_spell_points")

    def languages_breakdown(self):
        return self._aspect_breakdown(
            "base_languages", *self._attribute_terms("education", "logic")
        )

    def contacts_breakdown(self):
        return self._aspect_breakdown(
            "base_contacts", *self._attribute_terms("charm", "attractiveness")
        )

    def base_stress_breakdown(self):
        """The base stress gained in play (stored on the sheet) and its
        modifiers. ``Lineage.base_base_stress`` has never counted."""
        entries = [BreakdownEntry(MANUAL, gettext("Gained in play"), self.base_stress)]
        entries += self.modifier_ledger().aspect_entries("base_base_stress")
        return Breakdown.from_entries(entries)

    def _equipped_riot_gear(self):
        return self.characterriotgear_set.filter(is_equipped=True).select_related(
            "riot_gear"
        )

    def encumbrance_entries(self):
        """Each equipped riot gear's encumbrance, as negative amounts."""
        return [
            BreakdownEntry(
                ENCUMBRANCE,
                row.riot_gear.name,
                -row.riot_gear.encumbrance,
                source=row,
            )
            for row in self._equipped_riot_gear()
        ]

    def evasion_breakdown(self):
        """Half of deftness plus quickness (rounded up), the lineage's evasion,
        the modifiers and the encumbrance of the equipped riot gear."""
        deftness = self.get_attribute_value("deftness")
        quickness = self.get_attribute_value("quickness")
        half = BreakdownEntry(
            ATTRIBUTE,
            gettext("Deftness and quickness"),
            int(math.ceil((deftness + quickness) / 2)),
            note=pgettext_lazy("evasion", "half, rounded up"),
        )
        return self._aspect_breakdown("base_evasion", half, *self.encumbrance_entries())

    def _body_modification_rows(self, **filters):
        return self.characterbodymodification_set.filter(**filters).select_related(
            "body_modification"
        )

    def _body_modification_entry(self, row, amount):
        return BreakdownEntry(
            BODY_MODIFICATION, row.body_modification.name, amount, source=row
        )

    def bio_strain_breakdown(self):
        """Every body modification's bio strain, active or not."""
        rows = self._body_modification_rows(body_modification__bio_strain__isnull=False)
        return self._aspect_breakdown(
            "base_bio_strain",
            *(
                self._body_modification_entry(row, row.body_modification.bio_strain)
                for row in rows
            ),
        )

    def energy_produced_breakdown(self):
        """The lineage's energy, its modifiers and the active body
        modifications that feed energy (a negative consumption)."""
        rows = self._body_modification_rows(
            is_active=True, body_modification__energy_consumption_ma__lt=0
        )
        return self._aspect_breakdown(
            "base_energy",
            *(
                self._body_modification_entry(
                    row, -row.body_modification.energy_consumption_ma
                )
                for row in rows
            ),
        )

    def energy_consumed_breakdown(self):
        """The active body modifications that consume energy (in mA)."""
        rows = self._body_modification_rows(
            is_active=True, body_modification__energy_consumption_ma__gt=0
        )
        return Breakdown.from_entries(
            [
                self._body_modification_entry(
                    row, row.body_modification.energy_consumption_ma
                )
                for row in rows
            ]
        )

    def sockets_breakdown(self, location_identifier):
        """The free sockets at a location: the lineage's, its modifiers, minus
        the sockets the body modifications there take."""
        rows = self._body_modification_rows(
            socket_location__identifier=location_identifier
        )
        return self._aspect_breakdown(
            f"base_sockets_{location_identifier}",
            *(self._body_modification_entry(row, -row.socket_amount) for row in rows),
        )

    def knowledge_breakdown(self, knowledge):
        """The knowledge modifiers of the templates plus the value of the
        knowledge's skill, when it has one and the character has that skill."""
        entries = self.modifier_ledger().knowledge_entries(knowledge)
        if knowledge.skill_id is not None:
            skill = (
                self.characterskill_set.select_related("skill")
                .filter(skill_id=knowledge.skill_id)
                .first()
            )
            if skill is not None:
                entries.append(
                    BreakdownEntry(SKILL, skill.skill.name, skill.value, source=skill)
                )
        return Breakdown.from_entries(entries)
