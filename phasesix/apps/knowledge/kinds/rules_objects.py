"""Rules objects as documents: items, weapons, riot gear, spells, spell
templates, templates, body modifications, vehicles and lineages, described once
per type by an :class:`ObjectSpec`.

A spec names the model, its writable fields with their hints, the translated
ones, the choices of its foreign keys and coded fields, its many-to-many
lists and its child rows (:class:`RowList`: a weapon's keywords, a template's
modifiers). Everything else is shared here:

* who reads an object (:func:`visible_objects`: canon, the homebrew of
  participated campaigns as the reader sees it, of listed characters, the
  plot lore of editable master plots, own; a model without homebrew by its
  worlds, :func:`canon_of_readable_worlds`) and who changes it
  (:func:`may_write`: a superuser canon; homebrew as on the site, the
  campaign's game master and staff, its creator only while they may still
  edit its character; plot lore whoever may edit the master plot),
* the object document (:class:`ObjectDoc`, ``/<segment>/<id>.md``): values,
  child rows, fields and ``write``, the image slot ``main`` where the model
  has an image, the game master's ``visible_to_players``,
* writing fields (:meth:`ObjectSpec.assign`, child rows and lists replaced
  as a whole, after the object is saved) and creating an object
  (:func:`create_object`), which the homebrew lists (items now) and the
  canon lists of superusers build on,
* search (:func:`object_searcher`) and the links of the character relations'
  ``available.md`` (:func:`object_link`).

A type's module defines its spec, ``ObjectDoc`` subclass, ``patterns`` and
searcher: ``items.py``, ``armory_objects.py`` (weapons, riot gear),
``weapon_modification_objects.py``,
``spell_objects.py``, ``spell_template_objects.py``, ``template_objects.py``,
``body_modification_objects.py``, ``vehicle_objects.py`` (vehicles, vehicle
types, vehicle machinery) and ``lineage_objects.py``.
"""

import math
from dataclasses import dataclass, field
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import translation

from apps.homebrew.models import HomebrewModel, exclude_homebrew, make_lore
from apps.homebrew.pages import site_url
from apps.homebrew.visibility import may_write_homebrew
from apps.knowledge.docs import (
    CANON_LISTS,
    HOMEBREW_LISTS,
    LANGUAGES,
    Doc,
    Entry,
    HomebrewList,
    check_choice,
    check_range,
    check_type,
    document,
    image_url,
    index,
    link,
    save_image,
    searcher,
)
from apps.knowledge.kinds.data import (
    HIDDEN_HOMEBREW_NOTE,
    _campaign_ref,
    _short,
    _wiki_link_paths,
    _with_visibility,
    _world_ref,
    campaign_homebrew_q,
    editable_plots,
    inherited_values,
    listed_characters,
    readable_character,
    visibility_values,
    write_visibility,
)
from apps.knowledge.kinds.foes import (
    _choice,
    _fill_fallback,
    _names,
    visibility_fields,
)
from apps.knowledge.kinds.plots import LoreList, lore_extensions
from apps.knowledge.kinds.world import matching, readable_extensions, untranslated
from apps.rules.models import CHARACTER_ASPECT_CHOICES, Extension
from apps.worlds.shown import (
    NO_VIEWER,
    Reader,
    ShowsWikiPage,
    inherited_text_matches,
)

#: ``{model: route name}`` of the object documents, for :func:`object_link`.
OBJECT_ROUTES = {}

EXTENSIONS_HINT = (
    "The identifiers of the extensions it belongs to (from "
    "/extensions/index.md; the core's for core content), a list replacing the "
    "current ones."
)

PROMPT_NOTES = """\
Rules objects: weapons (/weapons/<id>.md), weapon modifications \
(/weapon-modifications/<id>.md: what a character fits to a weapon, such as a \
scope; canon only), riot gear (/riot-gear/<id>.md), \
spells (/spells/<id>.md), spell templates (/spell-templates/<id>.md: the \
modifications a character adds to its spells, such as another shape or more \
range; canon only), templates (/templates/<id>.md), body \
modifications (/body-modifications/<id>.md), potion recipes \
(/recipes/<id>.md), vehicles and drones (/vehicles/<id>.md, extension \
vehicles) with their types (/vehicle-types/<id>.md) and the machinery for \
their mounts (/vehicle-machinery/<id>.md) and lineages (/lineages/<id>.md) \
have documents like items: values, \
child rows (the keywords of a weapon or weapon modification, the modifiers of a template or spell template, \
riot gear's protection, a body modification's socket locations, a recipe's \
ingredients, a vehicle's protection, mounts and stations) as lists in the frontmatter, and `fields` when you may change \
them. A recipe also says in which worlds it can be brewed and which \
ingredients are missing elsewhere; /worlds/<slug>/recipes/index.md lists a \
world's recipes that way. A lineage holds the base values of its characters, \
read live, the rules text that holds for all its variants, and lists its \
variants, the templates of which each of its characters has exactly one; \
modifiers and the rules of one variant belong to those templates. A list you write replaces the whole list. Search finds them; a \
character's available.md links them. Core content is changed by superusers \
only; homebrew by its campaign's game master, staff, and its creator while \
they may still edit the character it was made for. Superusers create core \
content in /extensions/<identifier>/<type>/index.md (the core's list for the \
core) and set the `extensions` of core content. Write names and texts \
with lang="de", then again with lang="en"."""


# Choices


