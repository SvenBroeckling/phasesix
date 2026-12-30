"""The approved values of an original that differ from the character it is copied from.

They come from a JSON file, ``{"note": …, "persons": [person, …]}``. A person names
its ``wiki_page`` and ``source_npc`` by their document paths, and what the original
has in the end, as whole lists: what the character has besides goes, what it lacks
is added. A list the person leaves out stays as the character has it. Objects are
``{"id": 211, "name": "Zauberer"}``, and both must fit together.

``expected`` and ``templates_cost`` change nothing. They say what the finished sheet
shows, and the original is only made if it shows exactly that. ``own_names`` lists the
names the character gave its spells and vehicles that may be read. Any other one
refuses the copy.
"""

import json
from collections import Counter

from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.armory.models import Item, RiotGear, Weapon
from apps.characters.models import Pronoun
from apps.characters.originals import COPIED_ROWS, readable_facts
from apps.homebrew.models import exclude_homebrew
from apps.magic.models import BaseSpell
from apps.pantheon.models import Entity
from apps.rules.models import (
    Attribute,
    Extension,
    Skill,
    Template,
    filter_for_extensions,
)
from apps.worlds.models import Language

#: Of the plot or the wiki page: what the character is, so the file can't change it.
CHECKED = {"lineage", "variant", "epoch"}
#: List -> (model, folder of its documents, further keys of an entry).
LISTS = {
    "extensions": (Extension, None, set()),
    "templates": (Template, "templates", {"category", "cost"}),
    "languages": (Language, None, set()),
    "spells": (BaseSpell, "spells", set()),
    "weapons": (Weapon, "weapons", {"quantity"}),
    "armor": (RiotGear, "riot-gear", {"quantity", "equipped"}),
    "items": (Item, "items", {"quantity"}),
}
REQUIRED = {"wiki_page", "source_npc", "templates_cost", "expected"}
KEYS = (
    REQUIRED
    | CHECKED
    | LISTS.keys()
    | {"pronoun", "size", "weight", "deity", "own_names"}
)
EXPECTED = {"attributes", "skills", "knowledge", "aspect_bonuses"}
#: Fields that follow from the page and the other values.
DERIVED_FIELDS = {"slug", "name", "wiki_page", "health", "arcana"}
#: Key of the file -> what it covers: fields and the sets of rows.
COVERS = {
    "lineage": "lineage",
    "pronoun": "pronoun",
    "size": "size",
    "weight": "weight",
    "deity": "entity",
    "extensions": "extensions",
    "templates": "charactertemplate_set",
    "languages": "characterlanguage_set",
    "spells": "characterspell_set",
    "weapons": "characterweapon_set",
    "armor": "characterriotgear_set",
    "items": "characteritem_set",
}
#: What is fitted to the rows of a character: (rows, path, label).
PARTS = (
    ("characterspell_set", "characterspelltemplate", "spell templates"),
    ("characterweapon_set", "modifications", "weapon modifications"),
    ("charactervehicle_set", "charactervehiclemachinery", "vehicle machinery"),
)


def _names(obj):
    """What the file may call ``obj``: its German or its English name."""
    if isinstance(obj, Pronoun):
        return {
            f"{obj.nominative_de}/{obj.dative_de}",
            f"{obj.nominative_en}/{obj.dative_en}",
        }
    return {name for name in (obj.name_de, obj.name_en) if name}


def _check_keys(content, where, known, required=()):
    if not isinstance(content, dict):
        raise ValidationError(f"{where}: expected an object.")
    if unknown := sorted(content.keys() - known):
        raise ValidationError(f"{where}: {', '.join(unknown)} is unknown.")
    if missing := sorted(set(required) - content.keys()):
        raise ValidationError(f"{where}: {', '.join(missing)} is missing.")


def _check_integer(value, where, least=None):
    if type(value) is not int or (least is not None and value < least):
        kind = "an integer" if least is None else f"an integer from {least}"
        raise ValidationError(f"{where}: {value!r} is not {kind}.")


def _check_text(value, where):
    if not isinstance(value, str):
        raise ValidationError(f"{where}: {value!r} is not a text.")


def _check_entry(entry, where, folder=None, further=frozenset()):
    known = {"id", "name", *further} | ({"path"} if folder else set())
    _check_keys(entry, where, known, {"id", "name"})
    _check_integer(entry["id"], f"{where}, id", 1)
    for key in ("name", "category"):
        _check_text(entry.get(key, ""), f"{where}, {key}")
    if "path" in entry and entry["path"] != f"/{folder}/{entry['id']}.md":
        raise ValidationError(f"{where}: {entry['path']} is not the id {entry['id']}.")
    if "quantity" in entry:
        _check_integer(entry["quantity"], f"{where}, quantity", 1)
    if type(entry.get("equipped", True)) is not bool:
        raise ValidationError(f"{where}, equipped: expected true or false.")


