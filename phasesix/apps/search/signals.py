"""Keeps the index in step with saves and deletes of the indexed models.

Indexing runs after the commit and never breaks a save: a failure is logged
and repaired by the next ``rebuild_search_index``.
"""

import logging
from functools import partial

from django.db import transaction
from django.db.models.signals import post_save, pre_delete

from apps.search import registry, service

logger = logging.getLogger(__name__)


def _reindex(model, pk):
    try:
        obj = model._default_manager.filter(pk=pk).first()
        if obj is None:
            service.remove_object(model, pk)
        else:
            service.index_object(obj)
    except Exception:
        logger.exception("Search index update of %s %s failed", model.__name__, pk)


def _remove(model, pk, dependents):
    try:
        service.remove_object(model, pk, dependents)
    except Exception:
        logger.exception("Search index removal of %s %s failed", model.__name__, pk)


def saved(sender, instance, raw=False, **kwargs):
    if raw:  # loaddata
        return
    transaction.on_commit(partial(_reindex, sender, instance.pk))


def deleted(sender, instance, **kwargs):
    # Before the delete, which clears the links of the dependents.
    dependents = service.dependents_of(instance)
    transaction.on_commit(partial(_remove, sender, instance.pk, dependents))


def _sync(provider, ids):
    try:
        service.sync(provider, ids)
    except Exception:
        logger.exception("Search index update of %s %s failed", provider.kind, ids)


def related_changed(sender, instance, raw=False, **kwargs):
    """A save or delete of a model some provider shows (a thread's post)."""
    if raw:
        return
    for provider in registry.providers():
        ids_of = provider.related.get(sender)
        if ids_of is not None:
            # The ids now: a delete clears the links to the instance before
            # ``post_delete``, so this runs before it.
            ids = [pk for pk in ids_of(instance) if pk is not None]
            transaction.on_commit(partial(_sync, provider, ids))


def connect():
    for model in {provider.model for provider in registry.providers()}:
        uid = f"search-{model._meta.label_lower}"
        post_save.connect(saved, sender=model, dispatch_uid=f"{uid}-save")
        pre_delete.connect(deleted, sender=model, dispatch_uid=f"{uid}-delete")
    related = {model for p in registry.providers() for model in p.related}
    for model in related:
        uid = f"search-related-{model._meta.label_lower}"
        post_save.connect(related_changed, sender=model, dispatch_uid=f"{uid}-save")
        pre_delete.connect(related_changed, sender=model, dispatch_uid=f"{uid}-delete")