@dataclass(frozen=True)
class Choice:
    """The choices of a foreign key (or of a list's entries):
    ``queryset(user, obj)`` gives them for the writing user and the object
    written (``None`` in hints); ``listed`` names them in the hint (leave it
    off for long lists, such as all templates)."""

    queryset: object
    listed: bool = True

    def objects(self, user, obj=None):
        return self.queryset(user, obj)

    def hint(self, user):
        if not self.listed:
            return ""
        return f" Choices: {_names(self.objects(user))}."


def everything(model):
    """A :class:`Choice` of every ``model`` row."""
    return Choice(lambda user, obj: model.objects.all())


def code_names(choices):
    return ", ".join(f"{code} ({label})" for code, label in choices)


def code_choice(name, value, choices, synonyms=()):
    """The code of ``value``: a code, or a label in any language.
    ``synonyms`` are further ``(code, label)`` pairs, taken but not listed."""
    if isinstance(value, str):
        text = value.strip().lower()
        for code, label in (*choices, *synonyms):
            names = {str(code).lower()}
            for lang in LANGUAGES:
                with translation.override(lang):
                    names.add(str(label).lower())
            if text in names:
                return code
    raise ValidationError(
        f"{name}: no choice '{value}'; use a code or name of: {code_names(choices)}"
    )


def amount(name, value, model_field):
    """``value`` for the ``DecimalField`` ``model_field``, from 0 to its maximum."""
    places = model_field.decimal_places
    maximum = Decimal(10) ** (model_field.max_digits - places) - Decimal(1).scaleb(
        -places
    )
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{name}: expected a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValidationError(f"{name}: expected a number")
    # str() keeps 0.1 from turning into the float's long binary expansion.
    number = Decimal(str(value))
    if not 0 <= number <= maximum or number != round(number, places):
        raise ValidationError(
            f"{name}: must be from 0 to {maximum}, with at most "
            f"{'two' if places == 2 else places} decimals"
        )
    return number.quantize(Decimal(1).scaleb(-places))


def _foreign_key(name, value, choice, model_field, user, obj=None):
    if value is None and model_field.null:
        return None
    if not choice.listed:
        return _unlisted_choice(choice.objects(user, obj), value, name)
    return _choice(choice.objects(user, obj), value, name)


def _unlisted_choice(queryset, value, name):
    """``_choice`` for a long list (all items): the same match by id or name in
    any language, an error that does not name every choice."""
    found = None
    if isinstance(value, int) and not isinstance(value, bool):
        found = queryset.filter(pk=value).first()
    elif isinstance(value, str) and value.strip():
        names = Q()
        for lang in LANGUAGES:
            names |= Q(**{f"name_{lang}__iexact": value.strip()})
        found = queryset.filter(names).order_by("pk").first()
    if found is None:
        raise ValidationError(
            f"{name}: no choice '{value}'; use an id or the exact name "
            "(search finds them)"
        )
    return found


def extension_list(value, obj, user):
    """The extensions ``value`` names by identifier, if ``user`` may set
    ``obj``'s: a superuser, on canon (a homebrew object takes those of its
    campaign, character or master plot)."""
    if not user.is_superuser:
        raise PermissionDenied("extensions: only a superuser sets the extensions.")
    if obj is not None and obj.is_homebrew:
        raise ValidationError(
            "extensions: homebrew takes its extensions from its campaign, "
            "character or master plot."
        )
    if not isinstance(value, list) or not value:
        raise ValidationError(
            "extensions: expected a list of at least one identifier from "
            "/extensions/index.md"
        )
    if not all(isinstance(identifier, str) for identifier in value):
        raise ValidationError("extensions: expected identifiers (strings)")
    found = {
        extension.identifier: extension
        for extension in Extension.objects.filter(identifier__in=value)
    }
    for identifier in value:
        if identifier not in found:
            raise ValidationError(
                f"extensions: no extension '{identifier}'; see /extensions/index.md"
            )
    return [found[identifier] for identifier in dict.fromkeys(value)]


# Child rows


