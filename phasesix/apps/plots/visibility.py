from collections import defaultdict
from functools import cache

from django.db.models import Exists, Prefetch, prefetch_related_objects
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _

from apps.homebrew.visibility import with_player_visibility
from apps.plots.models import PLOT_ELEMENT_LINKS, PlotElement
from apps.worlds.wiki_links import WikiLinks

# Link kind -> an element's accessor for its links of that kind.
_LINK_ACCESSORS = {
    kind: f"{through._meta.model_name}_set"
    for kind, (relation, through) in PLOT_ELEMENT_LINKS.items()
}


class _CampaignRole:
    """The viewer's campaign role, checked once instead of per element and field.

    A master plot has no campaign: whoever may edit the plot (staff) is its
    game master, and nobody plays it.
    """

    def __init__(self, campaign, user, as_player=False, plot=None):
        # A game master previewing the player view sees what a player sees.
        may_edit = campaign.may_edit(user) if campaign else plot.may_edit(user)
        self._may_edit = may_edit and not as_player
        self._is_player = as_player or bool(campaign and campaign.is_player(user))

    def may_edit(self, user):
        return self._may_edit

    def is_player(self, user):
        return self._is_player


def prepare_campaign_plot_elements(elements, campaign, user, role=None):
    """Set what the viewer sees of elements and all their descendants.

    Players see a part fully if it ``is_visible``: its title, player summary
    and visible links. A hidden part with a visible link or a shown
    descendant is shown as context, with its title and visible links only
    (``is_title_only``). GM notes are for the game master alone.

    ``<kind>_links`` (``npc_links``, ``foe_links``, ...) are the links the
    viewer sees, in the order they were made; ``link.item`` is the linked
    object. Each level is loaded with one query and its links prefetched.
    The annotated children are stored as ``element.prepared_children`` for
    the templates.
    """
    role = role or _CampaignRole(campaign, user)
    may_edit = role.may_edit(user)
    elements = list(elements)
    # Links in the order they were made: the rows' storage order changes when
    # a link is updated (its count, its visibility), and the chips must not
    # move with it. The table's scene listing (table.plot_items.plot_listing),
    # a plot's copy (Plot.clone) and the MCP's writes keep the same order.
    prefetch_related_objects(
        elements,
        *(
            lookup
            for kind, (relation, through) in PLOT_ELEMENT_LINKS.items()
            for lookup in (
                Prefetch(_LINK_ACCESSORS[kind], through.objects.order_by("pk")),
                f"{_LINK_ACCESSORS[kind]}__{through.item_field}",
            )
        ),
    )

    children_by_parent = defaultdict(list)
    for child in PlotElement.objects.filter(parent__in=elements):
        children_by_parent[child.parent_id].append(child)
    children = [child for group in children_by_parent.values() for child in group]
    if children:
        prepare_campaign_plot_elements(children, campaign, user, role)

    for element in elements:
        element.prepared_children = children_by_parent[element.id]
        has_visible_link = False
        for kind, accessor in _LINK_ACCESSORS.items():
            links = list(getattr(element, accessor).all())
            has_visible_link = has_visible_link or any(
                link.is_visible for link in links
            )
            setattr(
                element,
                f"{kind}_links",
                links if may_edit else [link for link in links if link.is_visible],
            )
        element.shown_to_players = (
            element.is_visible
            or has_visible_link
            or any(child.shown_to_players for child in element.prepared_children)
        )
        element.is_title_only = element.shown_to_players and not element.is_visible
        element.may_view_player_summary = may_edit or element.is_visible
        element.may_view_gm_notes = may_edit
        element.may_view_any = may_edit or element.shown_to_players


def players_see_campaign_plot(campaign):
    """Whether players see any part of the campaign's plot, as one condition
    for ``filter`` (``campaign`` may be an ``OuterRef``).

    The rule of ``prepare_campaign_plot_elements``: a part is shown if it is
    visible, has a visible link or a shown descendant. Any visible part or
    visible link anywhere in the plot is therefore enough, since it shows its
    ancestors as context up to a chapter.
    """
    shown = Exists(PlotElement.objects.filter(plot__campaign=campaign, is_visible=True))
    for _relation, through in PLOT_ELEMENT_LINKS.values():
        shown |= Exists(
            through.objects.filter(
                plotelement__plot__campaign=campaign, is_visible=True
            )
        )
    return shown


