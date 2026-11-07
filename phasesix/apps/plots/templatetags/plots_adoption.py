from django import template

from apps.campaigns.own_worlds import may_start_campaign_in
from apps.worlds.resolve import extension_world

register = template.Library()


@register.simple_tag(takes_context=True)
def may_adopt_plot(context, plot):
    """Whether the user may start a campaign from the master ``plot``: not if
    it is set in another user's private or inactive master world."""
    return may_start_campaign_in(plot.world_extension, context["request"].user)


@register.simple_tag
def master_plot_world(plot):
    """The world of the master ``plot``'s world extension, or None."""
    return extension_world(plot.world_extension_id)