def _find(queryset, entry, where, reason="exists"):
    """The object ``entry`` names in ``queryset``."""
    obj = queryset.filter(pk=entry["id"]).first()
    if obj is None:
        raise ValidationError(
            f"{where}: no such object {reason}: {entry['name']} ({entry['id']})."
        )
    if entry["name"] not in _names(obj):
        raise ValidationError(f"{where}: {entry['id']} is {obj}, not {entry['name']}.")
    return obj


def _no_double_keys(pairs):
    content = dict(pairs)
    if len(content) != len(pairs):
        double = next(k for k, n in Counter(k for k, _v in pairs).items() if n > 1)
        raise ValidationError(f"{double} is in the file twice in one place.")
    return content


def read_values(path, page, source):
    """The ``OriginalValues`` the file at ``path`` has for ``page`` and ``source``.
    Raises ``ValidationError`` if it has none, or if anything in it is unknown."""
    with open(path, encoding="utf-8") as file:
        content = json.load(file, object_pairs_hook=_no_double_keys)
    _check_keys(content, "The file", {"note", "persons"}, {"persons"})
    if not isinstance(content["persons"], list):
        raise ValidationError("persons: expected a list.")
    for person in content["persons"]:
        _check_keys(person, "A person", KEYS, REQUIRED)
    wiki_page = f"/worlds/{page.world.slug}/wiki/{page.slug}.md"
    persons = [p for p in content["persons"] if p["wiki_page"] == wiki_page]
    if len(persons) != 1:
        found = "several persons" if persons else "no person"
        raise ValidationError(f"The file has {found} for {wiki_page}.")
    if persons[0]["source_npc"] != f"/characters/{source.slug}.md":
        raise ValidationError(
            f"The file copies {persons[0]['source_npc']} for this page, not {source}."
        )
    return OriginalValues(persons[0])


