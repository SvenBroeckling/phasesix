"""Merge one foe into another: everything that points at the old foe points at
the new one, then the old foe is deleted (``manage.py merge_foe``, the admin's
"Merge into another foe" action).

The references are found by introspection: every foreign key to ``Foe`` of
every model (scene and plot pool links, the characters' foes and pets, table
tokens, the ``copied_from`` of copies, and any added later), except the old
foe's own rows (actions, features, protections), which go with it. Text and
JSON fields hold no foe ids or slugs (wiki links name wiki pages; table data
holds a token's own health and protection).

A link that would exist twice (both foes in one scene, one plot pool) is a
clash: the scene keeps the new foe's link with both counts added up (at most
``PlotElementFoe.MAX_COUNT``), the pool keeps one row. The old foe's wiki page
moves to the new foe when it has none. Before the delete, a collector checks
that the delete takes only the old foe's own rows; anything else aborts the
merge. All of it is one transaction; a dry run rolls it back.

The new foe keeps its own name, text, values and extensions.
"""

from collections import Counter
from dataclasses import dataclass, field

from django.apps import apps
from django.db import DEFAULT_DB_ALIAS, models, transaction
from django.db.models import F
from django.db.models.deletion import Collector
from django.db.models.functions import Least


class MergeError(Exception):
    pass


class _DryRun(Exception):
    pass


@dataclass
class MergeResult:
    old: str
    new: str
    dry_run: bool
    # "app.Model.field" -> rows pointed at the new foe.
    repointed: Counter = field(default_factory=Counter)
    # "app.Model.field" -> rows of the old foe dropped because the new foe
    # already had the same link.
    merged: Counter = field(default_factory=Counter)
    wiki_page: str = ""
    deleted: Counter = field(default_factory=Counter)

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
        if self.wiki_page:
            out.append(f"  wiki page: {self.wiki_page}")
        out.append(
            f"  {say('delete')} {self.old} with "
            + ", ".join(f"{n} {label}" for label, n in sorted(self.deleted.items()))
        )
        return out


def _own_models():
    Foe = apps.get_model("rules", "Foe")
    return {
        apps.get_model("rules", "FoeAction"),
        apps.get_model("rules", "FoeFeature"),
        apps.get_model("rules", "FoeProtection"),
        Foe,
        *(
            Foe._meta.get_field(name).remote_field.through
            for name in ("extensions", "resistances", "weaknesses")
        ),
    }


def foe_references():
    """``(model, field)`` of every foreign key to ``Foe`` outside the foe's own rows."""
    Foe = apps.get_model("rules", "Foe")
    own = _own_models() - {Foe}
    references = []
    for model in apps.get_models(include_auto_created=True):
        if model in own:
            continue
        for model_field in model._meta.local_concrete_fields:
            if (
                model_field.is_relation
                and (model_field.many_to_one or model_field.one_to_one)
                and model_field.related_model is Foe
            ):
                references.append((model, model_field))
    return references


def _unique_sets(model, field_name):
    """The other fields of each unconditional unique set with ``field_name``."""
    sets = [tuple(names) for names in model._meta.unique_together]
    sets += [
        tuple(constraint.fields)
        for constraint in model._meta.constraints
        if isinstance(constraint, models.UniqueConstraint)
        and constraint.fields
        and constraint.condition is None
    ]
    return [
        [model._meta.get_field(name).attname for name in names if name != field_name]
        for names in sets
        if field_name in names
    ]


def _merge_clash(model, keep, drop):
    """Before ``drop`` (the old foe's link) goes: what it adds to ``keep``."""
    PlotElementFoe = apps.get_model("plots", "PlotElementFoe")
    if model is PlotElementFoe:
        model.objects.filter(pk=keep).update(
            count=Least(F("count") + drop.count, PlotElementFoe.MAX_COUNT)
        )


def _repoint(model, model_field, old, new, result):
    label = f"{model._meta.label}.{model_field.name}"
    column = model_field.attname
    rows = model.objects.filter(**{column: old.pk})
    if model is type(old):
        rows = rows.exclude(pk__in=[old.pk, new.pk])
    for others in _unique_sets(model, model_field.name):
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
                _merge_clash(model, kept[key], row)
                row.delete()
                result.merged[label] += 1
    result.repointed[label] += rows.update(**{column: new.pk})


def merge_foe(old, new, dry_run=False):
    """Merge foe ``old`` into foe ``new`` (instances or slugs); returns a
    ``MergeResult``. Raises ``MergeError`` for an unknown slug, the same foe
    twice, or a delete that would take more than the old foe's own rows."""
    Foe = apps.get_model("rules", "Foe")
    found = []
    for foe in (old, new):
        if not isinstance(foe, Foe):
            slug, foe = foe, Foe.objects.filter(slug=foe).first()
            if foe is None:
                raise MergeError(f"no foe with the slug '{slug}'")
        found.append(foe)
    old, new = found
    if old.pk == new.pk:
        raise MergeError("a foe cannot be merged into itself")
    result = MergeResult(old=old.slug, new=new.slug, dry_run=dry_run)
    try:
        with transaction.atomic():
            for model, model_field in foe_references():
                _repoint(model, model_field, old, new, result)
            old.refresh_from_db()
            if old.wiki_page_id:
                page = old.wiki_page
                if new.wiki_page_id is None:
                    Foe.objects.filter(pk=old.pk).update(wiki_page=None)
                    Foe.objects.filter(pk=new.pk).update(wiki_page=page)
                    result.wiki_page = f"{page} moves to {new.slug}"
                else:
                    result.wiki_page = f"{page} is unlinked ({new.slug} has its own)"
            old.refresh_from_db()
            collector = Collector(using=DEFAULT_DB_ALIAS)
            collector.collect([old])
            own = _own_models()
            foreign = {
                model._meta.label
                for model, instances in collector.data.items()
                if model not in own and instances
            } | {
                qs.model._meta.label
                for qs in collector.fast_deletes
                if qs.model not in own and qs.exists()
            }
            if foreign:
                raise MergeError(
                    f"deleting {old.slug} would also delete rows of "
                    f"{', '.join(sorted(foreign))}"
                )
            _count, per_model = old.delete()
            result.deleted.update(
                {label.split(".")[-1]: n for label, n in per_model.items() if n}
            )
            if dry_run:
                raise _DryRun
    except _DryRun:
        pass
    return result
