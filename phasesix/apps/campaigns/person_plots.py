"""The plots a person of the wiki can be copied to ("Copy to my plot…").

The picker (``XhrPersonPlotPickerView``) and the button that opens it use the
same set: the campaigns ``user`` runs in the page's world, each standing for its
plot, and the master plots of that world the user wrote as staff. The copy view
checks ``may_edit`` again.
"""

from types import SimpleNamespace

from django.db.models import Exists, OuterRef

from apps.campaigns.models import Campaign, CampaignArchive
from apps.characters.models import Character
from apps.plots.models import Plot


def person_original(page, user):
    """The original of the person ``page`` is about, if ``user`` may see its
    sheet; None otherwise and for a page without one."""
    original = page.character
    if original is None or not original.may_view_sheet(user):
        return None
    return original


def person_campaigns(user, page):
    """The campaigns of ``user`` in the world of ``page``, with ``has_copy``
    (its plot has a copy of the page's person) and ``is_archived``."""
    if not user.is_authenticated:
        return Campaign.objects.none()
    return (
        Campaign.objects.set_in(page.world)
        .filter(created_by=user)
        .annotate(
            has_copy=Exists(
                Character.objects.filter(plot__campaign=OuterRef("pk"), wiki_page=page)
            ),
            is_archived=Exists(
                CampaignArchive.objects.filter(campaign=OuterRef("pk"), user=user)
            ),
        )
        .order_by("-is_favorite", "-created_at", "name", "pk")
    )


def person_masters(user, page):
    """The master plots of the world of ``page`` that ``user`` wrote and may
    edit, with ``has_copy`` as in ``person_campaigns``."""
    if not user.is_staff or page.world.extension_id is None:
        return Plot.objects.none()
    return (
        Plot.objects.templates()
        .filter(created_by=user, world_extension=page.world.extension_id)
        .annotate(
            has_copy=Exists(
                Character.objects.filter(plot=OuterRef("pk"), wiki_page=page)
            )
        )
        .order_by("name", "pk")
    )


def may_copy_person(user, page):
    """Whether the picker has a plot to offer ``user``."""
    return person_campaigns(user, page).exists() or person_masters(user, page).exists()


def person_plot_choices(user, page):
    """The rows of the picker: the ``active`` campaigns and the ``archived``
    ones, and the user's ``masters``."""
    campaigns = list(person_campaigns(user, page))
    masters = list(person_masters(user, page))
    return SimpleNamespace(
        active=[campaign for campaign in campaigns if not campaign.is_archived],
        archived=[campaign for campaign in campaigns if campaign.is_archived],
        masters=masters,
        count=len(campaigns) + len(masters),
    )
