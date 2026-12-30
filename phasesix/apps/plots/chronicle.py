"""Chronicles: master plots told on public pages, safe for players.

A master is canon of its world. Its chronicle shows the abstract, the
chapters and scenes with their player summaries, and the locations and
handouts. The visibility flags are ignored, as a master hides everything from
players again (see ``Plot.make_master``). The GM-only holding element is left
out with what it holds.

Two pages tell a chronicle, the world's chronicle page
(``ChronicleDetailView``) and the library page (``PlotLibraryDetailView``),
both through ``chronicle_context`` and ``plots/_chronicle_page.html``. Its GM
content (the GM description, the chapters' and scenes' GM notes, the NPCs
with their notes and the foes) follows in collapsed spoiler blocks for who
``may_see_spoilers``: every visitor. The plot's predefined characters are
for everyone too, above the NPCs, with their private notes sealed as well.

A shared link previews the chronicle (``Chronicle.opengraph``) with player
text only, never the GM content behind the spoilers.
"""

import re
from collections import defaultdict

from django.db.models import F
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.http import urlencode

from apps.characters.models import Character
from apps.content_warnings.lists import plot_warnings
from apps.plots.models import (
    Handout,
    Location,
    Plot,
    PlotElementHandout,
    PlotElementLocation,
)
from apps.plots.visibility import roman_numeral
from apps.rules.models import Foe
from apps.worlds import resolve
from apps.worlds.opengraph import world_images
from apps.worlds.wiki_links import WikiLinks
from phasesix.opengraph import OpenGraph, first_image, summary


def world_chronicles(world, user):
    """The masters ``user`` may see of the world's extension: those with a
    place in the suggested play order first (``Plot.play_order``, set on the
    curators desk), then the others, newest first.

    A world without an extension (a game master's own world) and the default
    world, whose generic extension the own worlds' campaigns share, have none.
    """
    if world.extension_id is None or world.is_default:
        return Plot.objects.none()
    return (
        library_plots(user)
        .filter(world_extension_id=world.extension_id)
        .order_by(F("play_order").asc(nulls_last=True), "-created_at", "-pk")
    )


def library_plots(user, world=None):
    """The masters ``user`` may see on the material page: the brand world's
    in their play order (see ``world_chronicles``), or every world's on the
    generic site, by world (the extensions' ``ordering``, then identifier), within a
    world in play order as on its page."""
    if world is not None:
        return world_chronicles(world, user)
    return (
        Plot.objects.available_to(user)
        .with_has_pregens()
        .select_related("world_extension", "epoch_extension")
        .order_by(
            "world_extension__ordering",
            "world_extension__identifier",
            "world_extension_id",
            F("play_order").asc(nulls_last=True),
            "-created_at",
            "-pk",
        )
    )


def ranked_chronicles(plots, among=None):
    """The plots as a list, each with ``play_rank``: its place in its world's
    suggested order among ``among`` (default: ``plots``; all of one world),
    counting 1, 2, 3 ..., or None without a ``play_order``. Only plots the
    visitor sees are counted, so a hidden private plot leaves no gap, and a
    list narrowed by filters keeps the ranks of the whole order when
    ``among`` is the unfiltered one. ``play_numeral`` is the rank as cards
    show it (I, II, III ...). ``play_optional`` marks a plot without a
    place when the order has any: optional, playable at any point.
    """
    plots = list(plots)
    among = plots if among is None else among
    ordered = sorted(
        (plot for plot in among if plot.play_order is not None),
        key=lambda plot: plot.play_order,
    )
    ranks = {plot.pk: rank for rank, plot in enumerate(ordered, start=1)}
    for plot in plots:
        plot.play_rank = ranks.get(plot.pk)
        plot.play_numeral = roman_numeral(plot.play_rank) if plot.play_rank else ""
        # Without a place in a world that has an order: optional, it fits in
        # anywhere (user decision 2026-11-17, no field of its own).
        plot.play_optional = bool(ranks) and plot.play_rank is None
    return plots


