from django.template import Library
from django.urls import reverse

from apps.campaigns.getting_started import GettingStarted
from apps.campaigns.models import Campaign
from apps.campaigns.ws_rooms import room_url

register = Library()


@register.simple_tag(takes_context=True)
def user_campaigns(context, user):
    campaigns = Campaign.objects.for_world(context["request"].world)
    return campaigns.filter(created_by=user)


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


@register.filter
def int_with_sign(value):
    return f"{int(value):+}"


@register.simple_tag(takes_context=True)
def create_campaign_url(context):
    return reverse("campaigns:create")
