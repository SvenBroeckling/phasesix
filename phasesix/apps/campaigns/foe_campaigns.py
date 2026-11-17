"""The campaigns a foe of a world wiki page can be added to ("Add to campaign…").

The picker (``XhrFoeCampaignPickerView``) and the button that opens it use the
same set: the user's campaigns set in the page's world that may take the foe.
``created_by`` is ``Campaign.may_edit``, which the add view checks again.
"""

from types import SimpleNamespace

from django.db.models import Exists, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce, Greatest

from apps.campaigns.models import Campaign, CampaignArchive, Roll
from apps.plots.models import PlotFoe


def foe_campaigns(user, world, foe):
    """The campaigns of ``user`` in ``world`` that may take ``foe``, with
    ``has_foe`` (on the campaign's plot already), ``is_archived`` (archived by
    ``user``) and ``last_active_at`` (the latest roll, else the creation),
    favorites and the recently active ones first."""
    if not user.is_authenticated or world is None or foe is None:
        return Campaign.objects.none()
    campaigns = (
        Campaign.objects.set_in(world)
        .filter(created_by=user)
        .annotate(
            has_foe=Exists(
                PlotFoe.objects.filter(plot__campaign=OuterRef("pk"), foe=foe)
            ),
            is_archived=Exists(
                CampaignArchive.objects.filter(campaign=OuterRef("pk"), user=user)
            ),
            last_roll_at=Subquery(
                Roll.objects.filter(campaign=OuterRef("pk"))
                .order_by("-created_at")
                .values("created_at")[:1]
            ),
        )
        .annotate(
            last_active_at=Greatest(
                "created_at", Coalesce("last_roll_at", "created_at")
            )
        )
    )
    if foe.is_homebrew:
        # Homebrew is linkable only by its own campaign, or where it is linked
        # already (``Foe.objects.linkable_by_campaign``).
        linkable = Q(has_foe=True)
        if foe.homebrew_campaign_id and not foe.homebrew_plot_id:
            linkable |= Q(pk=foe.homebrew_campaign_id)
        campaigns = campaigns.filter(linkable)
    return campaigns.select_related("epoch_extension").order_by(
        "-is_favorite", "-last_active_at", "name", "pk"
    )


def foe_campaign_choices(user, world, foe):
    """``foe_campaigns`` split into the ``active`` ones and those ``user``
    archived (``archived``), both in the picker's order. ``show_epochs`` when
    the epochs tell the campaigns apart (not in a world of one epoch)."""
    campaigns = list(foe_campaigns(user, world, foe))
    return SimpleNamespace(
        active=[campaign for campaign in campaigns if not campaign.is_archived],
        archived=[campaign for campaign in campaigns if campaign.is_archived],
        count=len(campaigns),
        show_epochs=len({campaign.epoch_extension_id for campaign in campaigns}) > 1,
    )
