"""Relation documents: what a character has, such as its templates or weapons.

A relation is one of the character's through models (``CharacterTemplate``,
``CharacterWeapon``, ...), shown as up to three documents below
``/characters/<slug>/<name>/``:

    index.md       the character's rows; ``write`` adds a row from
                   ``{"id": <catalog id>, **create fields}``, or from the
                   create fields alone for a relation without a catalog
    <id>.md        one row (``id`` is the through model's pk); ``write`` takes
                   the row's fields, ``delete`` removes the row
    available.md   read-only list of what may be added, with the catalog ids;
                   only for addable relations with a catalog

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
    catalog_field  the through model's FK to the catalog object; ``None``
                   for rows without one (contacts): adding takes only the
                   create fields and goes through ``create``
    addable        ``False`` for fixed rows (attributes, skills): no
                   available.md, adding and deleting are refused
    fields         ``{name: hint}`` of writable row fields (``assign``)
    create_fields  ``{name: hint}`` accepted (next to ``id``) when adding
    character_object, buyable, add_refused   see :class:`SheetObjectRelation`

Hooks; each gets the character, the documents have already checked
``may_edit``, the field whitelist and, with a catalog, looked the object up
in ``catalog()``:

    catalog(character)             addable objects, scoped exactly like the
                                   sheet (extensions, world, homebrew)
    add(character, obj, fields)    create the row with the sheet's model
                                   logic; returns the row
    create(character, fields)      the same without a catalog; default:
                                   ``assign``, ``full_clean``, save;
                                   override it for FK fields (ids)
    update(character, row, fields) default: ``assign`` the row fields, save;
                                   override it for FK/M2M fields (ids)
    remove(character, row)         default: ``row.delete()``
    kept(row)                      why ``row`` can't be removed, or ``None``
    rows(character)                default: the model's rows of the character
    is_owned(character, pk)        catalog ids the character may not add again
    create_hints(character)        ``{name: hint}`` when adding (default
                                   ``create_fields``), e.g. with the choices
    field_hints(row)               ``{name: hint}`` of a row (default
                                   ``fields``), e.g. its container choices
    sheet_post(character, obj, fields)  the sheet ``add``'s ``request.POST``
    row_title(row), section(obj), describe_catalog(obj), describe_row(row),
    row_values(row), row_body(row), budget(character), summary(character)
                                   presentation
    catalog_link(obj)              path of a catalog object's own document
    adding_note(character)         a sentence after the list's adding hint

The hint hooks are also the whitelists, so a field they leave out is refused.
Hooks raise a ``ValidationError`` for anything the LLM can fix, naming the
valid choice. Never write computed counters (health, arcana, ...) here.
"""

import copy
from types import SimpleNamespace

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.urls import path

from apps.knowledge.docs import (
    HOMEBREW_LISTS,
    Doc,
    Entry,
    assign,
    document,
    index,
    link,
)
from apps.knowledge.kinds.data import readable_character
from apps.worlds.models import World

RELATIONS = []

