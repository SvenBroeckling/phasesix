"""Merge one object into another of the same model: everything that points at the old object points at the new
one, then the old object is deleted (``manage.py merge_objects <app.Model> <old> <new>``; ``merge_foe`` and the
admin's "merge into" actions build on it).

**References** are found by introspection: every foreign key to the model in every model, the through tables of
other models' many-to-many fields included (they are models with a foreign key too), except the old object's own
rows, which go with it: the through rows of its own many-to-many fields (its extensions) and the models a caller
names (a foe's actions). A copy's ``copied_from`` points at the new object. Rows of the old object itself (its
other self-links) are left alone.

**Clashes:** a link that would exist twice, by a unique set of the database (``unique_together``, an unconditional
``UniqueConstraint``) or by one a caller names (``unique``, e.g. one ingredient row per recipe), keeps the new
object's row; the old row goes, after an optional ``clash`` callback per model added it to the kept one (sum the
counts or quantities).

**Text links:** text fields of the project's apps that link the old object's site page or MCP document are
rewritten to the new one (an MCP path only where a path starts, so ``/characters/x/items/205.md``, a character's
item row, is not the item ``/items/205.md``) (history in reversion and the admin log stays as it was; the search index follows the
delete).

Before the delete a collector checks that it takes only the old object's own rows; anything else aborts. All of
it is one transaction; a dry run does the real work and rolls it back, so its counts are exact and nothing stays.
The new object keeps its own name, text, values and extensions.
"""

import re
from collections import Counter
from dataclasses import dataclass, field

from django.apps import apps
from django.db import DEFAULT_DB_ALIAS, models, transaction
from django.db.models import F, Func, Value
from django.db.models.deletion import Collector
from django.db.models.functions import Replace


class MergeError(Exception):
    pass


class _DryRun(Exception):
    pass


#: Apps whose text is history or derived, never rewritten.
TEXT_EXCLUDED_APPS = {
    "admin",
    "reversion",
    "search",
    "sessions",
    "contenttypes",
    "auth",
}


@dataclass
class MergeResult:
    old: str
    new: str
    dry_run: bool
    # "app.Model.field" -> rows pointed at the new object.
    repointed: Counter = field(default_factory=Counter)
    # "app.Model.field" -> rows of the old object dropped because the new one
    # already had the same link.
    merged: Counter = field(default_factory=Counter)
    # "app.Model.field" -> text values whose links to the old object were rewritten.
    links: Counter = field(default_factory=Counter)
    notes: list = field(default_factory=list)
    deleted: Counter = field(default_factory=Counter)

    @property
    def wiki_page(self):
        """The foe merge's note on the wiki page (kept for its callers)."""
        return next(
            (note for note in self.notes if note.startswith("wiki page: ")), ""
        )[len("wiki page: ") :]

    def lines(self):
        verb = "would" if self.dry_run else ""

        def say(text):
            return f"{verb} {text}".strip() if verb else text

        out = [f"{self.old} -> {self.new}{' (dry run)' if self.dry_run else ''}"]
        for label in sorted(set(self.repointed) | set(self.merged)):
            out.append(
                f"  {label}: {say('repoint')} {self.repointed[label]}"
                + (
                    f", {say('merge')} {self.merged[label]} clashing"
                    if self.merged[label]
                    else ""
                )
            )
        if not self.repointed and not self.merged:
            out.append("  no references")
        for label in sorted(self.links):
            out.append(f"  {label}: {say('rewrite')} links in {self.links[label]}")
        out.extend(f"  {note}" for note in self.notes)
        out.append(
            f"  {say('delete')} {self.old} with "
            + ", ".join(f"{n} {label}" for label, n in sorted(self.deleted.items()))
        )
        return out


def own_models(model, extra=()):
    """The old object's own rows: the model, the through tables of its own
    many-to-many fields, and ``extra``."""
    return {
        model,
        *(m2m.remote_field.through for m2m in model._meta.many_to_many),
        *extra,
    }


def references(model, own=None):
    """``(model, field)`` of every foreign key to ``model`` outside its own rows."""
    own = (own or own_models(model)) - {model}
    found = []
    for other in apps.get_models(include_auto_created=True):
        if other in own:
            continue
        for model_field in other._meta.local_concrete_fields:
            if (
                model_field.is_relation
                and (model_field.many_to_one or model_field.one_to_one)
                and model_field.related_model is model
            ):
                found.append((other, model_field))
    return found


