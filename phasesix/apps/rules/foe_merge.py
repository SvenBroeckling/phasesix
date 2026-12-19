"""Merge one foe into another (``manage.py merge_foe``, the admin's "Merge into another foe" action): the
generic ``phasesix.merge`` with the foe's rules.

* References: every foreign key to ``Foe`` (scene and plot pool links, the characters' foes and pets, table
  tokens, the ``copied_from`` of copies, and any added later), except the old foe's own rows (actions,
  features, protections and its extension, hidden world, resistance and weakness links), which go with it.
* Clashes: both foes in one scene keep the new foe's link with both counts added up (at most
  ``PlotElementFoe.MAX_COUNT``); a plot pool keeps one row. Characters' foes and pets have no clash: each keeps
  its own state.
* The old foe's wiki page moves to the new foe when it has none.
* Texts linking the old foe's page (``/rules/foes/<slug>/``) or MCP document (``/foes/<slug>.md``) link the new
  foe; table token data holds no foe ids or slugs.

The new foe keeps its own name, text, values and extensions.
"""

from django.apps import apps
from django.db.models import F
from django.db.models.functions import Least

from phasesix.merge import (
    MergeError,
    MergeResult,
    merge_objects,
    own_models,
    references,
)

__all__ = ["MergeError", "MergeResult", "foe_references", "merge_foe", "merge_options"]


def _own_rows():
    return [
        apps.get_model("rules", "FoeAction"),
        apps.get_model("rules", "FoeFeature"),
        apps.get_model("rules", "FoeProtection"),
    ]


def foe_references():
    """``(model, field)`` of every foreign key to ``Foe`` outside the foe's own rows."""
    Foe = apps.get_model("rules", "Foe")
    return references(Foe, own_models(Foe, _own_rows()))


def _add_counts(kept_pk, dropped):
    PlotElementFoe = apps.get_model("plots", "PlotElementFoe")
    PlotElementFoe.objects.filter(pk=kept_pk).update(
        count=Least(F("count") + dropped.count, PlotElementFoe.MAX_COUNT)
    )


def _move_wiki_page(old, new, result):
    Foe = type(old)
    if not old.wiki_page_id:
        return
    page = old.wiki_page
    if new.wiki_page_id is None:
        Foe.objects.filter(pk=old.pk).update(wiki_page=None)
        Foe.objects.filter(pk=new.pk).update(wiki_page=page)
        result.notes.append(f"wiki page: {page} moves to {new.slug}")
    else:
        result.notes.append(f"wiki page: {page} is unlinked ({new.slug} has its own)")


def _links(old, new):
    return [
        (old.get_absolute_url(), new.get_absolute_url()),
        (f"/foes/{old.slug}.md", f"/foes/{new.slug}.md"),
    ]


def merge_options():
    """The keyword arguments of ``phasesix.merge.merge_objects`` for foes, and their ``lookup``."""
    PlotElementFoe = apps.get_model("plots", "PlotElementFoe")
    return {
        "own": _own_rows(),
        "clash": {PlotElementFoe: _add_counts},
        "before_delete": _move_wiki_page,
        "links": _links,
        "label": lambda foe: foe.slug,
        "lookup": "slug",
    }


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
    options = merge_options()
    options.pop("lookup")
    return merge_objects(old, new, dry_run=dry_run, found=foe_references(), **options)
