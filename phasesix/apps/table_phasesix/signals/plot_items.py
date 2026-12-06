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
    objects = list(bridge.objects_of(item))
    if objects:
        transaction.on_commit(
            lambda: [api.object_changed(obj) for obj in objects], using=using
        )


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
