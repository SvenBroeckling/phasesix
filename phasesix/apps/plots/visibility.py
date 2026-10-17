from collections import defaultdict

from django.db.models import prefetch_related_objects
from django.utils.functional import cached_property

from apps.plots.models import PlotElement

PLOT_ELEMENT_VISIBILITY_FIELDS = PlotElement.VISIBILITY_FIELDS


class _CampaignRole:
    """The viewer's campaign role, checked once instead of per element and field."""

    def __init__(self, campaign, user, as_player=False):
        # A game master previewing the player view sees what a player sees.
        self._may_edit = campaign.may_edit(user) and not as_player
        self._is_player = as_player or campaign.is_player(user)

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


def visible_levels(campaign, user, role=None):
    """The visibility levels (``G``/``P``/``A``) the viewer may see in ``campaign``."""
    role = role or _CampaignRole(campaign, user)
    if role.may_edit(user):
        return ("G", "P", "A")
    if role.is_player(user):
        return ("P", "A")
    return ("A",)


# Register kind -> PlotElement relation; the relation's visibility field is
# ``<relation>_visibility``.
PLOT_CONTENT_RELATIONS = {
    "npcs": "npc",
    "foes": "foes",
    "locations": "locations",
    "handouts": "handouts",
}
_VISIBILITY_RANK = {"G": 0, "P": 1, "A": 2}


class PlotContent:
    """Everything a campaign plot links, as far as the viewer may see it.

    ``pcs`` are the campaign's player characters. ``npcs``, ``foes``,
    ``locations`` and ``handouts`` come from the plot elements, filtered by
    each element's section visibility and deduplicated. Every item carries
    ``element_ids`` (the visible elements it appears in) and ``visibility``,
    the widest section visibility it has, so the GM can tell veiled content.
    """

    def __init__(self, plot, campaign, user, role=None, as_player=False):
        self.plot = plot
        self.campaign = campaign
        self.role = role or _CampaignRole(campaign, user, as_player=as_player)
        self.levels = visible_levels(campaign, user, self.role)

    def queryset(self, kind):
        """The visible objects of ``kind`` as a queryset, for detail lookups."""
        relation = PLOT_CONTENT_RELATIONS[kind]
        model = PlotElement._meta.get_field(relation).related_model
        if self.plot is None:
            return model.objects.none()
        return model.objects.filter(
            plotelement__plot=self.plot,
            **{f"plotelement__{relation}_visibility__in": self.levels},
        ).distinct()

    def _items(self, kind):
        if self.plot is None:
            return []
        relation = PLOT_CONTENT_RELATIONS[kind]
        field = PlotElement._meta.get_field(relation)
        through = field.remote_field.through
        target = f"{field.m2m_reverse_field_name()}_id"
        rows = through.objects.filter(
            plotelement__plot=self.plot,
            **{f"plotelement__{relation}_visibility__in": self.levels},
        ).values_list("plotelement_id", target, f"plotelement__{relation}_visibility")

        element_ids = defaultdict(list)
        visibility = {}
        for element_id, object_id, level in rows:
            if element_id not in element_ids[object_id]:
                element_ids[object_id].append(element_id)
            if _VISIBILITY_RANK[level] > _VISIBILITY_RANK.get(
                visibility.get(object_id), -1
            ):
                visibility[object_id] = level

        items = list(field.related_model.objects.filter(id__in=element_ids))
        for item in items:
            item.element_ids = sorted(element_ids[item.id])
            item.visibility = visibility[item.id]
        # What players can see first, then the GM's own material.
        return sorted(
            items, key=lambda item: (item.visibility == "G", str(item).casefold())
        )

    @cached_property
    def pcs(self):
        return list(self.campaign.character_set.order_by("name"))

    @cached_property
    def npcs(self):
        return self._items("npcs")

    @cached_property
    def foes(self):
        return self._items("foes")

    @cached_property
    def locations(self):
        return self._items("locations")

    @cached_property
    def handouts(self):
        return self._items("handouts")

    @property
    def is_empty(self):
        return not any((self.pcs, self.npcs, self.foes, self.locations, self.handouts))


