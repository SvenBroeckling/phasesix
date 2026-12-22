"""Plots as documents: the plot, its register, its elements, handouts,
locations, NPCs and predefined characters.

What a reader sees comes from ``campaign_plot_context`` and ``PlotContent``:
the game master (``Plot.may_edit``, staff for a master plot) everything,
a player of the campaign the revealed part without GM notes. Writes need
``Plot.may_edit``; new elements and links start hidden from players, and
revealing stays a game master action in the web UI. The plot, its
handouts and its locations take an image upload (slot ``main``) from the
game master as well.

A master plot's own foes and items are its plot lore, listed for its
editors in ``/plots/<id>/foes/`` and ``/plots/<id>/items/`` (``LoreList``;
the lists live in the foes and items kinds). Its elements link the world's
foes and its lore foes; a campaign plot's link the campaign's foes. A
scene's foe link counts how many of the foe it has (``foe_counts``). Foe rows
in every list carry the foe's role and tier (:func:`foe_tags`).

Predefined characters (``Character.is_pregen``) belong to the plot like its
NPCs, but no element links them and they are no NPCs: players pick one when
they join. ``/plots/<id>/pregens/index.md`` lists and creates them; the
character document's ``is_pregen`` turns a plot NPC into one and back.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils.functional import cached_property
from django.utils.text import Truncator
from taflor_server import api

from apps.armory.models import Item
from apps.campaigns.own_worlds import generic_world_extension
from apps.characters.models import Character
from apps.content_warnings import lists as warning_lists
from apps.knowledge.docs import (
    HOMEBREW_LISTS,
    Doc,
    Entry,
    assign,
    bullet,
    check_range,
    check_ranges,
    document,
    homebrew_list_links,
    image_url,
    index,
    link,
    participated_campaigns,
    save_image,
    searcher,
)
from apps.knowledge.kinds import content_warnings
from apps.knowledge.kinds.world import (
    image_prompt_path,
    readable_extensions,
    readable_worlds,
)
from apps.plots.forms import QuickNpcForm
from apps.plots.models import (
    MAX_SESSIONS,
    MAX_STARTING_TEMPLATE_POINTS,
    PLOT_ELEMENT_LINKS,
    Handout,
    Location,
    Plot,
    PlotElement,
    PlotElementFoe,
    may_delete_linked,
)
from apps.plots.npcs import (
    create_quick_npc,
    default_lineage,
    default_pronoun,
    plot_lineages,
    plot_variants,
    variant_choices,
)
from apps.plots.visibility import campaign_plot_context
from apps.rules.models import Extension, Foe
from apps.table_phasesix.docs import plot_tables_path
from apps.table_phasesix.tokens import campaign_foes
from apps.worlds import resolve

PROMPT_NOTES = """\
A plot is a tree of elements (chapters at the top, scenes and parts below \
them). Elements link NPCs, foes, handouts and locations. Write an element's \
link lists as complete lists of paths: what you leave out is unlinked. \
Anything you create or link is hidden from players until the game master \
reveals it in PhaseSix. NPCs, foes, handouts and locations can also be on the \
plot without any element ("not in any scene"): create them without an \
`element` and link them later. Create NPCs through /plots/<id>/npcs/index.md, \
with the pronoun, lineage, variant, size, weight and languages that fit them \
(its intro lists the ids), then link them to elements. Predefined characters are \
characters players pick when they join a campaign with the plot; no element \
links them. Create them in /plots/<id>/pregens/index.md (or with `pregen: \
true` in the NPC list), and turn a plot NPC into one or back with \
`is_pregen` in its character document. The plot's \
`custom_characters_allowed` says whether players may also create a \
character of their own. Where a plot's own foes and \
items go depends on the plot. A campaign plot links the campaign's foes; as \
game master, create a missing foe as campaign homebrew in \
/campaigns/<slug>/foes/, and items the party can find, such as treasure, keys \
or artefacts, as campaign homebrew in /campaigns/<slug>/items/. Both start \
hidden from the players until the game master shows them \
(`visible_to_players`), a scene shows the foe or a player character holds the \
item. A master plot \
(frontmatter `is_master: true`) has no campaign: campaigns adopt copies of \
it. Its elements link the world's foes and its plot lore: create its unique \
foes in /plots/<id>/foes/ and its items in /plots/<id>/items/, never as a \
campaign's homebrew; every adopting campaign gets its own copies. Give foes \
and items a German and English text and an image. A scene's foe link counts \
how many of the foe the scene has: set `foe_counts` ({path: number}) in the \
element document; foe rows give each foe's role and tier to build \
encounters with. A plot that visits other epochs, as in time travel, lists \
them in `epoch_extensions` of /plots/<id>.md: their canon foes then join the \
foes its elements may link (each epoch's foes are listed in \
/extensions/<identifier>/foes/). Elements cannot link \
items, so name them in the element's text. Keep names, places and history \
consistent with the world's wiki and the campaign's characters. Plot texts \
may link the plot world's wiki pages with [[slug|Label]]. When you write a \
master plot, also set its scope in /plots/<id>.md. complexity: 1 \
straightforward (linear, a clear goal, few NPCs, good for new groups and new \
game masters), 2 involved (several threads, investigation or choices that \
matter, some preparation), 3 intricate (branching, intrigue, many factions \
and NPCs, needs a prepared game master). sessions_min and sessions_max: how \
many sessions it takes, the same number twice for an \
exact count (1 and 1 is a one-shot). A master's play_order is its \
suggested place among its world's master plots (1 plays first). A master \
without a place (null) is optional, in free order: it fits in anywhere, \
outside the suggested order; in a world with an order its pages mark it \
"free order". The order is only a hint the world page shows game masters, \
nothing enforces it. Staff see a world's order in /worlds/<slug>.md and set \
a master's place with play_order in /plots/<id>.md; the other masters move \
up or down. The generic world's masters have no order."""

PLOT_FIELDS = {
    "name": "The plot's title.",
    "player_abstract": "Markdown: what players know about the plot.",
    "gm_description": "Markdown for the game master only.",
    "complexity": "1 straightforward, 2 involved, 3 intricate, or null "
    "(see the plot notes).",
    "sessions_min": "Sessions the plot takes, at least (1 to 99), or null.",
    "sessions_max": "Sessions at most (sessions_min to 99); null with a "
    "sessions_min means exactly that many.",
    "starting_template_points": "Additional starting career points (0 to "
    f"{MAX_STARTING_TEMPLATE_POINTS}) a new campaign started from this master "
    "gives its characters; campaigns that adopt it later keep their own.",
    "custom_characters_allowed": "true: players who join may also create a "
    "character of their own instead of taking a predefined one "
    "(/plots/<id>/pregens/index.md). An adopting campaign copies it.",
    "epoch_extensions": "Further epochs the plot visits, as in time travel: a "
    "list of epoch identifiers from the Epochs of /extensions/index.md, "
    "replacing the current ones; [] clears them, the plot's own epoch is left "
    "out. Their canon foes join the foes this plot and its campaign offer; "
    "characters, items and the world stay in the plot's own epoch. Plot lore "
    "foes created in /plots/<id>/foes/ and canon made from the plot's lore get "
    "the plot's own epoch only. A campaign plot made from a master starts with "
    "the master's.",
}
# A master's place in its world's suggested play order, for staff (who set it
# on the curators desk too, ``PlayOrderView``).
PLAY_ORDER_FIELDS = {
    "play_order": "Place of this master plot in the suggested play order of its "
    "world's master plots: 1 plays first. The plot moves to that place and the "
    "others with a place move up or down (a place past the last one appends it); "
    "null takes it out of the order and makes it optional, in free order: it fits "
    "in anywhere, outside the suggested order. Only a hint on the world page, "
    "nothing enforces it.",
}
# Writable integer fields of a plot: (lowest, highest).
PLOT_RANGES = {
    "complexity": (1, 3),
    "sessions_min": (1, MAX_SESSIONS),
    "sessions_max": (1, MAX_SESSIONS),
    "starting_template_points": (0, MAX_STARTING_TEMPLATE_POINTS),
    "play_order": (1, 32767),
}
# Said in each link field's hint: the order of a written list counts.
LINK_ORDER = (
    " The element lists its links in the order they were made: new ones follow "
    "in the order you write them, kept ones keep their place."
)
ELEMENT_FIELDS = {
    "name": "Title of the chapter or scene.",
    "player_summary": "Markdown players read once the game master reveals it.",
    "gm_notes": "Markdown for the game master only.",
    "parent": "Path of the parent element, or null for a chapter.",
    "ordering": "Position among its siblings (integer).",
    "npcs": "All linked NPCs: paths from /plots/<id>/npcs/index.md." + LINK_ORDER,
    "foes": "All linked foes: paths (/foes/<slug>.md) of the campaign's foes; "
    "on a master plot of the world's foes and its plot lore. A new link counts "
    "1 foe, a kept one keeps its count." + LINK_ORDER,
    "foe_counts": "How many of each linked foe the scene has, as {path: number} "
    f"(1 to {PlotElementFoe.MAX_COUNT}), e.g. "
    '{"/foes/wolf.md": 6}; the number a table offers to place. Only the foes '
    "you name change; each must be linked (in `foes` of the same write or "
    "already).",
    "handouts": "All linked handouts: paths of this plot's handouts." + LINK_ORDER,
    "locations": "All linked locations: paths of this plot's locations." + LINK_ORDER,
}
# Element field -> link kind of PLOT_ELEMENT_LINKS.
LINK_FIELDS = {
    "npcs": "npc",
    "foes": "foe",
    "handouts": "handout",
    "locations": "location",
}
MATERIAL_FIELDS = {
    "name": "The title.",
    "description": "Markdown players read once a link to it is revealed.",
}
HIDDEN = "hidden from players"
UNASSIGNED = "not in any scene, " + HIDDEN
IMAGE_SLOTS = ["main"]


def character_path(character):
    return link("character", slug=character.slug)


def foe_path(foe):
    return link("foe", slug=foe.slug)


def foe_tags(foe, count=None):
    """``"6x, bruiser, tier 3"``: a scene link's ``count`` (if given), the
    foe's role and tier, as far as they are set; blank without any. Reads
    only the foe's own columns, so lists need no query per row."""
    parts = [f"{count}x"] if count is not None else []
    if foe.role:
        parts.append(foe.role)
    if foe.tier is not None:
        parts.append(f"tier {foe.tier}")
    return ", ".join(parts)


def joined(*parts, sep="; "):
    """The non-empty ``parts`` joined by ``sep``."""
    return sep.join(part for part in parts if part)


def snippet(text):
    return Truncator(" ".join((text or "").split())).chars(120)


def describe(text, is_visible, view):
    """``text``, marked for the game master when players do not see it."""
    if view.is_gm and not is_visible:
        return f"{text} ({HIDDEN})" if text else HIDDEN
    return text


def ref(value, field):
    """The id or slug at the end of a path such as ``/plots/1/handouts/2.md``."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, str) and value.strip():
        return value.strip().rstrip("/").rsplit("/", 1)[-1].removesuffix(".md")
    raise ValidationError(f"{field}: expected a path, got {value!r}.")


class PlotView:
    """What ``user`` sees of ``plot``; raises ``PermissionDenied`` for others."""

    def __init__(self, plot, user):
        self.plot = plot
        self.user = user
        self.is_gm = plot.may_edit(user)
        if not self.is_gm and not (plot.campaign_id and plot.campaign.is_player(user)):
            raise PermissionDenied("You do not take part in this plot's campaign.")

    def require_edit(self):
        if not self.is_gm:
            raise PermissionDenied("Only the game master may change this plot.")

    @cached_property
    def context(self):
        return campaign_plot_context(self.plot, self.plot.campaign, self.user)

    @property
    def content(self):
        return self.context["content"]

    @cached_property
    def outline(self):
        """``(element, depth)`` of every element the viewer sees, in order."""

        def walk(elements, depth):
            for element in elements:
                yield element, depth
                yield from walk(element.display_children, depth + 1)

        return list(walk(self.context["chapters"], 0))

    def element(self, pk):
        """The prepared element ``pk`` as the viewer sees it."""
        for element, _depth in self.outline:
            if element.pk == pk:
                return element
        raise Http404("No such element in this plot.")

    def plot_path(self):
        return link("plot", plot=self.plot.pk)

    def element_path(self, pk):
        return link("element", plot=self.plot.pk, id=pk)

    def material_path(self, kind, item):
        return link(kind, plot=self.plot.pk, id=item.pk)

    def item_path(self, kind, item):
        """The path of what an element links; ``None`` for a hidden NPC sheet."""
        if kind == "npc":
            return character_path(item) if item.may_view_sheet(self.user) else None
        if kind == "foe":
            return foe_path(item)
        return self.material_path(kind, item)

    def resource(self):
        if self.is_gm:
            return self.plot.get_editor_url()
        return self.plot.campaign.get_absolute_url()

    def fields(self, hints):
        return hints if self.is_gm else {}

    def lore_lists(self):
        """The frontmatter ``lore_foes`` and ``lore_items`` of a master's editors."""
        if not (self.is_gm and self.plot.is_master):
            return {}
        return {
            "lore_foes": link("plot-foes", plot=self.plot.pk),
            **homebrew_list_links("plot", plot=self.plot.pk),
        }

    def homebrew_entries(self):
        """Where the game master creates the plot's own foes and items.

        A master's are its plot lore lists, a campaign plot's the campaign's
        homebrew lists; players get none.
        """
        plot = self.plot
        if not self.is_gm or not (plot.is_master or plot.campaign_id):
            return []
        if plot.is_master:
            return [
                Entry(
                    link("plot-foes", plot=plot.pk),
                    "Plot foes",
                    "The plot's own foes (plot lore); create new ones.",
                ),
                *(
                    Entry(
                        link(f"plot-{entry.segment}", plot=plot.pk),
                        f"Plot {entry.plural}",
                        f"The plot's own {entry.plural} (plot lore); create new ones.",
                    )
                    for entry in HOMEBREW_LISTS
                    if entry.lore
                ),
            ]
        return [
            Entry(
                link("campaign-foes", campaign=plot.campaign.slug),
                "Campaign foes",
                "The campaign's homebrew foes; create new ones.",
            ),
            *(
                Entry(
                    link(f"campaign-{entry.segment}", campaign=plot.campaign.slug),
                    f"Campaign {entry.plural}",
                    f"The campaign's homebrew {entry.plural}; create new ones.",
                )
                for entry in HOMEBREW_LISTS
            ),
        ]

    def image(self, item):
        """The frontmatter ``image`` of ``item`` and, for the GM, ``image_slots``."""
        if self.is_gm:
            return {"image": image_url(item.image), "image_slots": IMAGE_SLOTS}
        return {"image": image_url(item.image)}

    def upload_image(self, item, image, slot, **copyright):
        """Store ``image`` as ``item``'s image; returns its URL."""
        self.require_edit()
        if slot not in IMAGE_SLOTS:
            raise ValidationError(
                f"Unknown image slot {slot!r}; image_slots: {', '.join(IMAGE_SLOTS)}."
            )
        save_image(item, image, **copyright)
        return image_url(item.image)

    def element_entries(self):
        entries = []
        for element, depth in self.outline:
            parts = ["chapter" if depth == 0 else f"part, level {depth + 1}"]
            if element.may_view_player_summary and element.player_summary:
                parts.append(snippet(element.player_summary))
            text = describe(" - ".join(parts), element.is_visible, self)
            entries.append(Entry(self.element_path(element.pk), element.name, text))
        return entries

    def material_entries(self, kind):
        """The handouts or locations the viewer sees, then (the game master)
        those in no scene."""
        entries = [
            Entry(
                self.material_path(kind, item),
                item.name,
                describe(snippet(item.description), item.is_visible, self),
            )
            for item in getattr(self.content, f"{kind}s")
        ]
        entries += [
            Entry(self.material_path(kind, item), item.name, UNASSIGNED)
            for item in getattr(self.content, f"unassigned_{kind}s")
        ]
        return entries

    def foe_entries(self):
        entries = [
            Entry(
                foe_path(foe), foe.name, describe(foe_tags(foe), foe.is_visible, self)
            )
            for foe in self.content.foes
        ]
        entries += [
            Entry(foe_path(foe), foe.name, joined(foe_tags(foe), UNASSIGNED))
            for foe in self.content.unassigned_foes
        ]
        return entries

    def unassigned_lines(self):
        """The game master's "Not in any scene" lines per kind, for the plot document."""
        content = self.content
        lines = []
        for title, items, path_of in (
            ("NPCs", content.unassigned_npcs, character_path),
            ("Foes", content.unassigned_foes, foe_path),
            (
                "Handouts",
                content.unassigned_handouts,
                lambda item: self.material_path("handout", item),
            ),
            (
                "Locations",
                content.unassigned_locations,
                lambda item: self.material_path("location", item),
            ),
        ):
            if items:
                lines.append(
                    f"{title}: "
                    + ", ".join(f"[{item.name}]({path_of(item)})" for item in items)
                )
        return lines

    def npc_entries(self):
        entries = [
            Entry(
                self.item_path("npc", npc),
                npc.name,
                describe("", npc.is_visible, self),
            )
            for npc in self.content.npcs
        ]
        entries += [
            Entry(character_path(npc), npc.name, UNASSIGNED)
            for npc in self.content.unassigned_npcs
        ]
        return entries

    def pregen_entries(self):
        """The plot's predefined characters no player has taken yet; a sheet
        the reader may not open is named without a path."""
        return [
            Entry(
                self.item_path("npc", pregen),
                pregen.name,
                f"{pregen.lineage.name} predefined character",
            )
            for pregen in self.plot.pregens().select_related("lineage").order_by("name")
        ]

    def search(self, query):
        """``(name matches, text matches)`` among what the viewer sees.

        Matching uses ``lower()`` like the database's ``icontains`` prefilter;
        ``casefold()`` would turn "ß" into "ss" and match what the prefilter
        does not.
        """
        needle = query.lower()
        names, texts = [], []

        def add(entry, *text):
            if needle in entry.title.lower():
                names.append(entry)
            elif any(needle in (part or "").lower() for part in text):
                texts.append(entry)

        plot = self.plot
        add(
            Entry(self.plot_path(), plot.name, "Plot"),
            plot.player_abstract,
            self.is_gm and plot.gm_description,
        )
        for element, _depth in self.outline:
            add(
                Entry(self.element_path(element.pk), element.name, plot.name),
                element.may_view_player_summary and element.player_summary,
                element.may_view_gm_notes and element.gm_notes,
            )
        for kind in ("handout", "location"):
            items = self.content.queryset(f"{kind}s").filter(
                Q(name__icontains=query) | Q(description__icontains=query)
            )
            for item in items.order_by("name"):
                entry = Entry(self.material_path(kind, item), item.name, plot.name)
                add(entry, item.description)
        return names, texts

    # Writing elements.

    def resolve_element(self, value, field):
        """The element of this plot a path or id names."""
        pk = ref(value, field)
        element = pk.isdigit() and self.plot.plotelement_set.filter(pk=pk).first()
        if not element:
            raise ValidationError(f"{field}: {value} is no element of this plot.")
        return element

    def scope(self, kind):
        """What an element of this plot may link, and the field naming it."""
        plot = self.plot
        if kind == "npc":
            scope = Q(plot=plot)
            if plot.campaign_id:
                scope |= Q(campaign_id=plot.campaign_id)
            # Whatever the web picker linked (e.g. the GM's own characters).
            scope |= Q(plotelement__plot=plot)
            return Character.objects.filter(scope).distinct(), "slug"
        if kind == "foe":
            if plot.is_master:
                return campaign_foes(plot) | Foe.objects.lore(plot), "slug"
            return campaign_foes(plot.campaign or plot), "slug"
        model = Handout if kind == "handout" else Location
        return model.objects.filter(plot=plot), "pk"

    def resolve_items(self, field, values):
        if not isinstance(values, list):
            raise ValidationError(f"{field}: expected a list of paths.")
        queryset, key = self.scope(LINK_FIELDS[field])
        refs = [ref(value, field) for value in values]
        if key == "pk":
            refs = [value if value.isdigit() else "0" for value in refs]
        found = {
            str(getattr(item, key)): item
            for item in queryset.filter(**{f"{key}__in": refs})
        }
        for value, item_ref in zip(values, refs, strict=True):
            if item_ref not in found:
                raise ValidationError(
                    f"{field}: {value} is not in this plot's or campaign's scope."
                )
        # In the written order, each once.
        return list({item_ref: found[item_ref] for item_ref in refs}.values())

    def set_links(self, element, kind, items):
        """Link exactly ``items``; kept links keep their place and visibility
        (and a foe its count), new ones are hidden and follow in the order of
        ``items``, as the element lists its links in the order they were made."""
        relation, through = PLOT_ELEMENT_LINKS[kind]
        links = through.objects.filter(plotelement=element)
        # What is unlinked stays on the plot, unassigned.
        links.exclude(**{f"{through.item_field}__in": items}).delete()
        kept = set(links.values_list(f"{through.item_field}_id", flat=True))
        # One by one: add() with several makes the links in no particular order.
        for item in items:
            if item.pk not in kept:
                getattr(element, relation).add(
                    item, through_defaults={"is_visible": False}
                )

    def resolve_counts(self, element, value, foes):
        """``{foe pk: count}`` from ``foe_counts`` (``{path: number}``).

        Each foe must be linked once the write is done: in ``foes`` (the
        write's new list) or, without one, already.
        """
        if not isinstance(value, dict):
            raise ValidationError(
                'foe_counts: expected an object such as {"/foes/wolf.md": 6}.'
            )
        if foes is None:
            foes = list(element.foes.all()) if element.pk else []
        linked = {foe.slug: foe for foe in foes}
        counts = {}
        for foe_ref, count in value.items():
            foe = linked.get(ref(foe_ref, "foe_counts"))
            if foe is None:
                raise ValidationError(
                    f"foe_counts: {foe_ref} is not linked to this element; add it "
                    "to `foes` too."
                )
            counts[foe.pk] = check_range(
                f"foe_counts {foe_ref}", count, 1, PlotElementFoe.MAX_COUNT
            )
        return counts

    def save_element(self, element, fields):
        fields = dict(fields)
        links = {
            field: self.resolve_items(field, fields.pop(field))
            for field in LINK_FIELDS
            if field in fields
        }
        counts = {}
        if "foe_counts" in fields:
            counts = self.resolve_counts(
                element, fields.pop("foe_counts"), links.get("foes")
            )
        if "parent" in fields:
            parent = fields.pop("parent")
            element.parent = parent and self.resolve_element(parent, "parent") or None
            ancestor = element.parent
            while ancestor is not None:
                if element.pk and ancestor.pk == element.pk:
                    raise ValidationError("parent: an element cannot be its own part.")
                ancestor = ancestor.parent
        assign(element, fields, list(ELEMENT_FIELDS))
        if element.pk is None and "ordering" not in fields:
            last = self.plot.plotelement_set.filter(parent=element.parent).aggregate(
                Max("ordering")
            )["ordering__max"]
            element.ordering = 0 if last is None else last + 1
        element.save()
        for field, items in links.items():
            self.set_links(element, LINK_FIELDS[field], items)
        for foe_id, count in counts.items():
            PlotElementFoe.objects.filter(plotelement=element, foe_id=foe_id).update(
                count=count
            )
        return self.element_path(element.pk)

    def target_element(self, fields):
        """The element new material is linked to; None without ``element``:
        then it is on the plot in no scene (unassigned)."""
        value = fields.pop("element", None)
        if value is not None:
            return self.resolve_element(value, "element")
        return None


def further_epochs(plot, value):
    """The epochs ``epoch_extensions`` names, by identifier: selectable
    epochs and those the plot already has (a retired one it lists stays when
    written back), without the plot's own."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValidationError(
            "epoch_extensions: expected a list of epoch identifiers, such as "
            '["ca"]; see /extensions/index.md'
        )
    choices = Extension.objects.selectable(Extension.TYPE_EPOCH) | (
        plot.epoch_extensions.filter(type=Extension.TYPE_EPOCH)
    )
    epochs = {
        epoch.identifier: epoch
        for epoch in choices.filter(identifier__in=value).distinct()
    }
    for identifier in value:
        if identifier not in epochs:
            raise ValidationError(
                f"epoch_extensions: '{identifier}' is no epoch a plot may visit; "
                "use the identifiers of the Epochs in /extensions/index.md"
            )
    return [epoch for epoch in epochs.values() if epoch.pk != plot.epoch_extension_id]


def epoch_entry(epoch, readable):
    """A further epoch, linking its canon foe list if the reader may open it
    (``readable``: the pks of the epochs they may see)."""
    return Entry(
        link("extension-foes", identifier=epoch.identifier)
        if epoch.pk in readable
        else None,
        epoch.name,
        joined(f"`{epoch.identifier}`", epoch.year_range, "its canon foes", sep=", "),
    )


def may_set_play_order(plot, user):
    """Whether ``user`` may place the master ``plot`` in its world's play order:
    staff, as on the curators desk. Not a master of the generic world, which
    the desk's menu leaves out (``play_order_worlds``): no page shows its
    masters in an order (``world_chronicles``)."""
    if not (plot.is_master and user.is_staff) or plot.world_extension_id is None:
        return False
    generic = generic_world_extension()
    return generic is None or plot.world_extension_id != generic.pk


def place_in_play_order(plot, place):
    """Set ``plot.play_order`` to ``place`` among its world's masters with a
    place, or take it out of the order with None, and number them 1 to n again
    in their order, as ``PlayOrderView`` saves it. The caller saves ``plot``,
    the others are saved here."""
    others = list(
        Plot.objects.templates()
        .filter(world_extension_id=plot.world_extension_id, play_order__isnull=False)
        .exclude(pk=plot.pk)
        .select_for_update()
        .order_by("play_order", "-created_at", "-pk")
    )
    ordered = list(others)
    if place is not None:
        ordered.insert(min(place, len(ordered) + 1) - 1, plot)
    for number, master in enumerate(ordered, start=1):
        if master is not plot and master.play_order != number:
            Plot.objects.filter(pk=master.pk).update(play_order=number)
        master.play_order = number
    if place is None:
        plot.play_order = None


class PlotDoc(Doc):
    @cached_property
    def view(self):
        plot = get_object_or_404(
            Plot.objects.select_related("campaign"), pk=self.kwargs["plot"]
        )
        return PlotView(plot, self.user)


class PlotConcept(PlotDoc):
    """``/plots/<id>.md``: abstract, GM description and the outline."""

    def read(self):
        view, plot = self.view, self.view.plot
        outline = [
            "  " * depth
            + bullet(Entry(view.element_path(element.pk), element.name, ""))
            for element, depth in view.outline
        ]
        body = [f"## Abstract\n\n{plot.player_abstract}"]
        if view.is_gm:
            body.append(f"## GM description\n\n{plot.gm_description}")
        body.append("## Outline\n\n" + ("\n".join(outline) or "No elements yet."))
        # Only epochs count (``Plot.foe_extensions``). The editors' alone,
        # as a visit to another epoch may be the plot's twist.
        epochs = []
        if view.is_gm:
            epochs = list(plot.epoch_extensions.filter(type=Extension.TYPE_EPOCH))
        if epochs:
            readable = set(
                readable_extensions(self.user)
                .filter(pk__in=[epoch.pk for epoch in epochs])
                .values_list("pk", flat=True)
            )
            body.append(
                "## Further epochs\n\nThe plot also visits these epochs; their "
                "canon foes are offered besides those of its own epoch.\n\n"
                + "\n".join(bullet(epoch_entry(epoch, readable)) for epoch in epochs)
            )
        if view.is_gm:
            unassigned = view.unassigned_lines()
            if unassigned:
                body.append(
                    "## Not in any scene\n\nOn the plot, linked by no element "
                    "yet; hidden from players.\n\n"
                    + "\n".join(f"- {line}" for line in unassigned)
                )
        warnings, limits_values = self.content_warning_parts(body)
        tables = plot_tables_path(plot) if view.is_gm else None
        if tables:
            body.append("## Virtual tables\n\n" + api.docs.tables_line(tables))
        body.append(f"Everything in this plot: {link('plot-index', plot=plot.pk)}")
        world = plot_world(plot, self.user)
        fields = PLOT_FIELDS
        if may_set_play_order(plot, self.user):
            fields = fields | PLAY_ORDER_FIELDS
        if plot.is_master:
            fields = fields | {content_warnings.FIELD: content_warnings.plot_hint()}
        return document(
            "plot",
            plot.name,
            "\n\n".join(body),
            description=snippet(plot.player_abstract) or None,
            resource=view.resource(),
            editable=view.is_gm,
            fields=view.fields(fields),
            language=plot.language,
            campaign=plot.campaign and link("campaign", slug=plot.campaign.slug),
            world=world,
            epoch=plot.epoch_extension.identifier,
            epoch_extensions=[epoch.identifier for epoch in epochs]
            if view.is_gm
            else None,
            # Read before making any image for the plot.
            image_prompt=image_prompt_path(world),
            is_master=plot.is_master,
            complexity=plot.complexity,
            sessions_min=plot.sessions_min,
            sessions_max=plot.sessions_max,
            play_order=plot.play_order if plot.is_master else None,
            custom_characters_allowed=plot.custom_characters_allowed,
            starting_template_points=plot.starting_template_points,
            content_warnings=content_warnings.warnings_frontmatter(warnings),
            content_warning_catalogue=content_warnings.catalogue_path(),
            **limits_values,
            pregens=link("pregens", plot=plot.pk),
            tables=tables,
            **view.lore_lists(),
            **view.image(plot),
        )

    def content_warning_parts(self, body):
        """Append the content warnings (a master's own, a campaign plot's
        campaign's) and, for the campaign's participants, the combined lines
        and veils to ``body``; returns the entries and the lines and veils
        frontmatter."""
        plot = self.view.plot
        if plot.campaign_id:
            warnings = warning_lists.campaign_warnings(plot.campaign)
            note = (
                f"The campaign's, read-only here; its game master sets them in "
                f"{link('campaign', slug=plot.campaign.slug)}."
            )
        else:
            warnings = warning_lists.plot_warnings(plot)
            note = "What this plot may contain, the most important first."
        body.append(content_warnings.warnings_section(warnings, note))
        if not plot.campaign_id:
            return warnings, {}
        section, values = content_warnings.limits_parts(plot.campaign, self.user)
        if section:
            body.append(section)
        return warnings, values

    def write(self, fields):
        self.view.require_edit()
        plot = self.view.plot
        fields = dict(fields)
        warnings = fields.pop(content_warnings.FIELD, None)
        if warnings is not None and not plot.is_master:
            raise ValidationError(
                f"{content_warnings.FIELD}: a campaign plot has none of its own; "
                f"set them in {link('campaign', slug=plot.campaign.slug)}"
                if plot.campaign_id
                else f"{content_warnings.FIELD}: only master plots have them"
            )
        epochs = None
        if "epoch_extensions" in fields:
            epochs = further_epochs(plot, fields.pop("epoch_extensions"))
        allowed = list(PLOT_FIELDS)
        if may_set_play_order(plot, self.user):
            allowed += list(PLAY_ORDER_FIELDS)
        assign(plot, fields, allowed)
        check_ranges(plot, fields, PLOT_RANGES)
        # A single session count, and "to" not below "from" (Plot.clean).
        plot.clean()
        if "play_order" in fields:
            place_in_play_order(plot, fields["play_order"])
        plot.save()
        if epochs is not None:
            plot.epoch_extensions.set(epochs)
        if warnings is not None:
            warning_lists.set_plot_warnings(
                plot, content_warnings.plot_warnings(warnings)
            )
        return self.path

    def upload_image(self, image, *, slot="main", caption="", **copyright):
        return self.view.upload_image(self.view.plot, image, slot, **copyright)


class PlotIndex(PlotDoc):
    """``/plots/<id>/index.md``: everything inside the plot."""

    def read(self):
        view, plot = self.view, self.view.plot
        lists = [
            Entry(link(name, plot=plot.pk), title, text if view.is_gm else None)
            for name, title, text in (
                ("elements", "Elements", "Chapters and scenes; create new ones."),
                ("handouts", "Handouts", "Create new handouts."),
                ("locations", "Locations", "Create new locations."),
                ("npcs", "NPCs", "Create new NPCs."),
                ("pregens", "Predefined characters", "Create new ones."),
            )
        ] + view.homebrew_entries()
        content = view.content
        sections = {
            "Plot": [Entry(view.plot_path(), plot.name, "The plot itself.")],
            "Lists": lists,
            "Elements": view.element_entries(),
            "Handouts": view.material_entries("handout"),
            "Locations": view.material_entries("location"),
            "NPCs": view.npc_entries(),
            "Predefined characters": view.pregen_entries(),
            "Foes": view.foe_entries(),
            "Player characters": [
                Entry(character_path(pc), pc.name, "") for pc in content.pcs
            ],
        }
        if view.is_gm and plot.is_master:
            sections["Plot lore"] = lore_entries(plot)
        return index(plot.name, sections)


def lore_entries(plot):
    """The foes and items of ``plot``'s lore, by name."""
    foes = [
        Entry(foe_path(foe), foe.name, joined("foe", foe_tags(foe), sep=", "))
        for foe in Foe.objects.lore(plot)
    ]
    items = [
        Entry(link("item", id=item.pk), item.name, f"item, {item.type}")
        for item in Item.objects.lore(plot).select_related("type")
    ]
    return sorted(foes, key=lambda e: e.title.lower()) + sorted(
        items, key=lambda e: e.title.lower()
    )


def lore_extensions(plot):
    """The extensions plot lore of ``plot`` gets: its world, epoch and extensions."""
    return Extension.objects.filter(
        Q(pk__in=[plot.world_extension_id, plot.epoch_extension_id])
        | Q(pk__in=plot.extensions.all())
    )


class LoreList(PlotDoc):
    """Base of ``/plots/<id>/{foes,items}/index.md``: a master's plot lore.

    Only the master's editors read and write it; a campaign plot has none,
    its game master creates the campaign's homebrew instead.
    """

    #: The campaign homebrew list a campaign plot points at instead.
    campaign_list = None

    def master(self):
        view = self.view
        plot = view.plot
        if not plot.is_master:
            where = ""
            if view.is_gm and plot.campaign_id:
                path = link(self.campaign_list, campaign=plot.campaign.slug)
                where = f" Create the campaign's homebrew in {path} instead."
            raise Http404("Only a master plot has plot lore." + where)
        view.require_edit()
        return plot


class ElementList(PlotDoc):
    """``/plots/<id>/elements/index.md``; writing creates an element."""

    def read(self):
        intro = ""
        if self.view.is_gm:
            intro = (
                "Write to this list to create an element; fields: "
                + ", ".join(ELEMENT_FIELDS)
                + ". It starts hidden from players."
            )
        entries = self.view.element_entries()
        return index(f"{self.view.plot.name}: elements", {"Elements": entries}, intro)

    def write(self, fields):
        self.view.require_edit()
        element = PlotElement(plot=self.view.plot, is_visible=False)
        return self.view.save_element(element, {"name": "", **fields})


class ElementConcept(PlotDoc):
    """``/plots/<id>/elements/<eid>.md``: a chapter or scene."""

    def read(self):
        view = self.view
        element = view.element(self.id)
        frontmatter = {
            "plot": view.plot_path(),
            "parent": element.parent_id and view.element_path(element.parent_id),
            "ordering": element.ordering,
            "is_visible": element.is_visible,
        }
        body = []
        if element.may_view_player_summary:
            body.append(f"## Player summary\n\n{element.player_summary or ''}")
        if element.may_view_gm_notes:
            body.append(f"## GM notes\n\n{element.gm_notes or ''}")
        parts = [
            bullet(Entry(view.element_path(child.pk), child.name, ""))
            for child in element.display_children
        ]
        body.append("## Parts\n\n" + ("\n".join(parts) or "None."))
        for field, kind in LINK_FIELDS.items():
            entries = []
            for element_link in getattr(element, f"{kind}_links"):
                item = element_link.item
                tags = foe_tags(item, element_link.count) if kind == "foe" else ""
                text = describe(tags, element_link.is_visible, view)
                entries.append(Entry(view.item_path(kind, item), item.name, text))
            frontmatter[field] = [entry.path for entry in entries if entry.path]
            if kind == "foe":
                frontmatter["foe_counts"] = {
                    foe_path(element_link.item): element_link.count
                    for element_link in element.foe_links
                }
            if entries:
                heading = "NPCs" if kind == "npc" else field.capitalize()
                body.append(
                    f"## {heading}\n\n" + "\n".join(bullet(entry) for entry in entries)
                )
        if not element.is_visible and view.is_gm:
            body.insert(0, f"This element is {HIDDEN}.")
        return document(
            "plot-element",
            element.name,
            "\n\n".join(body),
            description=element.may_view_player_summary
            and snippet(element.player_summary)
            or None,
            resource=view.resource(),
            editable=view.is_gm,
            fields=view.fields(ELEMENT_FIELDS),
            **frontmatter,
        )

    def write(self, fields):
        self.view.require_edit()
        element = get_object_or_404(self.view.plot.plotelement_set, pk=self.id)
        return self.view.save_element(element, fields)

    def delete(self):
        self.view.require_edit()
        element = get_object_or_404(self.view.plot.plotelement_set, pk=self.id)
        if element.children.exists():
            raise ValidationError(
                "Only an element without parts can be deleted; move or delete "
                "its parts first."
            )
        # What only it linked stays on the plot, unassigned.
        element.delete()


class MaterialDoc(PlotDoc):
    """Shared by handouts and locations; ``kind`` is the link kind."""

    kind = None

    @property
    def model(self):
        return Handout if self.kind == "handout" else Location

    def items(self):
        return self.view.content.queryset(f"{self.kind}s")


class MaterialList(MaterialDoc):
    """``/plots/<id>/{handouts,locations}/index.md``; writing creates one."""

    def read(self):
        view = self.view
        intro = ""
        if view.is_gm:
            intro = (
                f"Write to this list to create a {self.kind}; fields: name, "
                "description, element (the path of the element to link it to; "
                "without one it is on the plot in no scene, to link later). It "
                "starts hidden from players."
            )
        title = f"{self.kind.capitalize()}s"
        sections = {title: view.material_entries(self.kind)}
        return index(f"{view.plot.name}: {title.lower()}", sections, intro)

    def write(self, fields):
        self.view.require_edit()
        fields = dict(fields)
        element = self.view.target_element(fields)
        item = self.model(plot=self.view.plot)
        assign(item, {"name": "", "description": "", **fields}, list(MATERIAL_FIELDS))
        item.save()
        if element is not None:
            relation = PLOT_ELEMENT_LINKS[self.kind][0]
            getattr(element, relation).add(item, through_defaults={"is_visible": False})
        return self.view.material_path(self.kind, item)


class MaterialConcept(MaterialDoc):
    """``/plots/<id>/{handouts,locations}/<id>.md``."""

    def item(self):
        item = self.items().filter(pk=self.id).first()
        if item is None:
            raise Http404(f"No such {self.kind} in this plot.")
        return item

    def read(self):
        view = self.view
        item = self.item()
        through = PLOT_ELEMENT_LINKS[self.kind][1]
        links = through.objects.filter(
            plotelement__plot=view.plot, **{through.item_field: item}
        )
        if not view.is_gm:
            links = links.filter(is_visible=True)
        elements = sorted(
            {view.element_path(element_link.plotelement_id) for element_link in links}
        )
        is_visible = any(element_link.is_visible for element_link in links)
        body = item.description
        if view.is_gm and not is_visible:
            body = f"This {self.kind} is {HIDDEN}.\n\n{body}"
        return document(
            self.kind,
            item.name,
            body,
            description=snippet(item.description) or None,
            resource=view.resource(),
            editable=view.is_gm,
            fields=view.fields(MATERIAL_FIELDS),
            plot=view.plot_path(),
            elements=elements,
            **view.image(item),
        )

    def write(self, fields):
        self.view.require_edit()
        item = self.item()
        assign(item, fields, list(MATERIAL_FIELDS))
        item.save()
        return self.path

    def upload_image(self, image, *, slot="main", caption="", **copyright):
        """Only an item the reader sees: a hidden one is a 404 for players."""
        return self.view.upload_image(self.item(), image, slot, **copyright)

    def delete(self):
        """Delete it, or only unlink it here while another plot still uses it."""
        self.view.require_edit()
        item = self.item()
        if may_delete_linked(self.kind, item, self.view.plot):
            item.delete()
            return
        through = PLOT_ELEMENT_LINKS[self.kind][1]
        through.objects.filter(
            plotelement__plot=self.view.plot, **{through.item_field: item}
        ).delete()


NPC_FIELDS = (
    "name",
    "role",
    "note",
    "pronoun",
    "lineage",
    "variant",
    "size",
    "weight",
    "languages",
)


def lineage_choices(plot):
    """The lineages an NPC of ``plot`` may have, as ``id (name)``."""
    return ", ".join(
        f"{lineage.pk} ({lineage}{', NPC only' if lineage.npc_only else ''})"
        for lineage in plot_lineages(plot).order_by("pk")
    )


def variant_names(variants):
    """``variants`` as ``id (name)``."""
    return ", ".join(
        f"{variant.pk} ({variant}{', NPC only' if variant.npc_only else ''})"
        for variant in variants
    )


def choose_variant(variants, value):
    """The one of ``variants`` that ``value`` names by id or exact name (in any
    language); the error lists them."""
    for variant in variants:
        names = {variant.name_de, variant.name_en}
        if isinstance(value, str) and value.strip():
            if value.strip().casefold() in {n.casefold() for n in names if n}:
                return variant
        elif not isinstance(value, bool) and value == variant.pk:
            return variant
    raise ValidationError(
        f"variant: no choice '{value}'; use an id or name of: "
        f"{variant_names(variants) or 'none on offer'}"
    )


def variant_hint(plot, pregen):
    """What the field ``variant`` takes, for the intro of the lists."""
    several = "; ".join(
        f"{lineage.pk} ({lineage}): {variant_names(variants)}"
        for lineage, variants in variant_choices(plot, pregen).items()
    )
    return (
        "variant (the kind of its lineage, such as the model of an android; an "
        "id or name, required for a lineage with several to choose from. "
        + (f"By lineage: {several}. Any other lineage" if several else "Here every one")
        + " has one at most, which the character gets without this field)"
    )


class NpcList(PlotDoc):
    """``/plots/<id>/npcs/index.md``; writing creates a quick NPC, or with
    ``pregen: true`` a predefined character (``PregenList``).

    The character helpers are imported where they are used, as ``data``
    imports this module.
    """

    #: Whether a write creates a predefined character unless ``pregen`` says.
    pregen = False

    def field_intro(self):
        """The fields a write takes, for the list's intro."""
        from apps.knowledge.kinds.data import pronoun_choices

        plot = self.view.plot
        return (
            "fields: name, role, note (Markdown), pronoun (an id: "
            f"{pronoun_choices()}), lineage (an id: {lineage_choices(plot)}), "
            f"{variant_hint(plot, self.pregen)}, "
            "size (height in cm, 1 to 1000), weight (in kg, 1 to 10000), "
            "languages (a list of language names or ids of the plot's world; a "
            "wrong one is refused with the choices), create_anyway (true to "
            "create one although a character of the plot has that name)"
        )

    def read(self):
        intro = ""
        if self.view.is_gm:
            plot = self.view.plot
            intro = (
                f"Write to this list to create an NPC; {self.field_intro()}, "
                "element (the path of the element to link it to; without one "
                "the NPC is on the plot in no scene, to link later), pregen (true creates a predefined "
                "character for players to pick instead, which no element links; "
                f"see {link('pregens', plot=plot.pk)}). Set the pronoun, "
                "lineage, size, weight and languages that fit the NPC; without "
                f"a pronoun it gets {default_pronoun()}, without a lineage "
                f"{default_lineage(plot)}. NPC-only lineages are for NPCs like "
                "this one. Its link starts hidden from players."
            )
        sections = {"NPCs": self.view.npc_entries()}
        return index(f"{self.view.plot.name}: NPCs", sections, intro)

    def write(self, fields):
        from apps.knowledge.kinds.character_relations import catalog_object
        from apps.knowledge.kinds.character_traits import LanguagesRelation
        from apps.knowledge.kinds.data import BODY_FIELDS, body_value, choose_pronoun

        view = self.view
        view.require_edit()
        fields = dict(fields)
        pregen = fields.pop("pregen", self.pregen)
        if not isinstance(pregen, bool):
            raise ValidationError("pregen: expected true or false")
        value = fields.pop("element", None)
        if pregen and value is not None:
            raise ValidationError(
                "element: no element links a predefined character; leave it out."
            )
        element = None if value is None else view.resolve_element(value, "element")
        allowed = (*NPC_FIELDS, "create_anyway")
        unknown = sorted(set(fields) - set(allowed))
        if unknown:
            extra = "pregen" if self.pregen else "element, pregen"
            raise ValidationError(
                f"unknown field '{unknown[0]}'; writable: {', '.join(allowed)}, {extra}"
            )
        details = {}
        if "pronoun" in fields:
            details["pronoun"] = choose_pronoun(fields.pop("pronoun"))
        if "lineage" in fields:
            details["lineage"] = catalog_object(
                plot_lineages(view.plot),
                fields.pop("lineage"),
                "lineage",
                lineage_choices(view.plot),
            )
        lineage = details.get("lineage") or default_lineage(view.plot)
        variants = list(plot_variants(view.plot, lineage, pregen))
        value = fields.pop("variant", None)
        if value is not None:
            details["variant"] = choose_variant(variants, value)
        elif len(variants) > 1:
            raise ValidationError(
                f"variant: required, as the lineage {lineage} has several; use an "
                f"id or name of: {variant_names(variants)}"
            )
        for name in BODY_FIELDS:
            if name in fields:
                details[name] = body_value(name, fields.pop(name))
        languages = fields.pop("languages", [])
        if not isinstance(languages, list):
            raise ValidationError("languages: expected a list of language ids or names")
        form = QuickNpcForm(fields, plot=view.plot, pregen=pregen, ask_variant=False)
        if not form.is_valid():
            raise ValidationError(form.errors.as_data())
        relation = LanguagesRelation().for_user(self.user)
        # The languages are looked up in the new NPC's own scope; a wrong one
        # rolls the NPC back.
        with transaction.atomic():
            npc = create_quick_npc(
                view.plot,
                self.user,
                form.cleaned_data["name"],
                role=form.cleaned_data["role"],
                note=form.cleaned_data["note"],
                element=element,
                is_pregen=pregen,
                **details,
            )
            for language in relation.choose(npc, languages):
                relation.add(npc, language, {}, check_slots=False)
        return character_path(npc)


class PregenList(NpcList):
    """``/plots/<id>/pregens/index.md``: the predefined characters no player
    has taken yet; writing creates one. Players of the campaign read the list
    too, with a path where they may open the sheet."""

    pregen = True

    def read(self):
        view = self.view
        intro = (
            "Players choose one of these characters when they join a campaign "
            "with this plot. "
            + (
                "Players may also create a character of their own."
                if view.plot.custom_characters_allowed
                else "Players may not create a character of their own."
            )
        )
        if view.is_gm:
            intro += (
                f" Write to this list to create one; {self.field_intro()}. No "
                "element links it. Without a lineage it gets "
                f"{default_lineage(view.plot)}. To turn a plot NPC into one, or "
                "back, write is_pregen in its character document. Players see "
                "it as soon as they may join."
            )
        sections = {"Predefined characters": view.pregen_entries()}
        return index(f"{view.plot.name}: predefined characters", sections, intro)


def may_match(query):
    """Plots with ``query`` in any text of their own, of their elements or of
    their material. It only narrows the search; ``PlotView`` decides what a
    reader sees."""

    def contains(*fields):
        match = Q()
        for field in fields:
            match |= Q(**{f"{field}__icontains": query})
        return match

    elements = PlotElement.objects.filter(
        contains("name", "player_summary", "gm_notes")
    )
    match = contains("name", "player_abstract", "gm_description")
    match |= Q(pk__in=elements.values("plot"))
    for model in (Handout, Location):
        material = model.objects.filter(contains("name", "description"))
        match |= Q(pk__in=material.values("plot"))
    return match


def plot_world(plot, user):
    """The path of ``plot``'s world, its name if it has no path; None if ``user``
    may not read it, as a private world is not even named to others."""
    world = resolve.plot_world(plot)
    if world is None or not readable_worlds(user).filter(pk=world.pk).exists():
        return None
    return link("world", world=world.slug) if world.slug else world.name


@searcher
def search_plots(ctx, query):
    """Names, then texts, of the plots, elements, handouts and locations
    ``ctx.user`` sees."""
    plots = Plot.objects.filter(campaign__in=participated_campaigns(ctx.user))
    if ctx.user.is_staff:
        plots = plots | Plot.objects.templates()
    plots = plots.filter(may_match(query)).select_related("campaign")
    plots = plots.distinct().order_by("name")
    results = [PlotView(plot, ctx.user).search(query) for plot in plots]
    for names, _texts in results:
        yield from names
    for _names, texts in results:
        yield from texts


patterns = [
    path("plots/<int:plot>.md", PlotConcept, name="plot"),
    path("plots/<int:plot>/index.md", PlotIndex, name="plot-index"),
    path("plots/<int:plot>/elements/index.md", ElementList, name="elements"),
    path("plots/<int:plot>/elements/<int:id>.md", ElementConcept, name="element"),
    path(
        "plots/<int:plot>/handouts/index.md",
        MaterialList,
        {"kind": "handout"},
        name="handouts",
    ),
    path(
        "plots/<int:plot>/handouts/<int:id>.md",
        MaterialConcept,
        {"kind": "handout"},
        name="handout",
    ),
    path(
        "plots/<int:plot>/locations/index.md",
        MaterialList,
        {"kind": "location"},
        name="locations",
    ),
    path(
        "plots/<int:plot>/locations/<int:id>.md",
        MaterialConcept,
        {"kind": "location"},
        name="location",
    ),
    path("plots/<int:plot>/npcs/index.md", NpcList, name="npcs"),
    path("plots/<int:plot>/pregens/index.md", PregenList, name="pregens"),
]
