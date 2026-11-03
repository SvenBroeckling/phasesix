"""Copy homebrew to a new owner and point a plot's references at the copies.

A master's plot lore (``Plot.lore``) is the master's alone. A campaign that
adopts the master gets its own copies (``Plot.clone``), and mastering or the
"Canon from this plot" panel copy campaign homebrew into lore. Both run the
same two steps:

- ``copy_homebrew(objects, campaign=... | plot=...)`` copies each object,
  with its child rows (``CHILD_ROWS``), its many-to-many links and its
  translated columns, as homebrew of the new owner. Images and files are
  shared by path. References between the copied objects (a lineage's
  template, a recipe's lore ingredient) point at the copies too.
- ``repoint(mapping, plot=..., npcs=..., tables=...)`` points what a plot,
  its NPCs and its tables link at the copies: element foes, every relation
  of ``apps.plots.canon.NPC_RELATIONS`` (lineage, gear, spells, pets, ...)
  and table tokens.

Nothing is deleted; the originals stay with their owner.
"""

import uuid

from django.db import models, transaction
from django.db.models import Case, Value, When

from apps.characters.models import Character
from apps.homebrew.models import has_lore, make_lore
from apps.plots.canon import NPC_RELATIONS

#: Rows that belong to an object and are copied with it, by reverse accessor.
#: Child models that are homebrew themselves (``FoeAction``, ``Chapter``)
#: are only copied with their parent, never on their own.
CHILD_ROWS = {
    "armory.weapon": ("weaponkeyword_set",),
    "armory.riotgear": ("riotgearmodifier_set", "riotgearprotection_set"),
    "body_modifications.bodymodification": (
        "bodymodificationsocketlocation_set",
        "bodymodificationmodifier_set",
    ),
    "horror.quirk": ("quirkmodifier_set",),
    "pantheon.priestaction": ("priestactionroll_set",),
    "potions.recipe": ("recipeingredient_set",),
    "rulebook.book": ("chapter_set",),
    "rules.foe": ("foeaction_set",),
    "rules.template": ("templatemodifier_set", "templaterequirement_set"),
    "vehicles.vehicle": ("vehiclemountpoint_set",),
}


def child_models():
    """The models whose rows ``CHILD_ROWS`` copies with their parents."""
    from django.apps import apps

    children = set()
    for label, accessors in CHILD_ROWS.items():
        model = apps.get_model(label)
        for accessor in accessors:
            children.add(_child_relation(model, accessor).related_model)
    return children


def _child_relation(model, accessor):
    for relation in model._meta.related_objects:
        if relation.get_accessor_name() == accessor:
            return relation
    raise LookupError(f"{model._meta.label} has no {accessor}")


def _unique_value(field, value):
    """A fresh value for a unique field of a copy."""
    if field.is_relation:
        # A one-to-one link (a foe's wiki page) stays with the original.
        return None
    if field.name == "slug":
        # The model makes a new unique slug on save.
        return ""
    suffix = uuid.uuid4().hex[:8]
    keep = (field.max_length or 40) - len(suffix) - 1
    return f"{(value or '')[:keep]}-{suffix}"


def _new_row(obj, ids):
    """An unsaved copy of ``obj``.

    Foreign keys to objects that are copied too (``ids``: ``{model: {old
    pk: new pk}}``) point at their copies; unique fields get fresh values.
    """
    model = type(obj)
    copy = model()
    for field in model._meta.concrete_fields:
        if field.primary_key:
            continue
        value = getattr(obj, field.attname)
        if field.is_relation and value is not None:
            value = ids.get(field.related_model, {}).get(value, value)
        if field.unique and value not in (None, ""):
            value = _unique_value(field, value)
        setattr(copy, field.attname, value)
    return copy


def _save_row(obj, copy, ids):
    """Save ``copy`` and give it the many-to-many links of ``obj``."""
    copy.save()
    for field in type(obj)._meta.many_to_many:
        if not field.remote_field.through._meta.auto_created:
            continue  # Through rows are child rows (CHILD_ROWS).
        targets = getattr(obj, field.name).values_list("pk", flat=True)
        mapped = ids.get(field.related_model, {})
        getattr(copy, field.name).set([mapped.get(pk, pk) for pk in targets])
    return copy


def _give_to(copy, campaign, plot):
    """Make the unsaved ``copy`` homebrew of ``campaign`` or lore of ``plot``."""
    if plot is not None:
        make_lore(copy, plot, save=False)
        return
    copy.is_homebrew = True
    copy.homebrew_campaign = campaign
    copy.homebrew_character = None
    copy.homebrew_plot = None


