from django import template

from apps.campaigns.own_worlds import may_start_campaign_in

register = template.Library()


@register.simple_tag(takes_context=True)
def may_adopt_plot(context, plot):
    """Whether the user may start a campaign from the master ``plot``: not if
    it is set in another user's private or inactive master world."""
    return may_start_campaign_in(plot.world_extension, context["request"].user)