@dataclass(frozen=True)
class RowList:
    """Child rows of an object, written as one list field of objects:
    ``[{"keyword": "Scharf", "value": 2}, ...]`` replaces all of them.

    ``model`` is the row model, ``owner`` its foreign key to the object,
    ``fields`` the row's fields with their hints; ``choices`` and ``codes``
    resolve foreign keys and coded fields like the object's own, ``ranges``
    bound integers. ``required`` fields every row needs, ``unique`` a field
    no two rows may share, ``minimum`` the rows the list needs, ``check`` a
    function ``(name, row values)`` for further rules.
    """

    name: str
    model: type
    owner: str
    hint: str
    fields: dict
    choices: dict = field(default_factory=dict)
    codes: dict = field(default_factory=dict)
    ranges: dict = field(default_factory=dict)
    required: tuple = ()
    unique: str = None
    minimum: int = 0
    check: object = None

    def field_hint(self, user):
        parts = []
        for sub, hint in self.fields.items():
            if sub in self.choices:
                hint += self.choices[sub].hint(user)
            elif sub in self.codes:
                hint += f" Choices: {code_names(self.codes[sub])}."
            parts.append(f"{sub}: {hint}")
        return f"{self.hint} A list of objects, replacing the current ones: " + (
            " ".join(parts)
        )

    def rows(self, obj):
        return self.model.objects.filter(**{self.owner: obj}).order_by("pk")

    def read(self, obj):
        """The rows as the list ``write`` takes, with names for foreign keys;
        empty values (and an optional code left empty) are left out."""
        result = []
        for row in self.rows(obj):
            values = {}
            for sub in self.fields:
                value = getattr(row, sub)
                if value is None or value is False:
                    continue
                if sub in self.codes and value == "":
                    continue
                if isinstance(value, models.Model):
                    value = str(value)
                values[sub] = value
            result.append(values)
        return result

    def parse(self, value, user, obj=None):
        """The rows of ``obj`` that ``value`` describes, unsaved (``{field:
        value}`` each)."""
        if not isinstance(value, list):
            raise ValidationError(f"{self.name}: expected a list of objects")
        if len(value) < self.minimum:
            raise ValidationError(f"{self.name}: needs at least {self.minimum}")
        parsed, seen = [], set()
        for number, entry in enumerate(value, start=1):
            name = f"{self.name}[{number}]"
            if not isinstance(entry, dict):
                raise ValidationError(f"{name}: expected an object")
            unknown = sorted(set(entry) - set(self.fields))
            if unknown:
                raise ValidationError(
                    f"{name}: unknown field '{unknown[0]}'; fields: "
                    + ", ".join(self.fields)
                )
            for sub in self.required:
                if entry.get(sub) is None:
                    raise ValidationError(f"{name}.{sub}: required")
            row = {}
            for sub, item in entry.items():
                label = f"{name}.{sub}"
                model_field = self.model._meta.get_field(sub)
                if sub in self.choices:
                    row[sub] = _foreign_key(
                        label, item, self.choices[sub], model_field, user, obj
                    )
                elif sub in self.codes and item is not None:
                    row[sub] = (
                        ""
                        if item == "" and model_field.blank
                        else code_choice(label, item, self.codes[sub])
                    )
                elif sub in self.codes and model_field.blank and not model_field.null:
                    # An optional coded text field: null clears it.
                    row[sub] = ""
                else:
                    check_type(label, model_field, item)
                    if item is None and not model_field.null:
                        raise ValidationError(f"{label}: required")
                    if sub in self.ranges and item is not None:
                        check_range(label, item, *self.ranges[sub])
                    row[sub] = item
            if self.unique:
                key = row.get(self.unique)
                if key in seen:
                    raise ValidationError(
                        f"{name}.{self.unique}: '{key}' is listed twice"
                    )
                seen.add(key)
            if self.check:
                self.check(name, row)
            parsed.append(row)
        return parsed

    def replace(self, obj, rows):
        self.rows(obj).delete()
        self.model.objects.bulk_create(
            [self.model(**{self.owner: obj}, **row) for row in rows]
        )


MODIFIER_TARGETS = ("aspect", "attribute", "skill", "knowledge")
MODIFIER_RANGE = (-1000, 1000)


def _check_modifier(name, row):
    """A modifier row names what it changes and by how much, together."""
    for target in MODIFIER_TARGETS:
        has_target = row.get(target) is not None
        has_amount = row.get(f"{target}_modifier") is not None
        if has_target != has_amount:
            raise ValidationError(f"{name}: {target} and {target}_modifier go together")
    if not any(row.get(target) is not None for target in MODIFIER_TARGETS) and not (
        row.get("unlocks_spell_origin") or row.get("allows_priest_actions")
    ):
        raise ValidationError(
            f"{name}: name an aspect, attribute, skill or knowledge with its "
            "modifier, a spell origin it unlocks, or allows_priest_actions"
        )


def modifier_rows(model, owner):
    """The :class:`RowList` ``modifiers`` of a ``ModifierBase`` subclass."""
    from apps.magic.models import SpellOrigin
    from apps.rules.models import Attribute, Knowledge, Skill

    amount_hint = "The amount, -1000 to 1000."
    return RowList(
        name="modifiers",
        model=model,
        owner=owner,
        hint=(
            "What it changes on a character's values, one row per change, as "
            "the sheet adds it up."
        ),
        fields={
            "aspect": "An aspect, by code or name.",
            "aspect_modifier": amount_hint,
            "attribute": "An attribute, by name or id.",
            "attribute_modifier": amount_hint,
            "skill": "A skill, by name or id.",
            "skill_modifier": amount_hint,
            "knowledge": "A knowledge, by name or id.",
            "knowledge_modifier": amount_hint,
            "unlocks_spell_origin": "A spell origin it unlocks, by name or id.",
            "allows_priest_actions": "true if it allows the acts of a priest.",
        },
        choices={
            "attribute": everything(Attribute),
            "skill": everything(Skill),
            "knowledge": everything(Knowledge),
            "unlocks_spell_origin": everything(SpellOrigin),
        },
        codes={"aspect": CHARACTER_ASPECT_CHOICES},
        ranges={f"{target}_modifier": MODIFIER_RANGE for target in MODIFIER_TARGETS},
        check=_check_modifier,
    )


# The spec