def register_add_target(plot):
    """The element the register's old add buttons link new NPCs, locations and
    handouts to: the first chapter; None while the plot has no element. The
    groups' ``create_url`` (``PlotContent.groups``) adds them unassigned."""
    return plot.plotelement_set.filter(parent=None).order_by("ordering", "id").first()


# Register kind -> link kind.
PLOT_CONTENT_KINDS = {
    "npcs": "npc",
    "foes": "foe",
    "locations": "location",
    "handouts": "handout",
}


class PlotContent:
    """Everything a campaign plot links, as far as the viewer may see it.

    ``pcs`` are the campaign's player characters. ``npcs``, ``foes``,
    ``locations`` and ``handouts`` come from the plot elements' links:
    players see an object if one of its links is visible. Every item carries
    ``element_ids`` (the elements it is visibly linked from) and
    ``is_visible``, so the game master can tell veiled content, and for the
    game master a ``visibility_url`` that shows or hides it in every part
    (``XhrTogglePlotObjectVisibilityView``). The game master also gets what
    is on the plot but in no scene (``unassigned_<kind>``) and, for the
    register, ``groups``. ``items`` are the plot's items: no scene links them.
    """

    def __init__(self, plot, campaign, user, role=None, as_player=False):
        self.plot = plot
        self.campaign = campaign
        self.role = role or _CampaignRole(
            campaign, user, as_player=as_player, plot=plot
        )
        self.may_edit = self.role.may_edit(user)

    def _links(self, kind):
        """The links of ``kind`` the viewer sees, with their through model."""
        through = PLOT_ELEMENT_LINKS[PLOT_CONTENT_KINDS[kind]][1]
        links = through.objects.filter(plotelement__plot=self.plot)
        if not self.may_edit:
            links = links.filter(is_visible=True)
        return links, through

    def queryset(self, kind):
        """The visible objects of ``kind`` as a queryset, for detail lookups.

        The game master's NPCs include the unassigned ones. ``"pregens"`` are
        the plot's unclaimed predefined characters, for the game master;
        ``"items"`` are the plot's ``items``.
        """
        if kind == "items":
            return self._item_queryset()
        if kind == "pregens":
            from apps.characters.models import Character

            if self.plot is None or not self.may_edit:
                return Character.objects.none()
            return self.plot.pregens()
        links, through = self._links(kind)
        model = through._meta.get_field(through.item_field).related_model
        if self.plot is None:
            return model.objects.none()
        objects = model.objects.filter(id__in=links.values(f"{through.item_field}_id"))
        if self.may_edit:
            unassigned = getattr(self.plot, f"unassigned_{kind}")()
            objects = objects | model.objects.filter(id__in=unassigned.values("id"))
        return objects

    def _items(self, kind):
        if self.plot is None:
            return []
        links, through = self._links(kind)
        rows = links.values_list(
            "plotelement_id", f"{through.item_field}_id", "is_visible"
        )

        element_ids = defaultdict(set)
        visible = defaultdict(bool)
        for element_id, object_id, is_visible in rows:
            element_ids[object_id].add(element_id)
            visible[object_id] = visible[object_id] or is_visible

        model = through._meta.get_field(through.item_field).related_model
        items = model.objects.filter(id__in=element_ids)
        if kind == "npcs":
            # Predefined characters are no NPCs, even if a part still links one.
            items = items.exclude(id__in=self.plot.pregens().values("id"))
        if kind in ("npcs", "foes"):
            # Without an image of their own they show their wiki page's.
            items = items.select_related("wiki_page__world")
        items = list(items)
        link_kind = PLOT_CONTENT_KINDS[kind]
        for item in items:
            item.element_ids = sorted(element_ids[item.id])
            item.is_visible = visible[item.id]
            if self.may_edit:
                # The register's switch: show or hide it in every part at once.
                item.visibility_url = reverse(
                    "plots:plot_object_visibility",
                    kwargs={
                        "plot_pk": self.plot.pk,
                        "kind": link_kind,
                        "object_pk": item.pk,
                    },
                )
        # What players can see first, then the GM's own material.
        return sorted(
            items, key=lambda item: (not item.is_visible, str(item).casefold())
        )

    @cached_property
    def pcs(self):
        if self.campaign is None:
            return []
        pcs = list(self.campaign.character_set.with_wiki_page().order_by("name"))
        for pc in pcs:
            pc.is_visible = True
        return pcs

    @cached_property
    def npcs(self):
        return self._items("npcs")

    def _unassigned(self, kind):
        """What is on the plot but in no scene (``Plot.unassigned_<kind>``),
        for the game master alone, by name, each with its ``delete_url``."""
        if self.plot is None or not self.may_edit:
            return []
        items = getattr(self.plot, f"unassigned_{kind}")()
        if kind in ("npcs", "foes"):
            # Without an image of their own they show their wiki page's.
            items = items.select_related("wiki_page__world")
        items = sorted(items, key=lambda item: str(item).casefold())
        link_kind = PLOT_CONTENT_KINDS[kind]
        for item in items:
            item.element_ids = []
            item.is_visible = False
            item.delete_url = reverse(
                "plots:delete_unassigned_modal",
                kwargs={"plot_pk": self.plot.pk, "kind": link_kind, "pk": item.pk},
            )
        return items

    @cached_property
    def unassigned_npcs(self):
        """The plot's own NPCs that no element links, for the game master alone."""
        return self._unassigned("npcs")

    @cached_property
    def unassigned_foes(self):
        """The foes of the plot's pool that no element links (game master)."""
        return self._shown_anyway(self._unassigned("foes"))

    def _shown_anyway(self, foes):
        """Mark the campaign's homebrew foes that players see whatever the
        scenes say, for the game master's register: ``shown_anyway`` is the
        ``ShownBecause`` value (``player_brewed``, ``flag`` or ``held``), else
        None. The register's foe eye switches the scene links; this says
        where players see the foe all the same (its Homebrew tab). One query.
        """
        from apps.homebrew.visibility import ShownBecause
        from apps.rules.models import Foe

        for foe in foes:
            foe.shown_anyway = None
        if self.campaign is None or not self.may_edit or not foes:
            return foes
        rows = with_player_visibility(
            Foe.objects.filter(pk__in=[foe.pk for foe in foes]), self.campaign
        ).values_list(
            "pk",
            "shown_because",
            "visible_to_players",
            "held_by_player_character",
            "is_homebrew",
            "homebrew_campaign_id",
            "homebrew_plot_id",
        )
        anyway = {}
        for pk, reason, flag, held, brewed, campaign_id, plot_id in rows:
            if not brewed or campaign_id != self.campaign.pk or plot_id:
                continue
            if reason == ShownBecause.PLAYER_BREWED:
                anyway[pk] = ShownBecause.PLAYER_BREWED.value
            elif flag:
                anyway[pk] = ShownBecause.FLAG.value
            elif held:
                anyway[pk] = ShownBecause.HELD.value
        for foe in foes:
            foe.shown_anyway = anyway.get(foe.pk)
        # What players see first (by a scene or anyway), as in ``_items``.
        return sorted(
            foes,
            key=lambda foe: (
                not (foe.is_visible or foe.shown_anyway),
                str(foe).casefold(),
            ),
        )

    @cached_property
    def unassigned_locations(self):
        return self._unassigned("locations")

    @cached_property
    def unassigned_handouts(self):
        return self._unassigned("handouts")

    def _item_queryset(self):
        from apps.armory.models import Item

        if self.plot is None or not self.may_edit:
            return Item.objects.none()
        if self.campaign is not None:
            # Lore copies of an adopted master are campaign homebrew too. The
            # game master's alone (may_edit), hidden ones included.
            return Item.objects.homebrew_with_secrets(self.campaign)
        if self.plot.is_master:
            return Item.objects.lore(self.plot)
        return Item.objects.none()

    @cached_property
    def items(self):
        """The plot's items by name, for the game master alone: a master's
        plot lore or a campaign's homebrew items. Each carries the
        ``edit_url`` and ``delete_url`` of its form (modals)."""
        items = self.queryset("items").select_related("type")
        if self.campaign is not None:
            items = with_player_visibility(items, self.campaign)
        items = list(items)
        for item in items:
            item.element_ids = []
            if self.campaign is not None:
                # No scene shows items: the game master's switch (or a
                # player character holding it) does. The register's eye
                # switches the flag (campaigns:xhr_homebrew_visibility).
                item.is_visible = item.shown_to_players
                item.visibility_url = reverse(
                    "campaigns:xhr_homebrew_visibility",
                    kwargs={
                        "pk": self.campaign.pk,
                        "object_type": "item",
                        "homebrew_pk": item.pk,
                    },
                )
            else:
                # A master's lore has no players.
                item.is_visible = True
            if self.campaign is None:
                kwargs = {"pk": self.plot.pk, "object_type": "item", "lore_pk": item.pk}
                edit, delete = (
                    "curators_desk:update_master_plot_lore",
                    "curators_desk:delete_master_plot_lore",
                )
            else:
                kwargs = {
                    "pk": self.campaign.pk,
                    "object_type": "item",
                    "homebrew_pk": item.pk,
                }
                edit, delete = (
                    "campaigns:xhr_update_homebrew",
                    "campaigns:xhr_delete_homebrew",
                )
            item.edit_url = reverse(edit, kwargs=kwargs)
            item.delete_url = reverse(delete, kwargs=kwargs)
        return sorted(items, key=lambda item: str(item).casefold())

    def _create_url(self, kind):
        """Where the game master adds one of ``kind`` to the plot, unassigned."""
        plot = self.plot
        if plot is None or not self.may_edit:
            return None
        if kind == "item":
            if self.campaign is not None:
                # The homebrew tab's item creation, as homebrew of the campaign.
                url = reverse(
                    "characters:xhr_character_objects", kwargs={"object_type": "item"}
                )
                # Made from the plot: hidden from players at first.
                return (
                    f"{url}?campaign_pk={self.campaign.pk}"
                    "&omit_category_list=true&place=plot"
                )
            if not plot.is_master:
                return None
            return reverse(
                "curators_desk:create_master_plot_lore",
                kwargs={"pk": plot.pk, "object_type": "item"},
            )
        name = {
            "pregen": "plots:create_pregen",
            "npc": "plots:create_unassigned_npc",
            "foe": "plots:select_unassigned_foe",
            "location": "plots:create_unassigned_location",
            "handout": "plots:create_unassigned_handout",
        }[kind]
        return reverse(name, kwargs={"plot_pk": plot.pk})

    @cached_property
    def groups(self):
        """The register's groups after the players, in order (T27/T28 contract).

        Each is a dict: ``kind`` (npc, pregen, foe, location, handout, item),
        ``title``, ``items`` (linked by a scene, as players may see them;
        ``PlotContent.items`` for "item"), ``unassigned`` (on the plot but in no
        scene: the game master's alone, every entry with a modal
        ``delete_url``), ``count``, ``create_url`` (None when the viewer may
        not add any), ``create_in`` ("sidebar" or "modal"), ``hint`` and
        ``empty_text``. Items also carry ``edit_url`` and ``delete_url``
        (modals). Predefined characters show on a master, and on a campaign
        plot once it has some; items, for the game master, on a master and on
        a campaign plot (the campaign's homebrew items).
        """
        if self.plot is None:
            return []
        groups = []

        def add(kind, title, items, unassigned=(), hint=None, empty_text=None):
            unassigned = list(unassigned)
            groups.append(
                {
                    "kind": kind,
                    "title": title,
                    "items": items,
                    "unassigned": unassigned,
                    "count": len(items) + len(unassigned),
                    "create_url": self._create_url(kind),
                    "create_in": "modal" if kind == "item" else "sidebar",
                    "hint": hint,
                    "empty_text": empty_text,
                }
            )

        if (self.may_edit and self.campaign is None) or self.pregens:
            add(
                "pregen",
                _("Predefined characters"),
                self.pregens,
                hint=_(
                    "Players choose one of these when they join a campaign with "
                    "this plot."
                ),
                empty_text=_("No predefined characters yet."),
            )
        add(
            "npc",
            _("NPCs"),
            self.npcs,
            self.unassigned_npcs,
            empty_text=_("No NPCs in this plot yet."),
        )
        add(
            "foe",
            _("Foes"),
            self.foes,
            self.unassigned_foes,
            empty_text=_("No foes in this plot yet."),
        )
        add(
            "location",
            _("Locations"),
            self.locations,
            self.unassigned_locations,
            empty_text=_("No locations in this plot yet."),
        )
        add(
            "handout",
            _("Handouts"),
            self.handouts,
            self.unassigned_handouts,
            empty_text=_("No handouts in this plot yet."),
        )
        if self.campaign is None and self.plot.is_master and self.may_edit:
            add(
                "item",
                _("Items"),
                self.items,
                hint=_("Plot lore: every campaign that adopts the master gets a copy."),
                empty_text=_("No plot items yet."),
            )
        elif self.campaign is not None and self.may_edit:
            add(
                "item",
                _("Items"),
                self.items,
                hint=_("The campaign's homebrew items, also on its Homebrew tab."),
                empty_text=_("No items."),
            )
        return groups

    @cached_property
    def pregens(self):
        """The plot's unclaimed predefined characters, for the game master alone."""
        npcs = list(self.queryset("pregens").order_by("name"))
        for npc in npcs:
            npc.element_ids = []
            # Players see them when they join; no part shows or hides them.
            npc.is_visible = True
        return npcs

    @cached_property
    def foes(self):
        return self._shown_anyway(self._items("foes"))

    @cached_property
    def locations(self):
        return self._items("locations")

    @cached_property
    def handouts(self):
        return self._items("handouts")

    @property
    def is_empty(self):
        return not any(
            (
                self.pcs,
                self.npcs,
                self.foes,
                self.locations,
                self.handouts,
            )
        )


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
    """The elements the viewer sees; a hidden part above a shown one stays as context."""
    shown = []
    for element in elements:
        if element.may_view_any:
            element.display_children = _display_tree(element.prepared_children)
            shown.append(element)
    return shown