def unique_sets(model, field_name, extra=()):
    """The other fields (attnames) of each unconditional unique set with
    ``field_name``, the database's and the ``extra`` ones (tuples of names)."""
    sets = [tuple(names) for names in model._meta.unique_together]
    sets += [
        tuple(constraint.fields)
        for constraint in model._meta.constraints
        if isinstance(constraint, models.UniqueConstraint)
        and constraint.fields
        and constraint.condition is None
    ]
    sets += [tuple(names) for names in extra]
    return [
        [model._meta.get_field(name).attname for name in names if name != field_name]
        for names in sets
        if field_name in names
    ]


def _repoint(model, model_field, old, new, result, *, unique, clash):
    label = f"{model._meta.label}.{model_field.name}"
    column = model_field.attname
    rows = model.objects.filter(**{column: old.pk})
    if model is type(old):
        rows = rows.exclude(pk__in=[old.pk, new.pk])
    for others in unique_sets(model, model_field.name, unique.get(model, ())):
        if not others:
            continue
        kept = {
            tuple(values[1:]): values[0]
            for values in model.objects.filter(**{column: new.pk}).values_list(
                "pk", *others
            )
        }
        if not kept:
            continue
        for row in rows:
            key = tuple(getattr(row, name) for name in others)
            if key in kept:
                if model in clash:
                    clash[model](kept[key], row)
                row.delete()
                result.merged[label] += 1
    result.repointed[label] += rows.update(**{column: new.pk})


#: The result's label of the table tokens a merge points to the new record.
TOKENS_LABEL = "table.TableObject.source"


def _repoint_tokens(old, new, result):
    """Table tokens link a character, foe, pet or vehicle by their ``source``, not by a
    foreign key, so ``references`` doesn't find them: point them to ``new``."""
    from apps.table_phasesix import bridge

    kind = bridge.kind_of(old)
    if kind is None:
        return
    changed = bridge.repoint(kind, {old.pk: new.pk})
    if changed:
        result.repointed[TOKENS_LABEL] += changed


def link_texts(obj):
    """The paths that link ``obj`` in texts: its site page and its MCP document."""
    texts = []
    if hasattr(obj, "get_absolute_url"):
        try:
            texts.append(obj.get_absolute_url())
        except Exception:  # noqa: BLE001 (no page for this object)
            pass
    try:
        from apps.knowledge.kinds.rules_objects import object_link

        path = object_link(obj)
    except ImportError:
        path = None
    if path:
        texts.append(path)
    return [text for text in texts if text]


#: What may stand right before an MCP document path for it to be a whole path: the
#: text's start or anything but a path character. ``/characters/x/items/205.md``
#: (a character's item row) is not the item document ``/items/205.md``.
PATH_START = r"(^|[^\w/.-])"


def _rewrite(rows, name, old_text, new_text):
    """Replace ``old_text`` by ``new_text`` in the field ``name`` of ``rows``;
    returns the pks of the rows it changed. An MCP document path (``.md``) only
    where a path starts (``PATH_START``); a site URL anywhere (also in a full
    URL)."""
    if old_text.endswith(".md"):
        pattern = PATH_START + re.escape(old_text)
        rows = rows.filter(**{f"{name}__regex": pattern})
        replacement = Func(
            F(name),
            Value(pattern),
            Value(r"\1" + new_text.replace("\\", "\\\\")),
            Value("g"),
            function="REGEXP_REPLACE",
            output_field=models.TextField(),
        )
    else:
        rows = rows.filter(**{f"{name}__contains": old_text})
        replacement = Replace(F(name), Value(old_text), Value(new_text))
    pks = set(rows.values_list("pk", flat=True))
    if pks:
        rows.model.objects.filter(pk__in=pks).update(**{name: replacement})
    return pks


def _rewrite_links(pairs, result):
    """Rewrite ``(old text, new text)`` in the text fields of the project's apps."""
    for model in apps.get_models():
        if (
            model._meta.app_label in TEXT_EXCLUDED_APPS
            or not model.__module__.startswith("apps.")
        ):
            continue
        for model_field in model._meta.concrete_fields:
            if not isinstance(model_field, models.TextField):
                continue
            name = model_field.attname
            touched = set()
            for old_text, new_text in pairs:
                touched |= _rewrite(model.objects.all(), name, old_text, new_text)
            if touched:
                result.links[f"{model._meta.label}.{name}"] += len(touched)