BUY_HINT = (
    "true pays the price from the character's money, as the sheet's buy "
    "button does; false or left out adds it for free."
)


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
    addable = True
    fields = {}
    create_fields = {}
    #: Who reads or writes (``for_user``): decides which of a campaign's
    #: homebrew the catalog offers (``CharacterObject.sees_secrets``).
    user = None

    def for_user(self, user):
        """This relation acting for ``user``; the registered one stays unbound."""
        bound = copy.copy(self)
        bound.user = user
        return bound

    @property
    def has_catalog(self):
        return self.catalog_field is not None

    @property
    def has_available(self):
        return self.addable and self.has_catalog

    def rows(self, character):
        rows = self.model.objects.filter(character=character)
        if self.has_catalog:
            rows = rows.select_related(self.catalog_field)
        return rows

    def catalog(self, character):
        raise NotImplementedError

    def is_owned(self, character, pk):
        return False

    def unavailable(self, character):
        """Why nothing can be added to the character at all, or ``None``."""
        return None

    def create_hints(self, character):
        """``{name: hint}`` of what adding takes besides ``id``; also the whitelist."""
        return dict(self.create_fields)

    def field_hints(self, row):
        """``{name: hint}`` of the writable fields of ``row``; also the whitelist."""
        return dict(self.fields)

    def add(self, character, obj, fields):
        raise NotImplementedError

    def create(self, character, fields):
        """A row without a catalog object, from the ``create_fields``."""
        row = self.model(character=character)
        assign(row, fields, tuple(self.create_hints(character)))
        row.full_clean()
        row.save()
        return row

    def update(self, character, row, fields):
        assign(row, fields, tuple(self.field_hints(row)))
        row.save()

    def remove(self, character, row):
        row.delete()

    def kept(self, row):
        """Why ``row`` can't be removed from the character, or ``None``."""
        return None

    def row_title(self, row):
        if self.has_catalog:
            return str(self.catalog_object(row))
        return str(row)

    def section(self, obj):
        """The heading ``obj`` is listed under in ``available.md``."""
        return "Available"

    def describe_catalog(self, obj):
        return None

    def describe_row(self, row):
        if self.has_catalog:
            return self.describe_catalog(self.catalog_object(row))
        return None

    def row_values(self, row):
        """Extra read-only frontmatter values of a row."""
        return {}

    def row_body(self, row):
        return ""

    def budget(self, character):
        """A sentence on what the character can still spend, or ``None``."""
        return None

    def summary(self, character):
        """A sentence for the list's intro, or ``None``: a total of the rows."""
        return None

    def catalog_link(self, obj):
        """The path of ``obj``'s own document (``rules_objects.object_link``:
        items, weapons, riot gear, spells, spell templates, templates, body modifications), or
        ``None`` without one."""
        from apps.knowledge.kinds.rules_objects import object_link

        return object_link(obj)

    def adding_note(self, character):
        """A sentence for editors after the list's adding hint, or ``None``:
        where to make up a new one, for a catalog with homebrew lists."""
        if not self.has_catalog:
            return None
        model = self.model._meta.get_field(self.catalog_field).related_model
        for entry in HOMEBREW_LISTS:
            if entry.model is model:
                homebrew = link(
                    f"character-homebrew-{entry.segment}", character=character.slug
                )
                return (
                    f"To make up a new {entry.singular} for the character, "
                    f"create it in {homebrew}."
                )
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


def character_world(character):
    """The world of the character's campaign or plot, ``None`` without one.

    Stands in for ``request.world`` of the sheet, which only matters for a
    character without extensions.
    """
    source = character.pc_or_npc_campaign or character.plot
    if source is None:
        return None
    return World.objects.filter(extension_id=source.world_extension_id).first()