def may_see_spoilers(plot, user):
    """Whether ``user`` may open a chronicle's GM content, the single switch
    for both pages.

    Everyone may (user decision, 2026-11-11): the GM content waits collapsed
    behind spoiler toggles, so a game master can judge a plot before adopting
    it, and anyone who opens a spoiler, anonymous visitors included, reads it.
    """
    return True


def chronicle_context(plot, user, world, page_url):
    """The context of ``plots/_chronicle_page.html`` for ``plot`` and ``user``;
    ``world`` resolves its wiki links (None: they stay plain text) and
    ``page_url`` is the path of the page that tells the chronicle.

    Each predefined character gets ``sheet_url``, the read-only sheet if
    ``user`` may open it (``Character.may_view_sheet``), else None. ``tables``
    are the plot's virtual tables ``user`` may look at in the read-only
    preview (``table_phasesix.host.may_preview``: whoever may read this chronicle), each
    with ``preview_url``, which leads back to ``page_url``. While the plot's game is
    archived (on the game's management screen) its tables don't open: ``tables`` is empty,
    ``table_archived`` is set if the plot has one, and ``table_manage_url`` is the screen
    that restores it, for whoever may edit the plot (its staff).
    ``content_warnings`` are the plot's, all of them, in the author's order;
    ``content_warnings_described`` tells whether one has a description (the
    page's "Descriptions" disclosure).
    """
    chronicle = Chronicle(plot)
    for pregen in chronicle.pregens:
        pregen.sheet_url = (
            pregen.get_absolute_url() if pregen.may_view_sheet(user) else None
        )
    from apps.table_phasesix import bridge
    from apps.table_phasesix.host import may_preview

    previewable = may_preview(bridge.Scope(plot=plot), user)
    tables = list(bridge.tables_of(plot).order_by("name", "pk")) if previewable else []
    archived = bridge.archived_game(plot) if tables else None
    table_manage_url = None
    if archived is not None:
        tables = []
        if plot.may_edit(user):
            table_manage_url = bridge.game_screen_url(archived)
    for table in tables:
        preview_url = reverse("table:preview", kwargs={"pk": table.pk})
        table.preview_url = f"{preview_url}?{urlencode({'back': page_url})}"
    content_warnings = plot_warnings(plot)
    return {
        "chronicle": chronicle,
        "gm_view": may_see_spoilers(plot, user),
        "wiki_links": WikiLinks(world),
        "may_edit_plot": plot.may_edit(user),
        "tables": tables,
        "table_archived": archived is not None,
        "table_manage_url": table_manage_url,
        "opengraph": chronicle.opengraph,
        "content_warnings": content_warnings,
        "content_warnings_described": any(
            entry.description for entry in content_warnings
        ),
    }


# A drop cap spans about two lines: the opening paragraph needs this many
# letters (two full lines and more on a desktop) for it not to look cut off.
DROP_CAP_MIN_LETTERS = 140


def opening_paragraph(text):
    """The first paragraph of a markup text as plain words: wiki links become
    their label, markup characters go; empty when it opens with a heading, a
    list or a quote, which a drop cap does not suit."""
    block = next(
        (part.strip() for part in re.split(r"\n\s*\n", text or "") if part.strip()), ""
    )
    if not block or block[0] in "#->*|":
        return ""
    block = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", block)
    return re.sub(r"[*_`~]", "", " ".join(block.split()))