def copy_homebrew(objects, *, campaign=None, plot=None):
    """Copy ``objects`` as homebrew of ``campaign`` or as lore of ``plot``.

    Returns ``{original: copy}``. Each copy keeps its texts in every
    language, its images and files (by path) and its many-to-many links;
    its child rows (``CHILD_ROWS``) are copied with it, homebrew ones (a
    foe's actions) for the new owner as well. Links between the copied
    objects point at the copies. ``plot`` must be a master (``make_lore``).
    Child models among ``objects`` are left out: they come with their
    parents.
    """
    if (campaign is None) == (plot is None):
        raise ValueError("Copy homebrew to either a campaign or a plot")
    children = child_models()
    objects = [obj for obj in objects if type(obj) not in children]
    mapping = {}
    ids = {}
    with transaction.atomic():
        for obj in objects:
            copy = _new_row(obj, ids)
            copy.keep_as_homebrew = False
            _give_to(copy, campaign, plot)
            mapping[obj] = _save_row(obj, copy, ids)
            ids.setdefault(type(obj), {})[obj.pk] = copy.pk
        # Copies made before the objects they link: point them at the copies.
        for copy in mapping.values():
            fields = [
                field
                for field in type(copy)._meta.concrete_fields
                if field.is_relation
                and getattr(copy, field.attname) in ids.get(field.related_model, {})
            ]
            for field in fields:
                old = getattr(copy, field.attname)
                setattr(copy, field.attname, ids[field.related_model][old])
            if fields:
                copy.save(update_fields=[field.name for field in fields])
        for obj, copy in mapping.items():
            _copy_children(obj, copy, ids, campaign, plot)
    return mapping


def _copy_children(obj, copy, ids, campaign, plot):
    for accessor in CHILD_ROWS.get(obj._meta.label_lower, ()):
        parent_field = _child_relation(type(obj), accessor).field
        for row in getattr(obj, accessor).all():
            row_copy = _new_row(row, ids)
            setattr(row_copy, parent_field.attname, copy.pk)
            if has_lore(type(row)) and row.is_homebrew:
                _give_to(row_copy, campaign, plot)
            _save_row(row, row_copy, ids)


def _case(field, pairs):
    return Case(
        *(When(**{field: old}, then=Value(new)) for old, new in pairs.items()),
        output_field=models.IntegerField(),
    )


def _update(queryset, field, pairs):
    """Point ``field`` of ``queryset`` rows from the old pks of ``pairs`` to the new."""
    if not pairs:
        return 0
    return queryset.filter(**{f"{field}__in": list(pairs)}).update(
        **{field: _case(field, pairs)}
    )


def _pk_pairs(mapping):
    """``{model: {original pk: copy pk}}``."""
    pairs = {}
    for original, copy in mapping.items():
        pairs.setdefault(type(original), {})[original.pk] = copy.pk
    return pairs


def repoint(mapping, *, plot=None, npcs=None, tables=()):
    """Point what ``plot``, ``npcs`` and ``tables`` link at the copies.

    ``mapping`` is ``{original: copy}`` from ``copy_homebrew``. That covers
    the foes of ``plot``'s elements, every relation of ``NPC_RELATIONS`` of
    the ``npcs`` (a queryset or ids of characters; their lineage, gear,
    spells, pets, contacts' occupations, ...) and the foe tokens of
    ``tables``.
    """
    from apps.plots.models import PlotElementFoe
    from apps.rules.models import Foe
    from apps.table.models import TableObject

    pairs = _pk_pairs(mapping)
    if not pairs:
        return
    with transaction.atomic():
        foes = pairs.get(Foe, {})
        if plot is not None:
            _update(
                PlotElementFoe.objects.filter(plotelement__plot=plot), "foe_id", foes
            )
        if npcs is not None:
            npc_ids = list(
                npcs.values_list("pk", flat=True)
                if hasattr(npcs, "values_list")
                else npcs
            )
            for path in NPC_RELATIONS:
                _repoint_npc_relation(path, npc_ids, pairs)
        if tables:
            _update(TableObject.objects.filter(table__in=tables), "foe_id", foes)


def _repoint_npc_relation(path, npc_ids, pairs):
    names = path.split("__")
    if len(names) == 1:
        field = Character._meta.get_field(names[0])
        _update(
            Character.objects.filter(pk__in=npc_ids),
            field.attname,
            pairs.get(field.related_model, {}),
        )
        return
    relation = Character._meta.get_field(names[0])
    model = relation.related_model
    field = model._meta.get_field(names[1])
    _update(
        model.objects.filter(**{f"{relation.field.name}__in": npc_ids}),
        field.attname,
        pairs.get(field.related_model, {}),
    )


def adopt_lore(master, clone, campaign, npcs):
    """Give ``campaign`` its own copies of ``master``'s lore; return the mapping.

    The adopting ``clone`` of the master and its ``npcs`` link the copies
    afterwards. Tables copied later pass the mapping to ``repoint``
    (``apps.table.cloning.clone_table``).
    """
    lore = [obj for queryset in master.lore().values() for obj in queryset]
    mapping = copy_homebrew(lore, campaign=campaign)
    repoint(mapping, plot=clone, npcs=npcs)
    return mapping