@dataclass(frozen=True)
class ObjectSpec:
    """What the documents of one model's objects read and write.

    ``key`` is the route name and document type (``"weapon"``), ``segment``
    the path (``/weapons/<id>.md``). ``fields`` are the writable fields with
    their hints: translated ones (``translated``) in the call's language,
    foreign keys through ``choices`` (a :class:`Choice` each), coded fields
    through ``codes`` (``(code, label)`` pairs, further names a write may use
    in ``code_synonyms``), decimal amounts from 0 to
    what the column holds, integers within ``ranges``, many-to-many fields
    through ``many`` (a :class:`Choice` each, written as a list) and child
    rows through ``rows`` (a :class:`RowList` each). ``required`` names what
    a new object needs, ``defaults`` what it starts with otherwise.
    ``category`` is the foreign key shown as ``category_key`` in the
    frontmatter (``None`` for a model without one, such as vehicle machinery), ``text`` the translated field that opens the body,
    ``sections`` further text fields, each under its own heading, and
    ``values`` gives ``{label: value}`` of the body's values.

    For the homebrew lists (:func:`homebrew_list_patterns`): ``plural`` names
    the objects in titles and hints, ``relation`` the character's list a new
    object is added through (``/characters/<slug>/<relation>/``), ``lore``
    whether master plots have them as plot lore. ``after_create`` is called
    as ``after_create(obj, fields, user)`` once a new object and its rows are
    saved (a weapon's default attack modes). ``note`` closes the lists' hint on
    creating one with what a writer has to know about the type.
    ``canon_author`` is whether new canon keeps who created it (``created_by``).
    """

    key: str
    segment: str
    model: type
    singular: str
    fields: dict
    translated: tuple = ()
    choices: dict = field(default_factory=dict)
    codes: dict = field(default_factory=dict)
    code_synonyms: dict = field(default_factory=dict)
    ranges: dict = field(default_factory=dict)
    many: dict = field(default_factory=dict)
    rows: tuple = ()
    required: tuple = ("name",)
    defaults: dict = field(default_factory=dict)
    category: str = "type"
    category_key: str = None
    text: str = "description"
    sections: tuple = ()
    values: object = None
    related: tuple = ()
    plural: str = None
    relation: str = None
    lore: bool = True
    after_create: object = None
    note: str = ""
    canon_author: bool = True

    @property
    def plural_name(self):
        return self.plural or f"{self.singular}s"

    def with_category(self, queryset):
        """``queryset`` with the category loaded; as it is for a model without one."""
        return queryset.select_related(self.category) if self.category else queryset

    def category_of(self, obj):
        """The name of ``obj``'s category, ``""`` without one."""
        return str(getattr(obj, self.category) or "") if self.category else ""

    @property
    def has_image(self):
        return any(f.name == "image" for f in self.model._meta.concrete_fields)

    @property
    def image_slots(self):
        return ["main"] if self.has_image else []

    @property
    def has_homebrew(self):
        return issubclass(self.model, HomebrewModel)

    @property
    def has_extensions(self):
        return any(m2m.name == "extensions" for m2m in self.model._meta.many_to_many)

    def writes_extensions(self, obj, user):
        """Whether ``user`` sets ``obj``'s extensions: a superuser, on canon."""
        return (
            self.has_extensions
            and user.is_superuser
            and obj is not None
            and not obj.is_homebrew
        )

    def field_hints(self, user, obj=None):
        """``fields`` with the current choices in their hints, and
        ``extensions`` where ``user`` may set them on ``obj``."""
        hints = dict(self.fields)
        if self.writes_extensions(obj, user):
            hints["extensions"] = EXTENSIONS_HINT
        for name, choice in {**self.choices, **self.many}.items():
            hints[name] += choice.hint(user)
        for name, choices in self.codes.items():
            hints[name] += f" Choices: {code_names(choices)}."
        for rows in self.rows:
            hints[rows.name] = rows.field_hint(user)
        return hints

    def assign(self, obj, fields, user):
        """Validate ``fields`` and set the object's own on ``obj``; returns a
        function that writes the lists and child rows once ``obj`` is saved.
        Nothing is saved."""
        fields = dict(fields)
        later = []
        if "extensions" in fields and self.has_extensions:
            chosen = extension_list(fields.pop("extensions"), obj, user)
            later.append(lambda o, c=chosen: o.extensions.set(c))
        unknown = sorted(set(fields) - set(self.fields))
        if unknown:
            raise ValidationError(
                f"unknown field '{unknown[0]}'; writable: {', '.join(self.fields)}"
            )
        lang = translation.get_language()
        assigned = []
        rows = {row_list.name: row_list for row_list in self.rows}
        for name, value in fields.items():
            if name in rows:
                parsed = rows[name].parse(value, user, obj)
                later.append(lambda o, r=rows[name], p=parsed: r.replace(o, p))
                continue
            if name in self.many:
                if not isinstance(value, list):
                    raise ValidationError(f"{name}: expected a list of names or ids")
                chosen = [
                    _choice(self.many[name].objects(user, obj), entry, name)
                    for entry in value
                ]
                later.append(lambda o, n=name, c=chosen: getattr(o, n).set(c))
                continue
            attname = f"{name}_{lang}" if name in self.translated else name
            model_field = self.model._meta.get_field(attname)
            if name in self.choices:
                value = _foreign_key(
                    name, value, self.choices[name], model_field, user, obj
                )
            elif name in self.codes and value is not None:
                value = code_choice(
                    name, value, self.codes[name], self.code_synonyms.get(name, ())
                )
            elif isinstance(model_field, models.DecimalField):
                value = amount(name, value, model_field)
            else:
                check_type(name, model_field, value)
                check_choice(name, model_field, value)
                if name in self.ranges and value is not None:
                    check_range(name, value, *self.ranges[name])
            setattr(obj, attname, value)
            assigned.append(model_field.name)
        others = [f.name for f in obj._meta.fields if f.name not in assigned]
        obj.clean_fields(exclude=others)

        def write_later(saved):
            for step in later:
                step(saved)

        return write_later

    def read_rows(self, obj):
        """The lists and child rows, as ``write`` takes them."""
        values = {
            name: [str(entry) for entry in getattr(obj, name).all()]
            for name in self.many
        }
        for row_list in self.rows:
            values[row_list.name] = row_list.read(obj)
        return values


# Who reads and writes


