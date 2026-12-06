"""The 3D props a table offers (``PhaseSixHost.table_props``): those of its campaign's or
plot's world, epoch and extensions, and the core's, through ``table_links.PropExtension``.
A prop of no extension is offered nowhere, as before the switch."""

from django.db.models import Q

from apps.rules.models import Extension
from apps.table_links.models import PropExtension


def extensions_of(scope):
    """The extensions of a ``bridge.Scope``'s campaign or plot: world, epoch and its own
    extensions (the core comes in ``props_for``)."""
    record = scope.record
    if record is None:
        return Extension.objects.none()
    ids = [record.world_extension_id, record.epoch_extension_id]
    ids += record.extensions.values_list("pk", flat=True)
    return Extension.objects.filter(pk__in=[pk for pk in ids if pk is not None])


def props_for(scope, props):
    """``props`` (the active props, a queryset) limited to those ``scope`` offers."""
    if not scope.exists:
        return props.none()
    linked = PropExtension.objects.filter(
        Q(extension__in=extensions_of(scope)) | Q(extension__is_mandatory=True)
    ).values("prop")
    return props.filter(pk__in=linked)