def _set_collapsed_summary(element):
    """What a collapsed node hides, so its title row can still show it."""
    element.part_count = len(element.display_children)
    element.npc_count = len(element.npc_links)
    # Foes, not links: a scene with 6 legionaries and a centurion has 7.
    element.foe_count = sum(link.count for link in element.foe_links)
    element.location_count = len(element.location_links)
    element.handout_count = len(element.handout_links)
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


def part_states(element):
    """What players see of ``element`` and its ancestors, by element id.

    ``visible``, ``title-only`` (context: hidden, but a visible link or a shown
    descendant) or ``hidden``, as ``prepare_campaign_plot_elements`` decides it.
    Toggling a part or one of its links can change only these parts.
    """
    return parts_states(element.plot_id, [element.id])


def parts_states(plot_id, element_ids):
    """``part_states`` of several elements of one plot, merged, in one pass."""
    rows = PlotElement.objects.filter(plot_id=plot_id).values_list(
        "id", "parent_id", "is_visible"
    )
    parents = {}
    is_visible = {}
    children = defaultdict(list)
    for element_id, parent_id, visible in rows:
        parents[element_id] = parent_id
        is_visible[element_id] = visible
        children[parent_id].append(element_id)
    with_visible_links = set()
    for _relation, through in PLOT_ELEMENT_LINKS.values():
        with_visible_links.update(
            through.objects.filter(
                plotelement__plot_id=plot_id, is_visible=True
            ).values_list("plotelement_id", flat=True)
        )

    @cache
    def shown(element_id):
        return (
            is_visible[element_id]
            or element_id in with_visible_links
            or any(shown(child) for child in children[element_id])
        )

    states = {}
    for element_id in element_ids:
        while element_id is not None and element_id not in states:
            if is_visible[element_id]:
                states[element_id] = "visible"
            elif shown(element_id):
                states[element_id] = "title-only"
            else:
                states[element_id] = "hidden"
            element_id = parents[element_id]
    return states


def is_player_preview(request, campaign):
    """Whether a game master asked (``?as_player=1``) to see what players see.

    The flag is ignored for everyone else, so it can never widen a view.
    """
    return "as_player" in request.GET and campaign.may_edit(request.user)


def campaign_plot_context(plot, campaign, user, as_player=False):
    """Context for the campaign's plot read view: the spine and its register.

    ``as_player`` lets the game master read the plot as a player would. A
    master plot is shown with ``campaign=None`` to whoever may edit it. The
    texts link the wiki of the plot's world through ``wiki_links``.
    """
    is_game_master = campaign.may_edit(user) if campaign else plot.may_edit(user)
    as_player = as_player and is_game_master
    role = _CampaignRole(campaign, user, as_player=as_player, plot=plot)
    root_elements = list(plot.root_elements)
    prepare_campaign_plot_elements(root_elements, campaign, user, role)
    chapters = _display_tree(root_elements)
    for number, chapter in enumerate(chapters, start=1):
        chapter.chapter_numeral = roman_numeral(number)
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
        "wiki_links": WikiLinks.for_plot(plot, campaign),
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