def canon_of_readable_worlds(model, user):
    """The ``model`` objects for ``user``, of a model without homebrew: all but
    those that belong only to worlds ``user`` may not see."""
    if user.is_superuser:
        return model.objects.all()
    hidden = Extension.objects.filter(type=Extension.TYPE_WORLD).exclude(
        pk__in=readable_extensions(user).values("pk")
    )
    shown = Extension.objects.exclude(pk__in=hidden.values("pk"))
    return model.objects.filter(
        Q(extensions__isnull=True)
        | Q(
            pk__in=model.extensions.through.objects.filter(extension__in=shown).values(
                model.extensions.field.m2m_field_name()
            )
        )
    ).distinct()


def visible_objects(model, user):
    """The ``model`` objects ``user`` reads: canon, homebrew of participated
    campaigns as ``user`` sees it (``campaign_homebrew_q``: nothing hidden
    for a player), the homebrew of listed characters (a campaign's only as
    its players see it, unless ``user`` runs it), the plot lore of the master
    plots ``user`` may edit, own. Staff read all of it, as on the curators
    desk, since they may change any homebrew (:func:`may_write`). Of a model
    without homebrew: :func:`canon_of_readable_worlds`."""
    if not issubclass(model, HomebrewModel):
        return canon_of_readable_worlds(model, user)
    if user.is_staff:
        return model.objects.all()
    lore = model.objects.lore().filter(homebrew_plot__in=editable_plots(user))
    # A character's homebrew that is also a campaign's follows the campaign's
    # rule: an NPC's hidden gear stays hidden from the players.
    characters = Q(
        is_homebrew=True,
        homebrew_character__in=listed_characters(user),
        homebrew_campaign__isnull=True,
    )
    return model.objects.filter(
        Q(is_homebrew=False)
        | campaign_homebrew_q(model, user)
        | characters
        | Q(pk__in=lore.values("pk"))
        | Q(created_by=user)
    ).distinct()


def readable_ids(model, user):
    """The ids of the ``model`` objects ``user`` reads, for lists that link
    only the documents open to the reader."""
    return set(visible_objects(model, user).values_list("pk", flat=True))


#: Whether ``user`` may change ``obj``, its child rows and its image
#: (``homebrew.visibility.may_write_homebrew``, the rule foes use too).
may_write = may_write_homebrew


def readable_object(spec, user, pk):
    obj = get_object_or_404(spec.model.objects.select_related(*spec.related), pk=pk)
    if not visible_objects(spec.model, user).filter(pk=obj.pk).exists():
        raise Http404(f"No such {spec.singular}.")
    return obj


def editable_object(spec, user, pk):
    obj = readable_object(spec, user, pk)
    if not may_write(obj, user):
        raise PermissionDenied(f"You may not edit this {spec.singular}.")
    return obj


def object_link(obj):
    """The path of ``obj``'s document, or ``None`` for a model without one."""
    route = OBJECT_ROUTES.get(type(obj))
    return link(route, id=obj.pk) if route else None


def object_entry(spec, obj, reader=NO_VIEWER):
    """The row of ``obj``; ``reader`` is who sees the text an entity takes
    from its wiki page (``apps.worlds.shown``)."""
    if isinstance(obj, ShowsWikiPage):
        text = obj.shown_text(reader).plain
    else:
        text = getattr(obj, spec.text, "") if spec.text else ""
    parts = (spec.category_of(obj), _short(text, 120) if text else "")
    return Entry(
        link(spec.key, id=obj.pk),
        obj.name,
        _with_visibility(obj, ": ".join(part for part in parts if part)),
    )


def homebrew_owner(obj, user):
    """The frontmatter ``campaign`` and ``character``, or ``plot``, of homebrew."""
    if obj.is_lore:
        return {"plot": link("plot", plot=obj.homebrew_plot_id)}
    character = obj.homebrew_character
    if character is not None and not character.may_view_sheet(user):
        character = None
    return {
        "campaign": _campaign_ref(obj.homebrew_campaign, user),
        "character": link("character", slug=character.slug) if character else None,
    }


def create_object(
    spec,
    user,
    fields,
    *,
    extensions,
    is_homebrew=True,
    campaign=None,
    character=None,
    plot=None,
    visible=True,
):
    """A new object of ``spec`` from ``fields``; returns its path.

    Homebrew of ``campaign`` and/or ``character``, plot lore of the master
    ``plot``, or canon (``is_homebrew=False``, for superusers); it joins
    ``extensions``. ``visible`` is its ``visible_to_players`` unless the game
    master of ``campaign`` writes the field ``visible_to_players``. The
    caller checks who may create it there.
    """
    fields = dict(fields)
    if "visible_to_players" in fields:
        value = fields.pop("visible_to_players")
        if campaign is None or not campaign.may_edit(user):
            raise ValidationError(
                "visible_to_players: only the campaign's game master chooses it"
            )
        if not isinstance(value, bool):
            raise ValidationError("visible_to_players: expected true or false")
        visible = value
    for name in spec.required:
        if name == "name" or fields.get(name) is not None:
            continue
        if name in (choosable := {**spec.choices, **spec.many}):
            choices = _names(choosable[name].objects(user))
            raise ValidationError(f"{name}: required; use a name or id of: {choices}")
        raise ValidationError(f"{name}: required")
    # Types (vehicle types) have no author.
    author = (
        {"created_by": user}
        if (is_homebrew or spec.canon_author)
        and any(f.name == "created_by" for f in spec.model._meta.concrete_fields)
        else {}
    )
    ownership = (
        {
            "is_homebrew": is_homebrew,
            "homebrew_campaign": campaign,
            "homebrew_character": character,
            "visible_to_players": visible,
        }
        if spec.has_homebrew
        else {}
    )
    obj = spec.model(**author, **ownership, **spec.defaults)
    if plot is not None:
        make_lore(obj, plot, save=False)
    write_later = spec.assign(obj, fields, user)
    # Required German text (a name, a spell's rules) from the call's language.
    _fill_fallback(obj, spec.translated)
    obj.save()
    if spec.has_extensions:
        obj.extensions.set(extensions)
    write_later(obj)
    if spec.after_create:
        spec.after_create(obj, fields, user)
    return link(spec.key, id=obj.pk)