class OriginalValues:
    """One person of the file. ``apply`` and ``check`` need the caller's transaction:
    they raise ``ValidationError`` halfway."""

    def __init__(self, person):
        self.person = person
        for name, (_model, folder, further) in LISTS.items():
            entries = person.get(name, [])
            if not isinstance(entries, list):
                raise ValidationError(f"{name}: expected a list.")
            for entry in entries:
                _check_entry(entry, name, folder, further)
            ids = Counter(entry["id"] for entry in entries)
            if double := [str(pk) for pk, count in ids.items() if count > 1]:
                raise ValidationError(f"{name}: {', '.join(double)} is there twice.")
        for name in ("lineage", "variant"):
            _check_text(person.get(name, ""), name)
        if not isinstance(person.get("own_names", []), list):
            raise ValidationError("own_names: expected a list.")
        for own_name in person.get("own_names", []):
            _check_text(own_name, "own_names")
        for name in ("epoch", "pronoun"):
            if name in person:
                _check_entry(person[name], name)
        for name in ("size", "weight"):
            if person.get(name) is not None:
                _check_integer(person[name], name, 1)
        _check_integer(person["templates_cost"], "templates_cost")
        _check_keys(person["expected"], "expected", EXPECTED, EXPECTED)
        for name, values in person["expected"].items():
            _check_keys(values, name, values)
            for key, value in values.items():
                _check_integer(value, f"{name}, {key}")

    @property
    def names_entity(self):
        return "deity" in self.person

    def entity(self):
        """The entity the file names, or None for none (``names_entity``)."""
        entry = self.person["deity"]
        if entry is None:
            return None
        _check_entry(entry, "deity")
        return _find(Entity.objects.all(), entry, "deity")

    def extensions_of(self, source):
        """The extensions of the original: those of ``source`` and the further ones
        of the file, which are no worlds and epochs."""
        further = Extension.objects.selectable(Extension.TYPE_EXTENSION)
        ids = {
            _find(further, entry, "extensions", "can be added").pk
            for entry in self.person.get("extensions", [])
        }
        ids.update(source.extensions.values_list("pk", flat=True))
        return Extension.objects.filter(pk__in=ids)

    def apply(self, original):
        """Give ``original``, a fresh copy, the values of the file."""
        self._check_identity(original)
        original.extensions.set(self.extensions_of(original))
        original.__dict__.pop("extension_enabled", None)
        if "pronoun" in self.person:
            entry = self.person["pronoun"]
            original.pronoun = _find(Pronoun.objects.all(), entry, "pronoun")
        for name in ("size", "weight"):
            if name in self.person:
                setattr(original, name, self.person[name])
        original.save()
        # The templates first: they unlock the origins of the spells.
        for name in ("templates", "languages", "spells", "weapons", "armor", "items"):
            if name in self.person:
                getattr(self, f"_apply_{name}")(original, self._objects(name, original))
        self._check_own_names(original)
        original.clear_aspect_modifiers_cache()

    def _check_own_names(self, original):
        own_names = {
            row.custom_name
            for row in original.characterspell_set.select_related("spell")
            if row.custom_name and row.custom_name != row.spell.name
        } | {
            row.name
            for row in original.charactervehicle_set.select_related("vehicle")
            if row.name and row.name != row.vehicle.name
        }
        named = set(self.person.get("own_names", []))
        if secret := sorted(own_names - named):
            raise ValidationError(
                "The character gave its spells or vehicles names that the file doesn't "
                f"list in own_names: {', '.join(secret)}."
            )
        if unknown := sorted(named - own_names):
            raise ValidationError(f"own_names: nothing is called {', '.join(unknown)}.")

    def not_compared(self, original):
        """The labels of what readers of ``original`` find out and the file doesn't
        cover: nobody has compared it with anything approved."""
        covered = DERIVED_FIELDS | {
            covers for key, covers in COVERS.items() if key in self.person
        }
        covered |= {"characterattribute_set", "characterskill_set"}
        if original.reputation == original.reputation_spent:
            covered.add("reputation")
        labels = [
            fact.label for fact in readable_facts(original) if fact.key not in covered
        ]
        # The entries of the lists above can't name these.
        for rows, path, label in PARTS:
            if getattr(original, rows).filter(**{f"{path}__isnull": False}).exists():
                labels.append(label)
        return labels

    def _check_identity(self, original):
        problems = []
        for name in ("lineage", "variant"):
            obj = getattr(original, name)
            if name in self.person and (
                obj is None or self.person[name] not in _names(obj)
            ):
                problems.append(f"{name}: the character has {obj}.")
        if "epoch" in self.person:
            epochs = original.extensions.filter(type=Extension.TYPE_EPOCH)
            _find(epochs, self.person["epoch"], "epoch", "is one of the character's")
        if problems:
            raise ValidationError(problems)

    def _objects(self, name, original):
        """``[(object, entry), …]`` of a list, only canon in the extensions. What the
        copied character has already may be from outside, but not more of it."""
        queryset = exclude_homebrew(LISTS[name][0].objects.all())
        in_scope = filter_for_extensions(queryset, original.extensions)
        rows = getattr(original, COVERS[name])
        field = COPIED_ROWS[COVERS[name]]
        present = Counter()
        for row in rows.all():
            present[getattr(row, f"{field}_id")] += getattr(row, "quantity", 1)
        queryset = queryset.filter(Q(pk__in=in_scope.values("pk")) | Q(pk__in=present))
        reason = "is canon in the original's extensions"
        objects = [
            (_find(queryset, entry, name, reason), entry) for entry in self.person[name]
        ]
        inside = set(in_scope.values_list("pk", flat=True))
        for obj, entry in objects:
            if obj.pk not in inside and entry.get("quantity", 1) > present[obj.pk]:
                raise ValidationError(
                    f"{name}: {obj} is outside the original's extensions, so there "
                    f"can't be more than the character has ({present[obj.pk]})."
                )
        return objects

    def _apply_templates(self, original, wanted):
        wanted = {template: entry for template, entry in wanted}
        for template, entry in wanted.items():
            if entry.get("cost", template.cost) != template.cost:
                raise ValidationError(
                    f"templates: {template} costs {template.cost}, not {entry['cost']}."
                )
            if entry.get("category", template.category.name_de) not in _names(
                template.category
            ):
                raise ValidationError(
                    f"templates: {template} is in {template.category}, not in "
                    f"{entry['category']}."
                )
        present = Counter(
            row.template
            for row in original.charactertemplate_set.select_related("template")
            if not row.is_variant
        )
        for template, count in present.items():
            # Of several copies one stays, so all go first.
            if template not in wanted or count > 1:
                original.remove_template(template)
        added = wanted.keys() - present.keys()
        # What the sheet's picker offers (``TemplateObject``).
        offered = Template.objects.choosable_for(original).filter(
            pk__in=[template.pk for template in added],
            category__allow_for_reputation=True,
        )
        if refused := added - set(offered):
            names = ", ".join(sorted(map(str, refused)))
            raise ValidationError(f"templates: {names} can't be added to a character.")
        for template in wanted:
            original.add_template(template)

    def _apply_languages(self, original, wanted):
        rows = original.characterlanguage_set
        rows.exclude(language__in=[language for language, _entry in wanted]).delete()
        for language, _entry in wanted:
            rows.get_or_create(language=language)

    def _apply_spells(self, original, wanted):
        rows = original.characterspell_set
        rows.exclude(spell__in=[spell for spell, _entry in wanted]).delete()
        present = set(rows.values_list("spell_id", flat=True))
        origins = set(original.unlocked_spell_origins.values_list("pk", flat=True))
        for spell, _entry in wanted:
            if spell.pk in present:
                continue
            if spell.origin_id not in origins:
                raise ValidationError(
                    f"spells: no template unlocks the origin of {spell}."
                )
            rows.create(spell=spell)
            if original.spell_points_available < 0:
                raise ValidationError(f"spells: not enough spell points for {spell}.")

    def _apply_weapons(self, original, wanted):
        self._apply_rows(original.characterweapon_set, "weapon", wanted)

    def _apply_armor(self, original, wanted):
        rows = original.characterriotgear_set
        self._apply_rows(rows, "riot_gear", wanted)
        for riot_gear, entry in wanted:
            if "equipped" in entry:
                rows.filter(riot_gear=riot_gear).update(is_equipped=entry["equipped"])

    def _apply_rows(self, rows, field, wanted):
        """One row per piece: the first ones stay, with what is fitted to them."""
        rows.exclude(**{f"{field}__in": [obj for obj, _entry in wanted]}).delete()
        for obj, entry in wanted:
            quantity = entry.get("quantity", 1)
            present = list(rows.filter(**{field: obj}).order_by("pk"))
            for row in present[quantity:]:
                row.delete()
            for _missing in range(quantity - len(present)):
                rows.create(**{field: obj})

    def _apply_items(self, original, wanted):
        rows = original.characteritem_set
        rows.exclude(item__in=[item for item, _entry in wanted]).delete()
        for item, entry in wanted:
            quantity = entry.get("quantity", 1)
            present = list(rows.filter(item=item).order_by("pk"))
            if not present:
                rows.create(item=item, quantity=quantity)
            elif sum(row.quantity for row in present) != quantity:
                for row in present[1:]:
                    row.delete()
                present[0].quantity = quantity
                present[0].save(update_fields=["quantity"])

    def check(self, original):
        """Raise ``ValidationError`` naming everything in which the finished
        ``original`` differs from what the file expects."""
        attributes = {
            row.attribute: row
            for row in original.characterattribute_set.select_related("attribute")
        }
        skills = {
            row.skill: row
            for row in original.characterskill_set.select_related("skill")
        }
        for model, rows in ((Attribute, attributes), (Skill, skills)):
            if missing := set(model.objects.all()) - rows.keys():
                names = ", ".join(sorted(map(str, missing)))
                raise ValidationError(f"The character has no value for {names}.")
        actual = {
            "attributes": {obj: row.value for obj, row in attributes.items()},
            "skills": {obj: row.value for obj, row in skills.items()},
            "knowledge": original.knowledge_dict(),
        }
        problems = []
        expected = self.person["expected"]
        for name, values in actual.items():
            problems += self._differences(name, expected[name], values)
        ledger = original.modifier_ledger()
        bonuses = expected["aspect_bonuses"]
        for aspect in sorted(ledger.aspects.keys() | bonuses.keys()):
            total, wanted = ledger.aspect_total(aspect), bonuses.get(aspect, 0)
            if total != wanted:
                problems.append(f"{aspect}: {total}, expected {wanted}")
        cost = original.reputation_spent
        if cost != self.person["templates_cost"]:
            problems.append(
                f"templates_cost: {cost}, expected {self.person['templates_cost']}"
            )
        if problems:
            raise ValidationError(
                ["The original would differ from the expected values:", *problems]
            )

    @staticmethod
    def _differences(name, expected, actual):
        """``actual`` is ``{object: value}``. Knowledge only counts if there is any,
        but every attribute and skill has to be expected."""
        expected = dict(expected)
        problems = []
        for obj, value in actual.items():
            key = next((key for key in expected if key in _names(obj)), None)
            wanted = expected.pop(key, 0 if name == "knowledge" else None)
            if value != wanted:
                wanted = "nothing about it" if wanted is None else wanted
                problems.append(f"{obj}: {value}, expected {wanted}")
        for key, wanted in expected.items():
            if name != "knowledge" or wanted != 0:
                problems.append(f"{key}: not there, expected {wanted}")
        return sorted(problems)
