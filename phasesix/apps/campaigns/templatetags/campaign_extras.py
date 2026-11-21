from django.template import Library
from django.urls import reverse

from apps.campaigns.foe_campaigns import foe_campaigns
from apps.campaigns.getting_started import GettingStarted
from apps.campaigns.ws_rooms import room_url
from apps.worlds import resolve

register = Library()


@register.simple_tag
def may_add_foe_to_campaign(user, world, foe):
    """Whether the "Add to campaign" picker of ``foe`` on a wiki page of
    ``world`` has a campaign to offer ``user`` (``foe_campaigns``)."""
    return foe_campaigns(user, world, foe).exists()


@register.simple_tag
def menu_campaigns(user):
    """The campaigns the user menu lists: those ``user`` runs, without the ones
    they archived."""
    return user.campaign_set.not_archived_by(user)


@register.simple_tag
def campaign_world(campaign, user):
    """The world the campaign is set in, if ``user`` may open its page."""
    world = resolve.campaign_world(campaign)
    if world is None or not world.slug or not world.may_view(user):
        return None
    return world


@register.simple_tag(takes_context=True)
def ws_room_url(context, room_name):
    """The room's socket on the host of this page (see ``ws_rooms.room_url``)."""
    return room_url(context["request"], room_name)


@register.simple_tag(takes_context=True)
def invite_url(context, campaign):
    """The campaign's invite link on the host of this page."""
    return context["request"].build_absolute_uri(
        reverse(
            "campaigns:detail",
            kwargs={"slug": campaign.slug, "hash": campaign.campaign_hash},
        )
    )


@register.simple_tag
def getting_started(campaign):
    return GettingStarted(campaign)


@register.simple_tag
def session_zero(campaign):
    """The session zero checklist of ``campaign``: ``points`` as
    ``[(SessionZeroPoint, done)]``, and the ``done`` and ``total`` counts."""
    points = campaign.session_zero_checklist()
    return {
        "points": points,
        "done": sum(1 for _point, done in points if done),
        "total": len(points),
    }


@register.filter
def int_with_sign(value):
    return f"{int(value):+}"


@register.simple_tag(takes_context=True)
def create_campaign_url(context):
    return reverse("campaigns:create")
