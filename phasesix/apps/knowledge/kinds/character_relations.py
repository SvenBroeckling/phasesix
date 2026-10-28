"""Relation documents: what a character has, such as its templates or weapons.

A relation is one of the character's through models (``CharacterTemplate``,
``CharacterWeapon``, ...), shown as three documents below
``/characters/<slug>/<name>/``:

    index.md       the character's rows; ``write`` adds a row from
                   ``{"id": <catalog id>, **create_fields}``
    <id>.md        one row (``id`` is the through model's pk); ``write`` takes
                   the relation's ``fields``, ``delete`` removes the row
    available.md   read-only list of what may be added, with the catalog ids

Their route names are ``character-<name>``, ``character-<name>-row`` (with
``id``) and ``character-<name>-available``, all with ``character=<slug>``.

Adding a relation is a small declarative class: subclass :class:`Relation`,
or :class:`SheetObjectRelation` when the sheet's object modal
(``apps.characters.character_objects``) already lists and adds the objects,
set the attributes, override the hooks whose default does not fit, and put
``relation_patterns(MyRelation, ...)`` into a kind module's ``patterns``
(registered in ``paths.py``). That also links the relation in the
``CharacterDoc`` frontmatter, so ``data.py`` needs no change.

Attributes:

    name           URL segment, plural kebab-case ("status-effects")
    title          heading of the list ("Status effects")
    singular       for messages and the row type ``character-<singular>``
    model          the through model, with a ``character`` FK
    catalog_field  the through model's FK to the catalog object
    fields         ``{name: hint}`` of writable row fields (``assign``)
    create_fields  ``{name: hint}`` accepted next to ``id`` when adding

Hooks; each gets the character, the documents have already checked
``may_edit`` and looked the catalog object up in ``catalog()``:

    catalog(character)             addable objects, scoped exactly like the
                                   sheet (extensions, world, homebrew)
    add(character, obj, fields)    create the row with the sheet's model
                                   logic; returns the row
    update(character, row, fields) default: ``assign`` the row fields, save
    remove(character, row)         default: ``row.delete()``
    rows(character)                default: the model's rows of the character
    is_owned(character, pk)        catalog ids the character may not add again
    section(obj), describe_catalog(obj), describe_row(row), row_values(row),
    row_body(row), budget(character)   presentation

Hooks raise a ``ValidationError`` for anything the LLM can fix, naming the
valid choice. Never write computed counters (health, arcana, ...) here.
"""

from types import SimpleNamespace

from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404
from django.urls import path

from apps.homebrew.models import exclude_homebrew
from apps.knowledge.docs import Doc, Entry, assign, document, index, link
from apps.knowledge.kinds.data import readable_character
from apps.rules.models import filter_for_extensions

RELATIONS = []


def catalog_object(queryset, value, name, source):
    """The object with pk ``value`` in ``queryset``.

    Anything else raises a ``ValidationError`` pointing at ``source``, the
    path or list of the valid ids.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{name}: expected an integer id from {source}")
    obj = queryset.filter(pk=value).first()
    if obj is None:
        raise ValidationError(f"{name}: no id {value}; use an id from {source}")
    return obj


class Relation:
    name = None
    title = None
    singular = None
    model = None
    catalog_field = None
    fields = {}
    create_fields = {}

    def rows(self, character):
        return self.model.objects.filter(character=character).select_related(
            self.catalog_field
        )

    def catalog(self, character):
        raise NotImplementedError

    def is_owned(self, character, pk):
        return False

    def add(self, character, obj, fields):
        raise NotImplementedError

    def update(self, character, row, fields):
        assign(row, fields, tuple(self.fields))
        row.save()

    def remove(self, character, row):
        row.delete()

    def section(self, obj):
        """The heading ``obj`` is listed under in ``available.md``."""
        return "Available"

    def describe_catalog(self, obj):
        return None

    def describe_row(self, row):
        return self.describe_catalog(self.catalog_object(row))

    def row_values(self, row):
        """Extra read-only frontmatter values of a row."""
        return {}

    def row_body(self, row):
        return ""

    def budget(self, character):
        """A sentence on what the character can still spend, or ``None``."""
        return None

    def catalog_object(self, row):
        return getattr(row, self.catalog_field)

    # Paths

    def link(self, character, suffix="", **kwargs):
        return link(
            f"character-{self.name}{suffix}", character=character.slug, **kwargs
        )

    def index_link(self, character):
        return self.link(character)

    def row_link(self, row):
        return self.link(row.character, "-row", id=row.pk)

    def available_link(self, character):
        return self.link(character, "-available")


class SheetObjectRelation(Relation):
    """A relation the sheet's object modal adds, via ``character_object``.

    ``character_object`` is the ``CharacterObject`` subclass of
    ``apps.characters.character_objects``; its categories, extension scope,
    campaign homebrew, owned ids and ``add`` are reused as they are.
    ``add_refused`` is the message for a ``ValueError`` from its ``add``
    (e.g. not enough reputation).
    """

    character_object = None
    add_refused = "The sheet does not allow adding this."

    def sheet_object(self, character):
        request = SimpleNamespace(world=None, POST={})
        return self.character_object(
            request, character, campaign=character.pc_or_npc_campaign
        )

    def catalog(self, character):
        sheet = self.sheet_object(character)
        extensions = sheet.get_extension_qs()
        ids = set()
        for category in sheet.get_category_qs():
            items = filter_for_extensions(category.child_item_qs(), extensions)
            ids.update(exclude_homebrew(items).values_list("pk", flat=True))
        ids.update(sheet.get_homebrew_qs().values_list("pk", flat=True))
        ids -= sheet.owned_ids or set()
        return sheet.child_model.objects.filter(pk__in=ids)

    def is_owned(self, character, pk):
        return self.sheet_object(character).is_owned(pk)

    def add(self, character, obj, fields):
        try:
            self.sheet_object(character).add(obj.pk)
        except ValueError:
            raise ValidationError(self.add_refused.format(obj=obj)) from None
        return self.rows(character).filter(**{self.catalog_field: obj}).latest("pk")


def editable_character(user, slug, action):
    character = readable_character(user, slug)
    if not character.may_edit(user):
        raise PermissionDenied(f"You may not {action} this character.")
    return character


def _fields_hint(fields):
    return "; ".join(f"`{name}`: {hint}" for name, hint in fields.items())


class RelationIndex(Doc):
    """The character's rows of ``relation``; ``write`` adds one."""

    def read(self):
        relation = self.relation
        character = readable_character(self.user, self.character)
        entries = [
            Entry(
                relation.row_link(row),
                str(relation.catalog_object(row)),
                relation.describe_row(row),
            )
            for row in relation.rows(character)
        ]
        intro = f"{relation.title} of [{character.name}]({link('character', slug=character.slug)})."
        if character.may_edit(self.user):
            create = {
                "id": f"the id of a {relation.singular} from "
                f"{relation.available_link(character)}",
                **relation.create_fields,
            }
            intro += (
                f" Write {_fields_hint(create)} to add a {relation.singular}; "
                f"delete a row's document to remove it."
            )
        return index(
            f"{relation.title}: {character.name}",
            {relation.title: entries},
            intro=intro,
        )

    def write(self, fields):
        relation = self.relation
        character = editable_character(self.user, self.character, "change")
        allowed = ("id", *relation.create_fields)
        unknown = sorted(set(fields) - set(allowed))
        if unknown:
            raise ValidationError(
                f"unknown field '{unknown[0]}'; writable: {', '.join(allowed)}"
            )
        if "id" not in fields:
            raise ValidationError(
                f"id: required, use an id from {relation.available_link(character)}"
            )
        fields = dict(fields)
        pk = fields.pop("id")
        if relation.is_owned(character, pk):
            raise ValidationError(
                f"{character.name} already has this {relation.singular}."
            )
        obj = catalog_object(
            relation.catalog(character), pk, "id", relation.available_link(character)
        )
        row = relation.add(character, obj, fields)
        return relation.row_link(row)


