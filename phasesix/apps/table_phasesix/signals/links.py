"""Kept plot items follow a duplicated table object (``api.objects_duplicated``)."""

from django.dispatch import receiver
from taflor_server import api

from apps.table_links.models import ObjectLink
from apps.table_phasesix import bridge


@receiver(api.objects_duplicated)
def copy_plot_item_links(sender, table, copies, **kwargs):
    """A copy of an image kept as a handout or location is that handout or location too.
    Tokens need nothing: the core copies their ``source``. ``bulk_create`` sends no
    ``post_save``, so the table memos are dropped here (``bridge.table_records_changed``)."""
    links = {
        link.table_object_id: link
        for link in ObjectLink.objects.filter(
            table_object__in=[original.pk for original, _copy in copies]
        )
    }
    ObjectLink.objects.bulk_create(
        ObjectLink(
            table_object=copy,
            handout_id=links[original.pk].handout_id,
            location_id=links[original.pk].location_id,
        )
        for original, copy in copies
        if original.pk in links
    )
    if links:
        bridge.table_records_changed()