class Chronicle:
    def __init__(self, plot):
        self.plot = plot

    @cached_property
    def opening_drop_cap(self):
        """Whether the abstract opens with a drop cap: only before a paragraph
        long enough to run beside it."""
        return len(opening_paragraph(self.plot.player_abstract)) >= DROP_CAP_MIN_LETTERS

    @cached_property
    def _elements(self):
        elements = list(self.plot.plotelement_set.order_by("ordering", "pk"))
        children = defaultdict(list)
        for element in elements:
            children[element.parent_id].append(element)
        roots = children[None]
        shown = []

        def attach(element):
            shown.append(element.id)
            element.scenes = children[element.id]
            for scene in element.scenes:
                attach(scene)

        for root in roots:
            attach(root)
        return roots, shown

    @cached_property
    def elements(self):
        """Every shown element in reading order: a chapter, then its scenes."""
        roots, _ = self._elements
        ordered = []

        def walk(element):
            ordered.append(element)
            for scene in element.scenes:
                walk(scene)

        for root in roots:
            walk(root)
        return ordered

    @cached_property
    def opengraph(self):
        """The share preview: the abstract, else the first player summary of
        its chapters and scenes, and an image (``share_images``). Only text
        for players: no GM description, GM notes or NPCs."""
        description = summary(self.plot.player_abstract) or next(
            (
                text
                for text in (summary(e.player_summary) for e in self.elements)
                if text
            ),
            "",
        )
        image, alt = first_image(self.share_images())
        return OpenGraph(description=description, image=image, image_alt=alt)

    def share_images(self):
        """``(object, field_name, alt)`` of the images a preview may show,
        best first, each looked up only when the ones before it are missing:
        the plot's image and backdrop, the locations and handouts in reading
        order (a scene's locations before its handouts), the predefined
        characters, then its world's images. NPCs and foes are GM content and
        never show."""
        yield self.plot, "image", self.plot
        yield self.plot, "backdrop_image", self.plot
        order = {element.pk: index for index, element in enumerate(self.elements)}
        links = [
            *PlotElementLocation.objects.filter(plotelement_id__in=order)
            .exclude(location__image="")
            .exclude(location__image=None)
            .select_related("location"),
            *PlotElementHandout.objects.filter(plotelement_id__in=order)
            .exclude(handout__image="")
            .exclude(handout__image=None)
            .select_related("handout"),
        ]
        links.sort(
            key=lambda link: (
                order[link.plotelement_id],
                isinstance(link, PlotElementHandout),
                link.pk,
            )
        )
        for link in links:
            yield link.item, "image", link.item
        for pregen in self.pregens:
            yield pregen, "image", pregen
        world = resolve.plot_world(self.plot)
        if world is not None:
            yield from world_images(world)

    @cached_property
    def chapters(self):
        """The root elements, numbered, with their ``scenes`` below them."""
        roots, _ = self._elements
        for number, chapter in enumerate(roots, start=1):
            chapter.chapter_numeral = roman_numeral(number)
        return roots

    def _linked(self, model):
        _, shown = self._elements
        return (
            model.objects.filter(plotelement__in=shown)
            .distinct()
            .order_by("name", "pk")
        )

    @cached_property
    def locations(self):
        return list(self._linked(Location))

    @cached_property
    def handouts(self):
        return list(self._linked(Handout))

    @cached_property
    def foes(self):
        """The foes the shown elements link, for the cast's sealed foe list
        (with ``gm_view``): the rules' foes and the plot's own homebrew ones,
        never another owner's homebrew foe."""
        _, shown = self._elements
        foes = Foe.objects.filter(plotelement__in=shown).distinct()
        # The name is translated (name_de, name_en): sort in the active language.
        return sorted(
            (
                foe
                for foe in foes
                if not foe.is_homebrew or foe.homebrew_plot_id == self.plot.pk
            ),
            key=lambda foe: (str(foe.name).casefold(), foe.pk),
        )

    @cached_property
    def npcs(self):
        """The plot's own NPCs that the shown elements link, shown with
        ``gm_view``. Each carries its notes split into
        ``public_notes`` and ``gm_notes`` (the private ones, GM-only)."""
        return with_split_notes(
            self._linked(Character).filter(
                plot=self.plot, campaign__isnull=True, is_pregen=False
            )
        )

    @cached_property
    def pregens(self):
        """The plot's predefined characters, shown to everyone: players pick
        one when they join. Their notes are split like the NPCs' (``npcs``)."""
        return with_split_notes(self.plot.pregens().order_by("name", "pk"))


def with_split_notes(characters):
    """``characters`` as a list, each with its notes split into
    ``public_notes`` and ``gm_notes`` (the private ones)."""
    characters = list(characters.with_wiki_page().prefetch_related("characternote_set"))
    for character in characters:
        notes = character.characternote_set.all()
        character.public_notes = [note for note in notes if not note.is_private]
        character.gm_notes = [note for note in notes if note.is_private]
    return characters
