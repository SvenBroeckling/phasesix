"""Keeps the index in step with saves and deletes of the indexed models.

Indexing runs after the commit and never breaks a save: a failure is logged
and repaired by the next ``rebuild_search_index``.
"""

import logging
from functools import partial

from django.db import transaction
from django.db.models.signals import post_delete, post_save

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


def _remove(model, pk):
    try:
        service.remove_object(model, pk)
    except Exception:
        logger.exception("Search index removal of %s %s failed", model.__name__, pk)


def saved(sender, instance, raw=False, **kwargs):
    if raw:  # loaddata
        return
    transaction.on_commit(partial(_reindex, sender, instance.pk))


def deleted(sender, instance, **kwargs):
    transaction.on_commit(partial(_remove, sender, instance.pk))


def connect():
    for model in {provider.model for provider in registry.providers()}:
        uid = f"search-{model._meta.label_lower}"
        post_save.connect(saved, sender=model, dispatch_uid=f"{uid}-save")
        post_delete.connect(deleted, sender=model, dispatch_uid=f"{uid}-delete")
