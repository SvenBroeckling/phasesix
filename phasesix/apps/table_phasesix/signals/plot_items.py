"""A kept picture follows its handout or location: the GM's table shows its new name, and
that it is no longer kept once the item is gone (``meta.phasesix.plot_item``)."""

from django.db import transaction
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from taflor_server import api

from apps.plots.models import Handout, Location
from apps.table_phasesix import bridge


def _resend(item, using):
    # Read now (the delete takes the links along), sent once the change is committed.
    # robust: a failing broadcast is logged instead of failing the committed request.
    pks = list(bridge.objects_of(item).values_list("pk", flat=True))
    if pks:
        transaction.on_commit(lambda: _send(pks), using=using, robust=True)


def _send(pks):
    # Read again: the same transaction may have deleted the objects or their tables
    # (``Plot.delete_with_content``, a campaign's deletion). Those need no update.
    TableObject = bridge.object_model()
    for obj in TableObject.objects.select_related("table").filter(pk__in=pks):
        api.object_changed(obj)


@receiver(post_save, sender=Handout)
@receiver(post_save, sender=Location)
def plot_item_saved(sender, instance, created, raw=False, using=None, **kwargs):
    if created or raw:
        return
    _resend(instance, using)


@receiver(pre_delete, sender=Handout)
@receiver(pre_delete, sender=Location)
def plot_item_deleted(sender, instance, using=None, **kwargs):
    _resend(instance, using)