# The document


class ObjectDoc(Doc):
    """``/<segment>/<id>.md`` of ``spec``'s model."""

    spec = None

    def read(self):
        spec = self.spec
        obj = readable_object(spec, self.user, self.id)
        editable = may_write(obj, self.user)
        fields = visibility_fields(
            obj, self.user, spec.field_hints(self.user, obj) if editable else {}
        )
        lines = [
            f"* {name}: {value}"
            for name, value in spec.values(obj).items()
            if value is not None
        ]
        extra_lines, extra_values = self.extra(obj)
        lines += extra_lines
        text = getattr(obj, spec.text, "") if spec.text else ""
        summary, page, pictured, inherited = text, None, obj, {}
        if isinstance(obj, ShowsWikiPage):
            shown, pictured, marks = inherited_values(obj, self.user)
            text, summary, page = shown.linked, shown.plain, shown.page
            inherited = {"inherited": marks}
        sections = [
            f"## {name.replace('_', ' ').capitalize()}\n\n{getattr(obj, name)}"
            for name in spec.sections
            if getattr(obj, name)
        ]
        sections += self.further_sections(obj)
        body = "\n\n".join(
            [
                text or "",
                *sections,
                "## Values\n\n"
                + ("" if editable else "Read-only.\n\n")
                + "\n".join(lines),
            ]
        )
        extensions = obj.extensions.all() if spec.has_extensions else []
        return document(
            spec.key,
            obj.name,
            body,
            description=_short(summary),
            resource=site_url(obj, self.user),
            editable=bool(fields),
            fields=fields,
            extensions=None
            if obj.is_homebrew
            else self.readable_identifiers(extensions),
            image=image_url(pictured.image) if spec.has_image and pictured else None,
            image_slots=self.image_slots(obj) if editable and spec.has_image else None,
            lang=self.ctx.lang,
            untranslated=untranslated(obj, spec.translated) if editable else None,
            **(
                {spec.category_key: spec.category_of(obj) or None}
                if spec.category
                else {}
            ),
            **spec.read_rows(obj),
            world=_world_ref(extensions, self.user) if extensions else None,
            links=_wiki_link_paths(extensions, self.user, body, page=page)
            if extensions or page
            else None,
            is_homebrew=obj.is_homebrew,
            **(homebrew_owner(obj, self.user) if obj.is_homebrew else {}),
            **visibility_values(obj, self.user),
            **inherited,
            **extra_values,
        )

    def readable_identifiers(self, extensions):
        """The identifiers of those ``extensions`` the reader may see, as in
        /extensions/index.md: a private world is not even named to others."""
        readable = set(
            readable_extensions(self.user)
            .filter(pk__in=[extension.pk for extension in extensions])
            .values_list("pk", flat=True)
        )
        return [
            extension.identifier for extension in extensions if extension.pk in readable
        ]

    def further_sections(self, obj):
        """Sections with their headings after those of ``spec.sections``: text that
        belongs to another object but holds for this one."""
        return []

    def extra(self, obj):
        """Further lines of the body's values and frontmatter values of a type
        (a recipe's worlds), as ``(lines, {key: value})``; none by default."""
        return [], {}

    def write(self, fields):
        spec = self.spec
        fields = dict(fields)
        if "visible_to_players" in fields:
            obj = readable_object(spec, self.user, self.id)
            write_visibility(obj, self.user, fields.pop("visible_to_players"))
            if not fields:
                return link(spec.key, id=obj.pk)
        obj = editable_object(spec, self.user, self.id)
        write_later = spec.assign(obj, fields, self.user)
        obj.save()
        write_later(obj)
        return link(spec.key, id=obj.pk)

    def upload_image(
        self, image, *, slot="main", caption="", copyright="", copyright_url=""
    ):
        spec = self.spec
        if not spec.has_image:
            raise PermissionDenied(f"A {spec.singular} has no image.")
        obj = editable_object(spec, self.user, self.id)
        slots = self.image_slots(obj)
        if slot not in slots:
            raise ValidationError(
                f"Unknown image slot '{slot}'; image_slots: {', '.join(slots)}."
            )
        holder = self.image_holder(obj, slot)
        save_image(holder, image, copyright=copyright, copyright_url=copyright_url)
        return image_url(holder.image)

    def image_slots(self, obj):
        """The image slots of ``obj``, for whoever may change it."""
        return self.spec.image_slots

    def image_holder(self, obj, slot):
        """The saved object whose image ``slot`` of ``obj`` is."""
        return obj


def object_patterns(spec, doc_class):
    """The route of ``spec``'s document, registered for :func:`object_link`."""
    OBJECT_ROUTES[spec.model] = spec.key
    return [path(f"{spec.segment}/<int:id>.md", doc_class, name=spec.key)]