_ROMAN_NUMERALS = (
    (1000, "M"),
    (900, "CM"),
    (500, "D"),
    (400, "CD"),
    (100, "C"),
    (90, "XC"),
    (50, "L"),
    (40, "XL"),
    (10, "X"),
    (9, "IX"),
    (5, "V"),
    (4, "IV"),
    (1, "I"),
)


def roman_numeral(number):
    numeral = ""
    for value, letters in _ROMAN_NUMERALS:
        count, number = divmod(number, value)
        numeral += letters * count
    return numeral


def _display_tree(elements):
    """Visible elements; a hidden element hands its place to its visible children."""
    visible = []
    for element in elements:
        children = _display_tree(element.prepared_children)
        if element.may_view_any:
            element.display_children = children
            visible.append(element)
        else:
            visible.extend(children)
    return visible


def _set_player_visibility(element):
    """Flag what players may see of an element, so the GM can tell veiled parts."""
    sections = {
        "player_summary": bool(element.player_summary),
        "gm_notes": bool(element.gm_notes),
        "npc": bool(element.npc.all()),
        "foes": bool(element.foes.all()),
        "handouts": bool(element.handouts.all()),
        "locations": bool(element.locations.all()),
    }
    element.shown_to_players = any(
        filled and getattr(element, f"{section}_visibility") != "G"
        for section, filled in sections.items()
    )
    for child in element.display_children:
        _set_player_visibility(child)


def _set_collapsed_summary(element):
    """What a collapsed node hides, so its title row can still show it."""
    element.part_count = len(element.display_children)
    element.npc_count = len(element.npc.all()) if element.may_view_npc else 0
    element.foe_count = len(element.foes.all()) if element.may_view_foes else 0
    element.location_count = (
        len(element.locations.all()) if element.may_view_locations else 0
    )
    element.handout_count = (
        len(element.handouts.all()) if element.may_view_handouts else 0
    )
    element.has_text = bool(
        (element.player_summary and element.may_view_player_summary)
        or (element.gm_notes and element.may_view_gm_notes)
    )
    element.has_body = bool(
        element.part_count
        or element.has_text
        or element.npc_count
        or element.foe_count
        or element.location_count
        or element.handout_count
    )
    for child in element.display_children:
        _set_collapsed_summary(child)


def is_player_preview(request, campaign):
    """Whether a game master asked (``?as_player=1``) to see what players see.

    The flag is ignored for everyone else, so it can never widen a view.
    """
    return "as_player" in request.GET and campaign.may_edit(request.user)


def campaign_plot_context(plot, campaign, user, as_player=False):
    """Context for the campaign's plot read view: the spine and its register.

    ``as_player`` lets the game master read the plot as a player would.
    """
    is_game_master = campaign.may_edit(user)
    as_player = as_player and is_game_master
    role = _CampaignRole(campaign, user, as_player=as_player)
    root_elements = list(plot.root_elements)
    prepare_campaign_plot_elements(root_elements, campaign, user, role)
    chapters = _display_tree(root_elements)
    for number, chapter in enumerate(chapters, start=1):
        chapter.chapter_numeral = roman_numeral(number)
        _set_player_visibility(chapter)
        _set_collapsed_summary(chapter)
    return {
        "plot": plot,
        "campaign": campaign,
        "chapters": chapters,
        "content": PlotContent(plot, campaign, user, role),
        "may_edit": role.may_edit(user),
        "can_edit": role.may_edit(user),
        "is_game_master": is_game_master,
        "as_player": as_player,
    }


def find_display_element(elements, element_id):
    """The element with ``element_id`` in a display tree, or ``None``."""
    for element in elements:
        if element.id == element_id:
            return element
        found = find_display_element(element.display_children, element_id)
        if found:
            return found
    return None
