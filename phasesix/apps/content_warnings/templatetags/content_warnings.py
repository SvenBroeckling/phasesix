"""Content warnings on pages: the plain label list of a plot or campaign and
the campaign page's widget."""

from django.contrib.auth.models import AnonymousUser
from django.template import Library

from apps.content_warnings import lists
from apps.content_warnings.widget import CampaignWidget

register = Library()


@register.inclusion_tag("content_warnings/_labels.html")
def content_warning_labels(owner, limit=None):
    """The content warnings of a plot or campaign as labels: all of them, or
    the first ``limit`` and how many more ("+n").

    On a list of cards, prefetch the entries (``lists.plot_warnings_prefetch``,
    ``lists.campaign_warnings_prefetch``) so the cards cost no query each.
    """
    if limit:
        summary = lists.summarize(owner, int(limit))
        return {"entries": summary.shown, "more": summary.more}
    if owner._meta.label == "plots.Plot":
        entries = lists.plot_warnings(owner)
    else:
        entries = lists.campaign_warnings(owner)
    return {"entries": entries, "more": 0}


@register.inclusion_tag("content_warnings/campaign/_widget.html", takes_context=True)
def campaign_content_warnings(context, campaign):
    """The campaign widget for the user of the request. The game master's
    player preview (``as_player`` in the context) shows it as a player sees
    it."""
    request = context.get("request")
    user = getattr(request, "user", None) or AnonymousUser()
    as_player = bool(context.get("as_player")) and campaign.may_edit(user)
    widget = CampaignWidget(campaign, user, as_player=as_player)
    return widget.context(campaign_key=str(campaign.pk), request=request)
