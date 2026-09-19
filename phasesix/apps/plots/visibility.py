from collections import defaultdict

from django.db.models import prefetch_related_objects

from apps.plots.models import PlotElement

PLOT_ELEMENT_VISIBILITY_FIELDS = (
    "player_summary_visibility",
    "gm_notes_visibility",
    "npc_visibility",
    "handouts_visibility",
    "foes_visibility",
    "locations_visibility",
)


class _CampaignRole:
    """The viewer's campaign role, checked once instead of per element and field."""

    def __init__(self, campaign, user):
        self._may_edit = campaign.may_edit(user)
        self._is_player = campaign.is_player(user)

    def may_edit(self, user):
        return self._may_edit

    def is_player(self, user):
        return self._is_player


def prepare_campaign_plot_elements(elements, campaign, user, role=None):
    """Set the viewer's ``may_view_*`` flags on elements and all descendants.

    Each level is loaded with one query and its relations prefetched. The
    annotated children are stored as ``element.prepared_children`` for the
    templates, so every nesting level keeps its flags.
    """
    role = role or _CampaignRole(campaign, user)
    elements = list(elements)
    prefetch_related_objects(elements, "npc", "foes", "handouts", "locations")

    children_by_parent = defaultdict(list)
    for child in PlotElement.objects.filter(parent__in=elements):
        children_by_parent[child.parent_id].append(child)
    children = [child for group in children_by_parent.values() for child in group]
    if children:
        prepare_campaign_plot_elements(children, campaign, user, role)

    for element in elements:
        for field in PLOT_ELEMENT_VISIBILITY_FIELDS:
            setattr(
                element,
                f"may_view_{field.removesuffix('_visibility')}",
                element.may_view(user, role, field),
            )
        element.prepared_children = children_by_parent[element.id]
        element.may_view_any = role.may_edit(user) or any(
            (
                bool(element.player_summary) and element.may_view_player_summary,
                bool(element.gm_notes) and element.may_view_gm_notes,
                bool(element.npc.all()) and element.may_view_npc,
                bool(element.foes.all()) and element.may_view_foes,
                bool(element.handouts.all()) and element.may_view_handouts,
                bool(element.locations.all()) and element.may_view_locations,
            )
        )