def merge_objects(
    old,
    new,
    *,
    dry_run=False,
    own=(),
    unique=None,
    clash=None,
    before_delete=None,
    found=None,
    links=None,
    label=str,
):
    """Merge ``old`` into ``new`` (two objects of one model); returns a ``MergeResult``.

    ``own``: further models of the old object's own rows (deleted with it). ``unique``: ``{model: [(field
    names), ...]}`` clash sets beyond the database's. ``clash``: ``{model: callback(kept pk, dropped row)}``.
    ``before_delete(old, new, result)`` runs after the repointing. ``found``: the ``(model, field)`` references
    (default: :func:`references`). ``links``: ``(old text, new text)`` pairs to rewrite, or a callable of
    ``(old, new)`` giving them (default: the site page and MCP document, :func:`link_texts`). ``label(obj)`` names the objects in the result.

    Raises ``MergeError`` for two different models, the same object twice, or a delete that would take more
    than the old object's own rows."""
    model = type(old)
    if type(new) is not model:
        raise MergeError(
            f"{model._meta.label} and {type(new)._meta.label} cannot be merged"
        )
    if old.pk == new.pk:
        raise MergeError(f"a {model._meta.verbose_name} cannot be merged into itself")
    unique = unique or {}
    clash = clash or {}
    own_set = own_models(model, own)
    if found is None:
        found = references(model, own_set)
    if links is None:
        links = list(zip(link_texts(old), link_texts(new), strict=False))
    elif callable(links):
        links = links(old, new)
    result = MergeResult(old=label(old), new=label(new), dry_run=dry_run)
    try:
        with transaction.atomic():
            for other, model_field in found:
                _repoint(
                    other, model_field, old, new, result, unique=unique, clash=clash
                )
            _repoint_tokens(old, new, result)
            _rewrite_links([(a, b) for a, b in links if a != b], result)
            old.refresh_from_db()
            if before_delete is not None:
                before_delete(old, new, result)
                old.refresh_from_db()
            collector = Collector(using=DEFAULT_DB_ALIAS)
            collector.collect([old])
            foreign = {
                other._meta.label
                for other, instances in collector.data.items()
                if other not in own_set and instances
            } | {
                qs.model._meta.label
                for qs in collector.fast_deletes
                if qs.model not in own_set and qs.exists()
            }
            if foreign:
                raise MergeError(
                    f"deleting {label(old)} would also delete rows of "
                    f"{', '.join(sorted(foreign))}"
                )
            _count, per_model = old.delete()
            result.deleted.update(
                {name.split(".")[-1]: n for name, n in per_model.items() if n}
            )
            if dry_run:
                raise _DryRun
    except _DryRun:
        pass
    return result


def model_for(model_label):
    """The model of ``app.Model``."""
    try:
        return apps.get_model(model_label)
    except (LookupError, ValueError) as error:
        raise MergeError(f"no model '{model_label}'") from error


def resolve(model, value, *, field="pk"):
    """The object of ``model`` whose ``field`` is ``value``."""
    lookup = value
    if field == "pk":
        try:
            lookup = int(value)
        except (TypeError, ValueError):
            raise MergeError(f"'{value}' is not an id") from None
    obj = model._default_manager.filter(**{field: lookup}).first()
    if obj is None:
        raise MergeError(f"no {model._meta.label} with the {field} '{value}'")
    return obj


#: The module of each model with its own merge rules: its ``merge_options()``
#: gives keyword arguments of :func:`merge_objects` (not ``dry_run``), and
#: ``lookup``, the field the command finds the objects by (default: the id).
OPTION_MODULES = {
    "rules.Foe": "apps.rules.foe_merge",
    "armory.Item": "apps.armory.item_merge",
}


def options_for(model):
    """The merge rules of ``model`` (``OPTION_MODULES``), ``{}`` without own rules."""
    import importlib

    module = OPTION_MODULES.get(model._meta.label)
    if module is None:
        return {}
    return importlib.import_module(module).merge_options()
