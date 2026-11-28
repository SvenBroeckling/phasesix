"""The searchable object card list's own requests (searchable_object_card_list.js).

The pages and modals that show the list (``portal/_searchable_object_card_list.html``)
answer three kinds of GET at the same URL:

- without the parameters below: the page or modal as always, with the open tab's first
  cards and the homebrew tab's inline and the other tabs as empty placeholders;
- ``?pane=<key>[&q=…][&<filter>=…][&offset=n]``: one page of a tab's cards
  (``portal/_searchable_object_card_page.html``), loaded when the tab opens and by
  "Show more";
- ``?search=1[&q=…][&<filter>=…][&open=<key>]``: JSON with the matches per tab, the tab to
  show and its first cards (``CharacterObject.search_response``).

The view builds its ``CharacterObject`` as for the page, so the same permission checks
and scoping apply to every part.
"""

from urllib.parse import urlencode

from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.utils.functional import cached_property

from apps.characters.character_objects import CREATE_TAB, HOMEBREW_PANE

PAGE_TEMPLATE = "portal/_searchable_object_card_page.html"

# No list has this many objects; a larger offset is cut down to it, since Postgres
# refuses an OFFSET beyond its bigint range.
MAX_OFFSET = 10**6


def card_context(request, character_object, add_button=False):
    """What a card of the list needs (``portal/_searchable_object_card.html`` and the
    widget behind it), for the shell's inline tabs and the fragments alike."""
    return {
        "character_object": character_object,
        "card_template": character_object.card_template,
        "budget": character_object.budget,
        "owned_ids": character_object.owned_ids,
        "add_button": add_button,
        # Public pages link the cards to their detail pages; a character's or a
        # campaign's list does not.
        "link_to_detail": character_object.character_or_campaign is None,
        "world": request.world,
        "request": request,
    }


def list_url(request, character_object):
    """The URL the list asks for its tabs and searches: this request's path with
    what the list itself depends on, built from the ``character_object`` and not
    copied from the request, so a modal keeps its campaign (only a campaign's own
    modal names it), its place in a plot and the omitted category list."""
    params = {}
    if character_object.character is None and character_object.campaign is not None:
        params["campaign_pk"] = character_object.campaign.pk
    if request.GET.get("place") == "plot":
        params["place"] = "plot"
    if character_object.omit_category_qs:
        params["omit_category_list"] = "true"
    return f"{request.path}?{urlencode(params)}" if params else request.path


def read_offset(params):
    """The ``offset`` parameter as an int from 0 to ``MAX_OFFSET``; 0 for anything else."""
    try:
        offset = int(params.get("offset", 0))
    except ValueError:
        return 0
    return min(max(offset, 0), MAX_OFFSET)


def render_page(request, context, character_object, key, q, chosen, offset=0):
    """One page of the cards of tab ``key`` (``Http404`` for an unknown tab)."""
    page = character_object.pane_page(key, q, chosen, offset)
    return render_to_string(
        PAGE_TEMPLATE,
        {**context, "pane": character_object.pane(key), "page": page},
        request=request,
    )


def card_list_response(request, character_object, add_button=False):
    """The answer to the list's own GET (``?search=1`` or ``?pane=…``), or None for
    the page or modal itself."""
    params = request.GET
    if "search" not in params and "pane" not in params:
        return None
    q, chosen = character_object.read_search(params)
    context = card_context(request, character_object, add_button)
    if "search" in params:
        answer = character_object.search_response(q, chosen, params.get("open") or None)
        opened = answer["open"]
        answer["html"] = (
            render_page(request, context, character_object, opened, q, chosen)
            if opened not in (None, CREATE_TAB)
            else ""
        )
        return JsonResponse(answer)
    return HttpResponse(
        render_page(
            request,
            context,
            character_object,
            params["pane"],
            q,
            chosen,
            read_offset(params),
        )
    )


def inline_panes(request, character_object, q="", chosen=None):
    """``[(pane, page or None)]`` in nav order for the shell: the open tab (a
    category) and the homebrew tab come with their first cards, the others load
    when they open. A list opened with a search or filters (``q``, ``chosen``)
    starts with their matches; the list's script then searches once to show the
    other tabs' matches."""
    initial = character_object.initial_pane
    return [
        (
            pane,
            character_object.pane_page(pane.key, q, chosen)
            if pane.key in (initial, HOMEBREW_PANE)
            else None,
        )
        for pane in character_object.panes
    ]


class CardListMixin:
    """A view that shows a searchable object card list: it answers the list's own
    requests (``card_list_response``) and puts the list's ``character_object`` into
    the page's context. ``get_character_object`` builds it; a view that builds it in
    ``dispatch`` sets ``self.character_object`` instead."""

    card_list_add_button = False

    def get_character_object(self):
        raise NotImplementedError

    @cached_property
    def character_object(self):
        return self.get_character_object()

    def get(self, request, *args, **kwargs):
        response = card_list_response(
            request, self.character_object, self.card_list_add_button
        )
        if response is not None:
            return response
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["character_object"] = self.character_object
        return context