def object_searcher(spec):
    """Register a searcher of ``spec``'s readable objects: name matches first,
    then matches in the text fields."""
    texts = [name for name in spec.translated if name != "name"]

    def search(ctx, query):
        objects = spec.with_category(visible_objects(spec.model, ctx.user))
        reader = Reader(ctx.user)
        inherits = issubclass(spec.model, ShowsWikiPage)
        if inherits:
            objects = objects.select_related("wiki_page__world")
        by_name = matching("name", query)
        order = f"name_{translation.get_language()}"
        yield from (
            object_entry(spec, obj, reader)
            for obj in objects.filter(by_name).order_by(order)[:30]
        )
        if not texts:
            return
        by_text = Q()
        for name in texts:
            by_text |= matching(name, query)
        if inherits:
            by_text |= Q(pk__in=inherited_text_matches(spec.model, query, reader))
        rest = objects.filter(by_text).exclude(by_name).order_by(order)[:30]
        yield from (object_entry(spec, obj, reader) for obj in rest)

    search.__name__ = f"search_{spec.segment.replace('-', '_')}"
    return searcher(search)


# The homebrew lists


def _sorted_entries(spec, objects, user):
    reader = Reader(user)
    if issubclass(spec.model, ShowsWikiPage):
        objects = objects.select_related("wiki_page__world")
    return sorted(
        (object_entry(spec, obj, reader) for obj in objects),
        key=lambda e: e.title.lower(),
    )


def create_hint(spec, where, user, kind="homebrew"):
    """What an editor writes to a list of ``spec`` ``where`` (``"for the
    campaign"``) to create a ``kind`` one (homebrew or canon)."""
    required = list(spec.required)
    choosable = {**spec.choices, **spec.many}
    choices = "".join(
        f"; {name}: {_names(choosable[name].objects(user))}"
        for name in required
        if name in choosable and choosable[name].listed
    )
    choices += "".join(
        f"; {name}: {code_names(codes)}" for name, codes in spec.codes.items()
    )
    image = " and upload its image there" if spec.has_image else ""
    article = "an" if spec.singular[0] in "aeiou" else "a"
    adding = (
        f' Add it to a character by writing {{"id": <{spec.singular} id>}} to '
        f"the character's {spec.relation} list."
        if spec.relation
        else ""
    )
    return (
        f" Write here to create a {kind} {spec.singular} {where} with the "
        f"fields of {article} {spec.singular} document ({', '.join(spec.fields)}; "
        f"required: {', '.join(required)}{choices}). The result is its path: "
        f"write it again with the other language{image}.{adding}"
        + (f" {spec.note}" if spec.note else "")
    )


class CampaignObjectsIndex(Doc):
    """``/campaigns/<slug>/<segment>/index.md``: the campaign's homebrew of
    ``spec``; its game master creates one by writing here."""

    spec = None

    def get_campaign(self):
        from apps.campaigns.models import Campaign

        campaign = get_object_or_404(Campaign, slug=self.campaign)
        if not campaign.may_view(self.user):
            raise PermissionDenied("You may not view this campaign.")
        return campaign

    def read(self):
        spec = self.spec
        campaign = self.get_campaign()
        # All of it for the game master, marked where players do not see it;
        # the rest only what players see.
        objects = spec.model.objects.homebrew_seen_by(campaign, self.user).filter(
            pk__in=visible_objects(spec.model, self.user).values("pk")
        )
        objects = spec.with_category(objects)
        if campaign.may_edit(self.user):
            objects = objects.with_player_visibility(campaign)
        intro = (
            f"Homebrew {spec.plural_name} of [{campaign.name}]"
            f"({link('campaign', slug=campaign.slug)})."
        )
        if campaign.may_edit(self.user):
            intro += create_hint(spec, "for the campaign", self.user) + (
                f" A new {spec.singular} is hidden from the players until you "
                "show it: write visible_to_players: true with it, or to its "
                "document later. " + HIDDEN_HOMEBREW_NOTE
            )
        return index(
            f"{campaign.name}: homebrew {spec.plural_name}",
            {spec.plural_name.capitalize(): _sorted_entries(spec, objects, self.user)},
            intro=intro,
        )

    def write(self, fields):
        campaign = self.get_campaign()
        if not campaign.may_edit(self.user):
            raise PermissionDenied(
                f"Only the game master may create {self.spec.plural_name} here."
            )
        # Made through the MCP, mostly for the plot (treasure, keys): hidden
        # from players until the game master shows it, like the foe list's.
        return create_object(
            self.spec,
            self.user,
            fields,
            extensions=campaign.extensions.all(),
            campaign=campaign,
            visible=False,
        )


class CharacterObjectsIndex(Doc):
    """``/characters/<slug>/homebrew-<segment>/index.md``: the homebrew of
    ``spec`` made for the character; whoever may edit it creates one here.
    It also belongs to the character's campaign, as on the sheet."""

    spec = None

    def read(self):
        spec = self.spec
        character = readable_character(self.user, self.character)
        # A character's homebrew alone has no players to hide it from; what
        # its campaign's players may not see visible_objects leaves out.
        objects = visible_objects(spec.model, self.user).filter(
            pk__in=spec.model.objects.homebrew(character=character, secrets=True)
        )
        objects = spec.with_category(objects)
        intro = (
            f"Homebrew {spec.plural_name} made for [{character.name}]"
            f"({link('character', slug=character.slug)})."
        )
        if character.may_edit(self.user):
            intro += create_hint(spec, "for the character", self.user)
        return index(
            f"{character.name}: homebrew {spec.plural_name}",
            {spec.plural_name.capitalize(): _sorted_entries(spec, objects, self.user)},
            intro=intro,
        )

    def write(self, fields):
        character = readable_character(self.user, self.character)
        if not character.may_edit(self.user):
            raise PermissionDenied(
                f"You may not create {self.spec.plural_name} for this character."
            )
        # An NPC's homebrew is plot-side material: hidden from players at
        # first, like what the game master makes for the plot.
        return create_object(
            self.spec,
            self.user,
            fields,
            extensions=character.extensions.all(),
            campaign=character.pc_or_npc_campaign,
            character=character,
            visible=not character.is_plot_character,
        )


