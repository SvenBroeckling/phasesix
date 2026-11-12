"""Who may see a campaign: the rule of the campaign page, for every endpoint
that shows its content.

The campaign page (``CampaignDetailView``) opens to whoever ``may_view`` it (a
world viewable campaign, or the game master and the players of a
participants-only one) and to whoever follows the campaign's invite link. Its
sidebars and htmx fragments are separate requests, so the page remembers a
valid invite in the visitor's session (``remember_invite``): the hash, not a
flag, so a link the game master has since renewed stops working there too.
``campaign_visible_to`` accepts exactly these visitors.
"""

from django.core.exceptions import PermissionDenied
from django.utils.crypto import constant_time_compare

INVITES_SESSION_KEY = "campaign_invites"


def valid_invite(campaign, invite_hash):
    """Whether ``invite_hash`` is the campaign's current invite hash."""
    return bool(invite_hash) and constant_time_compare(
        str(invite_hash), campaign.campaign_hash
    )


def remember_invite(request, campaign):
    """Keep in the session that this visitor opened ``campaign`` through its
    valid invite link, for the page's sidebars and fragments."""
    invites = dict(request.session.get(INVITES_SESSION_KEY, {}))
    if invites.get(str(campaign.pk)) != campaign.campaign_hash:
        invites[str(campaign.pk)] = campaign.campaign_hash
        request.session[INVITES_SESSION_KEY] = invites


def has_remembered_invite(request, campaign):
    """Whether this session opened ``campaign`` through its current invite link."""
    if request is None:
        return False
    invites = request.session.get(INVITES_SESSION_KEY, {})
    return valid_invite(campaign, invites.get(str(campaign.pk)))


def campaign_visible_to(request, campaign):
    """Whether the request may see ``campaign``'s content: it ``may_view`` the
    campaign, or opened it through its current invite link in this session."""
    if campaign.may_view(request.user):
        return True
    return has_remembered_invite(request, campaign)


def require_campaign_visible(request, campaign):
    """Refuse (403, as the campaign page does) who may not see ``campaign``."""
    if not campaign_visible_to(request, campaign):
        raise PermissionDenied()
