"""Content warnings on pages: the label list of a plot or campaign and the
campaign page's widget."""

from django.contrib.auth.models import AnonymousUser
from django.template import Library

from apps.content_warnings import lists
from apps.content_warnings.widget import CampaignWidget

register = Library()

# How a label list is marked up (content_warnings/_labels.html and
# _content_warnings.scss). "" and "quiet" are phrasing content (spans with list
# roles), so they also fit inside the links and buttons of cards; the others
# are real lists for places outside links. "quiet" is a muted line of text
# under a short title instead of labels with the warning mark, for list cards
# where the content warnings are secondary to the plot's description. "detail"
# writes each topic's description out next to its name, "aside" leaves out the
# warning mark for a box whose heading already says what the labels are.
LABEL_VARIANTS = ("", "quiet", "list", "aside", "detail")
INLINE_VARIANTS = ("", "quiet")


@register.inclusion_tag("content_warnings/_labels.html")
def content_warning_labels(
    owner, limit=None, variant="", entries=None, empty="", cut=None
):
    """The content warnings of a plot or campaign as labels: all of them, or
    the first ``limit`` and how many more ("+n").

    On a list of cards, prefetch the entries (``lists.plot_warnings_prefetch``,
    ``lists.campaign_warnings_prefetch``) so the cards cost no query each. A
    page that has the entries already passes them as ``entries``.

    Presentation only: ``variant`` is one of ``LABEL_VARIANTS``; ``empty`` is
    a text shown when there are no content warnings (nothing is shown
    otherwise); ``cut`` marks how many the list cards show, for the author's
    summary on the curators' desk.
    """
    if variant not in LABEL_VARIANTS:
        raise ValueError(f"Unknown content warning label variant: {variant!r}")
    if entries is None:
        if limit:
            summary = lists.summarize(owner, int(limit))
            entries, more = summary.shown, summary.more
        elif owner._meta.label == "plots.Plot":
            entries, more = lists.plot_warnings(owner), 0
        else:
            entries, more = lists.campaign_warnings(owner), 0
    else:
        entries = list(entries)
        more = max(len(entries) - int(limit), 0) if limit else 0
        if limit:
            entries = entries[: int(limit)]
    cut = int(cut) if cut else 0
    return {
        "entries": entries,
        "more": more,
        "variant": variant,
        "inline": variant in INLINE_VARIANTS,
        "quiet": variant == "quiet",
        "empty": empty,
        "cut": cut if len(entries) > cut else 0,
    }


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
