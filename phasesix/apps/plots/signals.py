"""Keep a plot's foe pool (``Plot.foes``) holding every foe its elements link.

Linking a foe to an element adds it to the pool, however it is linked
(``element.foes.add``, ``foe.plotelement_set.add``, ``PlotElementFoe.objects.create``).
Unlinking keeps it in the pool, unassigned. ``bulk_create`` of links sends no
signal: ``Plot.clone`` copies the pool itself.
"""

from django.db.models.signals import m2m_changed, post_save
from django.dispatch import receiver

from apps.plots.models import PlotElement, PlotElementFoe, PlotFoe


def add_to_pool(pairs):
    """Put ``(plot_id, foe_id)`` pairs into the pools that lack them."""
    PlotFoe.objects.bulk_create(
        (PlotFoe(plot_id=plot_id, foe_id=foe_id) for plot_id, foe_id in set(pairs)),
        ignore_conflicts=True,
    )


@receiver(m2m_changed, sender=PlotElementFoe)
def pool_linked_foes(sender, instance, action, reverse, pk_set, **kwargs):
    if action != "post_add" or not pk_set:
        return
    if reverse:
        # foe.plotelement_set.add(*elements)
        plot_ids = PlotElement.objects.filter(pk__in=pk_set).values_list(
            "plot_id", flat=True
        )
        add_to_pool((plot_id, instance.pk) for plot_id in plot_ids)
    else:
        add_to_pool((instance.plot_id, foe_id) for foe_id in pk_set)


@receiver(post_save, sender=PlotElementFoe)
def pool_created_link(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        plot_id = PlotElement.objects.filter(pk=instance.plotelement_id).values_list(
            "plot_id", flat=True
        )[0]
        add_to_pool([(plot_id, instance.foe_id)])