class SheetObjectRelation(Relation):
    """A relation the sheet's object modal adds, via ``character_object``.

    ``character_object`` is the ``CharacterObject`` subclass of
    ``apps.characters.character_objects``; its categories, extension scope,
    campaign homebrew, owned ids, ``get_price`` and ``add`` are reused as
    they are. ``sheet_post`` turns the create fields into the ``request.POST``
    its ``add`` reads. ``buyable`` adds the create field ``buy``, which
    charges ``get_price`` with ``Character.subtract_currency`` first, like
    the modal's buy action. ``add_refused`` is the message for a
    ``ValueError`` from ``add`` (e.g. not enough reputation).
    """

    character_object = None
    buyable = False
    add_refused = "The sheet does not allow adding this."

    def sheet_object(self, character, post=None):
        """The sheet's ``CharacterObject`` acting for ``user`` (``for_user``):
        the game master is offered the campaign's hidden homebrew, anyone
        else only what players see, for listing and adding alike."""
        request = SimpleNamespace(
            world=character_world(character), POST=post or {}, user=self.user
        )
        return self.character_object(
            request, character, campaign=character.pc_or_npc_campaign, user=self.user
        )

    def sheet_post(self, character, obj, fields):
        """The ``request.POST`` for the sheet's ``add``: the fields as strings.

        Override it to rename fields or to validate ids the sheet would look
        up unchecked (it raises ``DoesNotExist`` for a wrong one).
        """
        return {
            name: str(value).lower() if isinstance(value, bool) else str(value)
            for name, value in fields.items()
        }

    def create_hints(self, character):
        hints = super().create_hints(character)
        if self.buyable:
            hints["buy"] = BUY_HINT
        return hints

    def unavailable(self, character):
        """The sheet offers none of these without its ``required_extension``
        (body modifications without bodymod); held rows stay."""
        sheet = self.sheet_object(character)
        if sheet.enabled:
            return None
        return (
            f"{character.name} cannot take {self.title.lower()}: that needs the "
            f"extension {sheet.required_extension}, which the character does not have."
        )

    def catalog(self, character):
        """The sheet's catalog (``CharacterObject.catalog``) without owned objects."""
        sheet = self.sheet_object(character)
        return sheet.catalog().exclude(pk__in=sheet.owned_ids or ())

    def is_owned(self, character, pk):
        return self.sheet_object(character).is_owned(pk)

    def add(self, character, obj, fields):
        fields = dict(fields)
        buy = fields.pop("buy", False)
        if not isinstance(buy, bool):
            raise ValidationError("buy: expected true or false")
        sheet = self.sheet_object(character, self.sheet_post(character, obj, fields))
        money = self.budget(character) if buy else None
        try:
            with transaction.atomic():
                if buy:
                    price = sheet.get_price(obj.pk)
                    if price and not character.subtract_currency(price):
                        raise ValidationError(
                            f"Not enough money to buy {obj} (price {price}). "
                            + (money or "")
                        )
                sheet.add(obj.pk)
        except ValueError:
            raise ValidationError(self.add_refused.format(obj=obj)) from None
        except ObjectDoesNotExist:
            hints = self.create_hints(character)
            raise ValidationError(
                f"A create field names something that does not exist; "
                f"{_fields_hint(hints) or 'no create fields'}"
            ) from None
        return self.rows(character).filter(**{self.catalog_field: obj}).latest("pk")

    def budget(self, character):
        budget = self.sheet_object(character).budget
        if budget is None:
            return None
        return (
            f"{budget.label} available: {budget.available} {budget.unit}".strip() + "."
        )


def editable_character(user, slug, action):
    character = readable_character(user, slug)
    if not character.may_edit(user):
        raise PermissionDenied(f"You may not {action} this character.")
    return character


def _fields_hint(fields):
    return "; ".join(f"`{name}`: {hint}" for name, hint in fields.items())


def _check_fields(fields, allowed):
    unknown = sorted(set(fields) - set(allowed))
    if unknown:
        raise ValidationError(
            f"unknown field '{unknown[0]}'; writable: {', '.join(allowed) or 'none'}"
        )