class RelationRow(Doc):
    """One row of ``relation``; ``write`` changes its fields, ``delete`` removes it."""

    def get_row(self, character):
        return get_object_or_404(self.relation.rows(character), pk=self.id)

    def read(self):
        relation = self.relation
        character = readable_character(self.user, self.character)
        row = self.get_row(character)
        obj = relation.catalog_object(row)
        editable = character.may_edit(self.user)
        return document(
            f"character-{relation.singular}",
            str(obj),
            relation.row_body(row),
            description=relation.describe_row(row),
            resource=character.get_absolute_url(),
            editable=editable,
            fields=relation.fields if editable else {},
            character=link("character", slug=character.slug),
            list=relation.index_link(character),
            catalog_id=obj.pk,
            **relation.row_values(row),
        )

    def write(self, fields):
        relation = self.relation
        character = editable_character(self.user, self.character, "change")
        row = self.get_row(character)
        if not relation.fields:
            raise ValidationError(
                f"A {relation.singular} has no writable fields; delete this "
                f"document to remove it."
            )
        relation.update(character, row, fields)
        return relation.row_link(row)

    def delete(self):
        relation = self.relation
        character = editable_character(self.user, self.character, "change")
        relation.remove(character, self.get_row(character))


class RelationAvailable(Doc):
    """What ``relation`` may add to the character, with the ids ``write`` takes."""

    def read(self):
        relation = self.relation
        character = readable_character(self.user, self.character)
        sections = {}
        for obj in relation.catalog(character):
            description = f"id {obj.pk}"
            if details := relation.describe_catalog(obj):
                description += f"; {details}"
            sections.setdefault(relation.section(obj), []).append(
                Entry(None, str(obj), description)
            )
        intro = (
            f"What may be added to the {relation.title.lower()} of "
            f"[{character.name}]({relation.index_link(character)}): write "
            f'{{"id": <id>}} to that list.'
        )
        if budget := relation.budget(character):
            intro += f" {budget}"
        return index(
            f"Available {relation.title.lower()}: {character.name}",
            sections or {relation.title: []},
            intro=intro,
        )


def relation_patterns(*relations):
    """The three paths of each relation class, which also registers them."""
    patterns = []
    for relation_class in relations:
        relation = relation_class()
        RELATIONS.append(relation)
        base = f"characters/<slug:character>/{relation.name}"
        name = f"character-{relation.name}"
        kwargs = {"relation": relation}
        patterns += [
            path(f"{base}/index.md", RelationIndex, kwargs, name=name),
            path(
                f"{base}/available.md",
                RelationAvailable,
                kwargs,
                name=f"{name}-available",
            ),
            path(f"{base}/<int:id>.md", RelationRow, kwargs, name=f"{name}-row"),
        ]
    return patterns


def relation_links(character):
    """``CharacterDoc`` frontmatter: ``{name: index path}`` of every relation."""
    return {
        relation.name.replace("-", "_"): relation.index_link(character)
        for relation in RELATIONS
    }