class PlotObjectsIndex(LoreList):
    """``/plots/<id>/<segment>/index.md``: the master's plot lore of
    ``spec``; its editors create one by writing here."""

    spec = None

    def read(self):
        spec = self.spec
        plot = self.master()
        objects = spec.with_category(spec.model.objects.lore(plot))
        intro = (
            f"Plot lore {spec.plural_name} of [{plot.name}]"
            f"({link('plot', plot=plot.pk)}): the master plot's own "
            f"{spec.plural_name}. Campaigns that adopt the plot get their own "
            f"copies. Elements cannot link {spec.plural_name}; name them in the "
            "element's text."
        ) + create_hint(spec, "as plot lore", self.user)
        return index(
            f"{plot.name}: plot {spec.plural_name}",
            {spec.plural_name.capitalize(): _sorted_entries(spec, objects, self.user)},
            intro=intro,
        )

    def write(self, fields):
        plot = self.master()
        return create_object(
            self.spec, self.user, fields, extensions=lore_extensions(plot), plot=plot
        )


def homebrew_list_patterns(spec):
    """The routes of ``spec``'s homebrew lists (see ``docs.HomebrewList``),
    registered so the campaign, character and plot documents and the
    character's relation list link them: a campaign's, a character's and,
    with ``spec.lore``, a master plot's. A type is registered once, however
    often its patterns are built."""
    segment = spec.segment
    if not any(entry.model is spec.model for entry in HOMEBREW_LISTS):
        HOMEBREW_LISTS.append(
            HomebrewList(
                model=spec.model,
                segment=segment,
                singular=spec.singular,
                plural=spec.plural_name,
                lore=spec.lore,
            )
        )
    name = spec.model.__name__

    def doc_class(base, **extra):
        return type(f"{base.__name__}{name}", (base,), {"spec": spec, **extra})

    patterns = [
        path(
            f"campaigns/<slug:campaign>/{segment}/index.md",
            doc_class(CampaignObjectsIndex),
            name=f"campaign-{segment}",
        ),
        path(
            f"characters/<slug:character>/homebrew-{segment}/index.md",
            doc_class(CharacterObjectsIndex),
            name=f"character-homebrew-{segment}",
        ),
    ]
    if spec.lore:
        patterns.append(
            path(
                f"plots/<int:plot>/{segment}/index.md",
                doc_class(PlotObjectsIndex, campaign_list=f"campaign-{segment}"),
                name=f"plot-{segment}",
            )
        )
    return patterns


# The canon lists of superusers


class ExtensionObjectsIndex(Doc):
    """``/extensions/<identifier>/<segment>/index.md``: the canon of
    ``spec`` in exactly that extension (the core's list for the core). Only
    superusers read it and create canon there, as with the canon foes; for
    everyone else it does not exist. A model without extensions would be core
    content as a whole: only a mandatory extension would list it (every type
    here has extensions, spells too since magic 0020)."""

    spec = None

    def get_extension(self):
        from apps.knowledge.kinds.extensions import readable_extension

        if not self.user.is_superuser:
            raise Http404("No such document.")
        extension = readable_extension(self.user, self.identifier)
        if not self.spec.has_extensions and not extension.is_mandatory:
            core = ", ".join(
                link(f"extension-{self.spec.segment}", identifier=core.identifier)
                for core in extension.__class__.objects.filter(is_mandatory=True)
            )
            raise Http404(
                f"{self.spec.plural_name.capitalize()} have no extensions: canon "
                f"ones are core content, listed in {core or 'the core'}."
            )
        return extension

    def read(self):
        spec = self.spec
        extension = self.get_extension()
        objects = exclude_homebrew(spec.model.objects.all())
        if spec.has_extensions:
            objects = objects.filter(extensions=extension)
        objects = spec.with_category(objects)
        where = f"{extension.name} (`{extension.identifier}`)"
        intro = (
            f"Canon {spec.plural_name} in {where} alone: rules content, not "
            f"homebrew. All extensions: {link('extensions')}."
        ) + create_hint(spec, f"in {where}", self.user, kind="canon")
        if spec.has_extensions:
            intro += (
                " `extensions` (identifiers from /extensions/index.md) adds it "
                "to further extensions."
            )
        return index(
            f"{extension.name}: canon {spec.plural_name}",
            {spec.plural_name.capitalize(): _sorted_entries(spec, objects, self.user)},
            intro=intro,
        )

    def write(self, fields):
        spec = self.spec
        extension = self.get_extension()
        fields = dict(fields)
        extensions = [extension]
        if "extensions" in fields:
            if not spec.has_extensions:
                raise ValidationError(
                    f"extensions: {spec.plural_name} have no extensions"
                )
            extensions += [
                other
                for other in extension_list(fields.pop("extensions"), None, self.user)
                if other != extension
            ]
        return create_object(
            spec,
            self.user,
            fields,
            extensions=extensions,
            is_homebrew=False,
            visible=True,
        )


def canon_list_patterns(spec):
    """The route of ``spec``'s canon lists (``extension-<segment>``), once."""
    if spec.segment not in CANON_LISTS:
        CANON_LISTS.append(spec.segment)
    doc_class = type(
        f"ExtensionObjectsIndex{spec.model.__name__}",
        (ExtensionObjectsIndex,),
        {"spec": spec},
    )
    return [
        path(
            f"extensions/<str:identifier>/{spec.segment}/index.md",
            doc_class,
            name=f"extension-{spec.segment}",
        )
    ]