class RelationIndex(Doc):
    """The character's rows of ``relation``; ``write`` adds one."""

    def read(self):
        relation = self.relation.for_user(self.user)
        character = readable_character(self.user, self.character)
        entries = [
            Entry(
                relation.row_link(row),
                relation.row_title(row),
                relation.describe_row(row),
            )
            for row in relation.rows(character)
        ]
        intro = (
            f"{relation.title} of "
            f"[{character.name}]({link('character', slug=character.slug)})."
        )
        if summary := relation.summary(character):
            intro += " " + summary
        if unavailable := relation.unavailable(character):
            intro += " " + unavailable
        elif character.may_edit(self.user):
            intro += " " + self.editing_hint(character)
            if note := relation.adding_note(character):
                intro += " " + note
        return index(
            f"{relation.title}: {character.name}",
            {relation.title: entries},
            intro=intro,
        )

    def editing_hint(self, character):
        relation = self.relation.for_user(self.user)
        if not relation.addable:
            return (
                f"Write a row's document to change it; {relation.title.lower()} "
                f"cannot be added or removed."
            )
        create = relation.create_hints(character)
        if relation.has_catalog:
            create = {
                "id": f"the id of a {relation.singular} from "
                f"{relation.available_link(character)}",
                **create,
            }
        return (
            f"Write {_fields_hint(create)} to add a {relation.singular}; "
            f"delete a row's document to remove it."
        )

    def write(self, fields):
        relation = self.relation.for_user(self.user)
        character = editable_character(self.user, self.character, "change")
        if not relation.addable:
            raise ValidationError(
                f"{relation.title} cannot be added; write a row's document "
                f"to change it."
            )
        if unavailable := relation.unavailable(character):
            raise ValidationError(unavailable)
        hints = relation.create_hints(character)
        if not relation.has_catalog:
            _check_fields(fields, tuple(hints))
            return relation.row_link(relation.create(character, fields))
        _check_fields(fields, ("id", *hints))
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
        relation = self.relation.for_user(self.user)
        character = readable_character(self.user, self.character)
        row = self.get_row(character)
        hints = relation.field_hints(row)
        kept = relation.kept(row)
        # A row that can neither change nor go has nothing to edit.
        editable = character.may_edit(self.user) and bool(hints or not kept)
        return document(
            f"character-{relation.singular}",
            relation.row_title(row),
            "\n\n".join(filter(None, (kept, relation.row_body(row)))),
            description=relation.describe_row(row),
            resource=character.get_absolute_url(),
            editable=editable,
            fields=hints if editable else {},
            character=link("character", slug=character.slug),
            list=relation.index_link(character),
            catalog_id=relation.catalog_object(row).pk
            if relation.has_catalog
            else None,
            catalog=relation.catalog_link(relation.catalog_object(row))
            if relation.has_catalog
            else None,
            **relation.row_values(row),
        )

    def write(self, fields):
        relation = self.relation.for_user(self.user)
        character = editable_character(self.user, self.character, "change")
        row = self.get_row(character)
        hints = relation.field_hints(row)
        if not hints:
            if kept := relation.kept(row):
                raise ValidationError(kept)
            raise ValidationError(
                f"A {relation.singular} has no writable fields; delete this "
                f"document to remove it."
            )
        _check_fields(fields, tuple(hints))
        relation.update(character, row, fields)
        return relation.row_link(row)

    def delete(self):
        relation = self.relation.for_user(self.user)
        character = editable_character(self.user, self.character, "change")
        row = self.get_row(character)
        if not relation.addable:
            raise ValidationError(
                f"{relation.title} cannot be removed; write this document to "
                f"change the {relation.singular}."
            )
        if kept := relation.kept(row):
            raise ValidationError(kept)
        relation.remove(character, row)


class RelationAvailable(Doc):
    """What ``relation`` may add to the character, with the ids ``write`` takes."""

    def read(self):
        relation = self.relation.for_user(self.user)
        character = readable_character(self.user, self.character)
        sections = {}
        for obj in relation.catalog(character):
            description = f"id {obj.pk}"
            if details := relation.describe_catalog(obj):
                description += f"; {details}"
            sections.setdefault(relation.section(obj), []).append(
                Entry(relation.catalog_link(obj), str(obj), description)
            )
        intro = (
            f"What may be added to the {relation.title.lower()} of "
            f"[{character.name}]({relation.index_link(character)}): write "
            f'{{"id": <id>}} to that list.'
        )
        if budget := relation.budget(character):
            intro += f" {budget}"
        if unavailable := relation.unavailable(character):
            intro += f" {unavailable}"
        return index(
            f"Available {relation.title.lower()}: {character.name}",
            sections or {relation.title: []},
            intro=intro,
        )


def relation_patterns(*relations):
    """The paths of each relation class, which also registers them.

    ``available.md`` exists only for addable relations with a catalog.
    """
    patterns = []
    for relation_class in relations:
        relation = relation_class()
        RELATIONS.append(relation)
        base = f"characters/<slug:character>/{relation.name}"
        name = f"character-{relation.name}"
        kwargs = {"relation": relation}
        patterns += [
            path(f"{base}/index.md", RelationIndex, kwargs, name=name),
            path(f"{base}/<int:id>.md", RelationRow, kwargs, name=f"{name}-row"),
        ]
        if relation.has_available:
            patterns.append(
                path(
                    f"{base}/available.md",
                    RelationAvailable,
                    kwargs,
                    name=f"{name}-available",
                )
            )
    return patterns


def relation_links(character):
    """``CharacterDoc`` frontmatter: ``{name: index path}`` of every relation."""
    return {
        relation.name.replace("-", "_"): relation.index_link(character)
        for relation in RELATIONS
    }
