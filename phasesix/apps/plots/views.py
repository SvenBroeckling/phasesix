import logging
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.forms import modelform_factory
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseRedirect,
    JsonResponse,
    QueryDict,
)
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.html import escape
from django.utils.translation import gettext as _
from django.views import View
from django.views.generic import (
    CreateView,
    DetailView,
    FormView,
    TemplateView,
    UpdateView,
)

from apps.campaigns.access import require_campaign_visible
from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.content_warnings.lists import plot_warnings_prefetch
from apps.plots.canon import mastering_preview, report_messages
from apps.plots.chronicle import (
    chronicle_context,
    library_plots,
    ranked_chronicles,
)
from apps.plots.forms import (
    HandoutForm,
    LocationForm,
    MasterPlotDetailsForm,
    MasterPlotForm,
    PlotElementForm,
    PlotForm,
    PlotFromDescriptionForm,
    PlotNpcForm,
    QuickNpcForm,
)
from apps.plots.kickoff import (
    PlotKickoffForm,
    create_own_plot,
    kick_off_plot,
    kickoff_context,
    needs_kickoff,
)
from apps.plots.models import (
    LENGTH_BAND_LABELS,
    LENGTH_BANDS,
    PLOT_ELEMENT_LINKS,
    Handout,
    Location,
    Plot,
    PlotElement,
    PlotElementFoe,
    may_delete_linked,
    unlinked_fate,
)
from apps.plots.npcs import NPC_ROLE_SUGGESTIONS, create_quick_npc
from apps.plots.openai import PlotOpenAIService
from apps.plots.pickers import Picker, PickerFilter, PickerGroup, render_picker
from apps.plots.visibility import (
    PLOT_CONTENT_KINDS,
    PlotContent,
    campaign_plot_context,
    find_display_element,
    is_player_preview,
    part_states,
    parts_states,
)
from apps.portal.models import user_may_use_ai
from apps.rules.models import Extension, Foe
from apps.rules.templatetags.rules_extras import phasesix_markup
from apps.worlds import resolve
from apps.worlds.models import World
from apps.worlds.shown import add_fallback_hints
from apps.worlds.wiki_links import WikiLinks

logger = logging.getLogger(__name__)


def may_manage_plot_npc(user, plot, character):
    """The game master manages the NPCs of a campaign plot; on a template, its creator.

    A master's own NPCs belong to whoever may edit the master (staff).
    """
    if plot.campaign_id:
        return plot.campaign.may_edit(user)
    if plot.is_master and character.plot_id == plot.id and plot.may_edit(user):
        return True
    return character.created_by_id == user.id


class PlotEditMixin(LoginRequiredMixin):
    """Only users who may edit the plot (its campaign's game master) get through.

    Anonymous users are sent to the login page; subclasses resolve the plot in
    ``get_plot()``, which runs only for logged-in users so a 404 leaks nothing.
    """

    def get_plot(self):
        return get_object_or_404(Plot, id=self.kwargs["plot_pk"])

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.plot = self.get_plot()
        if not self.plot.may_edit(request.user):
            raise PermissionDenied()
        return super().dispatch(request, *args, **kwargs)


class PlotElementEditMixin(PlotEditMixin):
    """Resolves ``self.plot_element`` from the URL and checks its plot."""

    plot_element_kwarg = "plot_element_pk"

    def get_plot(self):
        self.plot_element = get_object_or_404(
            PlotElement.objects.select_related("plot__campaign"),
            id=self.kwargs[self.plot_element_kwarg],
        )
        return self.plot_element.plot


class XhrReorderPlotElementView(LoginRequiredMixin, View):
    def post(self, request, *args, **kwargs):
        parent_id = request.POST.get("parent_id")
        element_ids = request.POST.getlist("element_ids[]")
        ids = element_ids if parent_id == "root" else [parent_id or "", *element_ids]
        if not all(value.isdecimal() and int(value) < 2**31 for value in ids):
            return HttpResponseBadRequest()

        if parent_id == "root":
            parent = None
        else:
            parent = get_object_or_404(PlotElement, id=parent_id)

        plot_ids = set(
            PlotElement.objects.filter(id__in=element_ids).values_list(
                "plot_id", flat=True
            )
        )
        if parent is not None:
            plot_ids.add(parent.plot_id)
        if len(plot_ids) > 1:
            raise PermissionDenied()
        for plot in Plot.objects.filter(id__in=plot_ids).select_related("campaign"):
            if not plot.may_edit(request.user):
                raise PermissionDenied()

        for index, element_id in enumerate(element_ids):
            PlotElement.objects.filter(id=element_id).update(
                parent=parent, ordering=index
            )

        return JsonResponse({"status": "ok"})


def _campaign_plot(campaign_pk, plot_pk):
    plot = get_object_or_404(Plot, id=plot_pk)
    campaign = get_object_or_404(Campaign, id=campaign_pk)
    if plot.campaign_id != campaign.id:
        raise PermissionDenied()
    return plot, campaign


class XhrCampaignPlotViewFragment(View):
    def get(self, request, *args, **kwargs):
        plot, campaign = _campaign_plot(kwargs["campaign_pk"], kwargs["plot_pk"])
        require_campaign_visible(request, campaign)
        return render(
            request,
            "plots/fragments/campaign_plot_view.html",
            campaign_plot_context(
                plot,
                campaign,
                request.user,
                as_player=is_player_preview(request, campaign),
            ),
        )


class XhrCampaignPlotRegisterView(View):
    def get(self, request, *args, **kwargs):
        plot, campaign = _campaign_plot(kwargs["campaign_pk"], kwargs["plot_pk"])
        require_campaign_visible(request, campaign)
        as_player = is_player_preview(request, campaign)
        may_edit = campaign.may_edit(request.user) and not as_player
        return render(
            request,
            "campaigns/plot/_register.html",
            {
                "plot": plot,
                "campaign": campaign,
                "content": PlotContent(
                    plot, campaign, request.user, as_player=as_player
                ),
                "may_edit": may_edit,
                "can_edit": may_edit,
                "as_player": as_player,
            },
        )


class XhrCampaignPlotElementView(View):
    """One spine node without its children, as the viewer sees it."""

    def get(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["campaign_pk"])
        require_campaign_visible(request, campaign)
        element = get_object_or_404(
            PlotElement, id=kwargs["pk"], plot__campaign=campaign
        )
        context = campaign_plot_context(
            element.plot,
            campaign,
            request.user,
            as_player=is_player_preview(request, campaign),
        )
        context["element"] = find_display_element(context["chapters"], element.id)
        if context["element"] is None:
            return HttpResponse("")
        return render(request, "campaigns/plot/_spine_node_main.html", context)


class MasterPlotMixin(PlotEditMixin):
    """A master plot (no campaign), for those who may edit it: staff."""

    def get_plot(self):
        return get_object_or_404(Plot.objects.templates(), id=self.kwargs["plot_pk"])


def master_plot_context(plot, user):
    """Context for a master's editor: the plot view without a campaign."""
    return campaign_plot_context(plot, None, user)


class XhrPlotKickoffView(PlotEditMixin, View):
    """Create the first chapters of a campaign plot from the kickoff wizard."""

    def get_plot(self):
        return get_object_or_404(
            Plot, id=self.kwargs["plot_pk"], campaign__isnull=False
        )

    def post(self, request, *args, **kwargs):
        if not needs_kickoff(self.plot):
            return HttpResponse(status=409)
        form = PlotKickoffForm(request.POST)
        if not form.is_valid():
            return render(
                request,
                "plots/kickoff/_form.html",
                kickoff_context(self.plot, form),
            )
        kick_off_plot(self.plot, request.user, form)
        return HttpResponseRedirect(self.plot.get_editor_url())


class XhrMasterPlotViewFragment(MasterPlotMixin, View):
    def get(self, request, *args, **kwargs):
        return render(
            request,
            "plots/fragments/campaign_plot_view.html",
            master_plot_context(self.plot, request.user),
        )


class XhrMasterPlotRegisterView(MasterPlotMixin, View):
    def get(self, request, *args, **kwargs):
        return render(
            request,
            "campaigns/plot/_register.html",
            {
                "plot": self.plot,
                "campaign": None,
                "content": PlotContent(self.plot, None, request.user),
                "may_edit": True,
                "can_edit": True,
            },
        )


class XhrMasterPlotElementView(MasterPlotMixin, View):
    """One spine node of a master without its children."""

    def get(self, request, *args, **kwargs):
        element = get_object_or_404(PlotElement, id=kwargs["pk"], plot=self.plot)
        context = campaign_plot_context(self.plot, None, request.user)
        context["element"] = find_display_element(context["chapters"], element.id)
        if context["element"] is None:
            return HttpResponse("")
        return render(request, "campaigns/plot/_spine_node_main.html", context)


class XhrMasterPlotSidebarView(MasterPlotMixin, DetailView):
    """A master's NPC, foe, location, handout or lore item in the sidebar, read only.

    The campaign sidebars show campaign actions (show to players, roll
    initiative); a master has no players, so none of them apply.
    """

    templates = {
        "npc": "campaigns/sidebar/character.html",
        "pregen": "campaigns/sidebar/character.html",
        "foe": "campaigns/sidebar/plot_foe.html",
        "location": "campaigns/sidebar/location.html",
        "handout": "campaigns/sidebar/handout.html",
        "item": "campaigns/sidebar/item.html",
    }

    def get_queryset(self):
        if self.kwargs["kind"] not in self.templates:
            raise Http404()
        kinds = {kind: register for register, kind in PLOT_CONTENT_KINDS.items()}
        kinds["pregen"] = "pregens"
        kinds["item"] = "items"
        return PlotContent(self.plot, None, self.request.user).queryset(
            kinds[self.kwargs["kind"]]
        )

    def get_template_names(self):
        return [self.templates[self.kwargs["kind"]]]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            {
                "campaign": None,
                "may_view": True,
                "may_edit": False,
                "wiki_links": WikiLinks.for_plot(self.plot),
            }
        )
        if self.kwargs["kind"] in ("npc", "pregen"):
            # The master's editors may open the NPC's sheet, so they get its game
            # values. The curators desk has no campaign socket: the panel shows
            # its own rolls.
            context["show_game_values"] = True
            panel_url = reverse("table:character_panel", kwargs={"pk": self.object.pk})
            context["character_panel_url"] = f"{panel_url}?toasts=1"
        return context


class XhrPlotElementVisibilityView(PlotElementEditMixin, View):
    """Toggle whether players see a part, or show or hide it with all its links."""

    plot_element_kwarg = "pk"

    def post(self, request, *args, **kwargs):
        element = self.plot_element
        action = kwargs["action"]
        if action == "toggle":
            element.is_visible = not element.is_visible
            element.save(update_fields=["is_visible"])
        elif action in {"show-all", "hide-all"}:
            element.is_visible = action == "show-all"
            with transaction.atomic():
                element.save(update_fields=["is_visible"])
                for _relation, through in PLOT_ELEMENT_LINKS.values():
                    through.objects.filter(plotelement=element).update(
                        is_visible=element.is_visible
                    )
        else:
            raise Http404()
        return JsonResponse(
            {
                "status": "ok",
                "element_id": element.id,
                "is_visible": element.is_visible,
                # The part and its ancestors, for patching the spine in place.
                "parts": part_states(element),
            }
        )


class PlotElementLinkMixin(PlotElementEditMixin):
    """Resolves ``self.link``, the element's link of ``kind`` to ``object_pk``."""

    plot_element_kwarg = "pk"

    def get_plot(self):
        plot = super().get_plot()
        if self.kwargs["kind"] not in PLOT_ELEMENT_LINKS:
            raise Http404()
        self.kind = self.kwargs["kind"]
        self.through = PLOT_ELEMENT_LINKS[self.kind][1]
        self.link = get_object_or_404(
            self.through.objects.filter(plotelement=self.plot_element),
            **{f"{self.through.item_field}_id": self.kwargs["object_pk"]},
        )
        return plot


class XhrTogglePlotElementLinkVisibilityView(PlotElementLinkMixin, View):
    """Toggle whether players see one link of a part."""

    def post(self, request, *args, **kwargs):
        link = self.link
        link.is_visible = not link.is_visible
        link.save(update_fields=["is_visible"])
        field = self.through.item_field
        return JsonResponse(
            {
                "status": "ok",
                "element_id": self.plot_element.id,
                "kind": self.kind,
                "object_id": self.kwargs["object_pk"],
                "is_visible": link.is_visible,
                "parts": part_states(self.plot_element),
                # The register lists the object as visible if any link is.
                "register_visible": self.through.objects.filter(
                    plotelement__plot=self.plot,
                    is_visible=True,
                    **{f"{field}_id": self.kwargs["object_pk"]},
                ).exists(),
            }
        )


class XhrPlotElementFoeCountView(PlotElementLinkMixin, View):
    """Set how many of a foe a scene has (``PlotElementFoe.count``, POST
    ``count``), within the model's bounds (1 to ``MAX_COUNT``).

    200 ``{"status", "element_id", "kind", "object_id", "count",
    "foe_count"}``, ``foe_count`` being the scene's foes summed over its
    links; 400 ``{"error"}`` for a count out of bounds or not a number.
    """

    def post(self, request, *args, **kwargs):
        form_class = modelform_factory(PlotElementFoe, fields=["count"])
        form = form_class(request.POST, instance=self.link)
        if not form.is_valid():
            errors = (error for field in form.errors.values() for error in field)
            return JsonResponse({"error": " ".join(errors)}, status=400)
        link = form.save(commit=False)
        # Only the count: the link's visibility may be toggled at the same moment.
        link.save(update_fields=["count"])
        foe_count = PlotElementFoe.objects.filter(
            plotelement=self.plot_element
        ).aggregate(total=Sum("count"))["total"]
        return JsonResponse(
            {
                "status": "ok",
                "element_id": self.plot_element.id,
                "kind": self.kind,
                "object_id": self.kwargs["object_pk"],
                "count": link.count,
                "foe_count": foe_count,
            }
        )


class XhrTogglePlotObjectVisibilityView(PlotEditMixin, View):
    """Show or hide an NPC, foe, location or handout in every part of the
    plot that links it: the register's switch.

    Players see the object if any of its links is visible (``PlotContent``),
    so a visible object is hidden everywhere and a hidden one shown
    everywhere. Objects no part of the plot links have no links to switch
    (404), and neither have predefined characters: the register lists them
    apart, without the switch.
    """

    def post(self, request, *args, **kwargs):
        kind = kwargs["kind"]
        if kind not in PLOT_ELEMENT_LINKS:
            raise Http404()
        through = PLOT_ELEMENT_LINKS[kind][1]
        object_pk = kwargs["object_pk"]
        links = through.objects.filter(
            plotelement__plot=self.plot, **{f"{through.item_field}_id": object_pk}
        )
        if kind == "npc":
            # As in PlotContent: a predefined character is no NPC, even if linked.
            links = links.exclude(character__in=self.plot.pregens())
        with transaction.atomic():
            # Locked, so a chip toggled meanwhile cannot interleave.
            rows = list(
                links.select_for_update(of=("self",)).values_list(
                    "plotelement_id", "is_visible"
                )
            )
            if not rows:
                raise Http404()
            is_visible = not any(visible for _element_id, visible in rows)
            links.update(is_visible=is_visible)
        element_ids = sorted({element_id for element_id, _visible in rows})
        return JsonResponse(
            {
                "status": "ok",
                "kind": kind,
                "object_id": object_pk,
                "is_visible": is_visible,
                "element_ids": element_ids,
                # The parts and their ancestors, for patching the spine in place.
                "parts": parts_states(self.plot.pk, element_ids),
            }
        )


class XhrRemovePlotElementLinkView(PlotElementLinkMixin, View):
    """Remove a link from this part (``scope=here``), from every part of the
    plot (``plot``), or delete the linked object completely (``delete``).

    Unlinking never deletes: what no element links any more stays on the plot,
    unassigned (``unlinked_fate``). A foe removed from every part also leaves
    the plot's foe pool.
    """

    scopes = ("here", "plot", "delete")

    def post(self, request, *args, **kwargs):
        # Action triggers post no body, so the scope may come in the query.
        scope = request.POST.get("scope") or request.GET.get("scope") or "here"
        if scope not in self.scopes:
            return HttpResponseBadRequest()
        item = self.link.item
        plot = self.plot
        if self.kind == "npc" and not may_manage_plot_npc(request.user, plot, item):
            raise PermissionDenied()
        if scope == "delete" and not may_delete_linked(self.kind, item, plot):
            raise PermissionDenied()

        with transaction.atomic():
            if scope == "delete":
                item.delete()
            else:
                links = self.through.objects.filter(**{self.through.item_field: item})
                if scope == "here":
                    links = links.filter(plotelement=self.plot_element)
                else:
                    links = links.filter(plotelement__plot=plot)
                links.delete()
                if scope == "plot" and self.kind == "foe":
                    plot.foes.remove(item)
        return JsonResponse({"status": "ok", "scope": scope})


class XhrRemovePlotElementLinkModalView(PlotElementLinkMixin, View):
    """The ways to remove a link, worded by what becomes of the object."""

    def get(self, request, *args, **kwargs):
        item = self.link.item
        plot = self.plot
        links = self.through.objects.filter(**{self.through.item_field: item})
        other_parts = (
            links.filter(plotelement__plot=plot)
            .exclude(plotelement=self.plot_element)
            .values("plotelement")
            .distinct()
            .count()
        )
        return render(
            request,
            "plots/xhr_remove_plot_element_link_modal.html",
            {
                "element": self.plot_element,
                "kind": self.kind,
                "item": item,
                "other_parts": other_parts,
                "fate": unlinked_fate(self.kind, item, plot),
                "offer_here": True,
                # A foe leaves the plot's pool this way, even from its only part.
                "offer_plot": bool(other_parts) or self.kind == "foe",
                "offer_delete": may_delete_linked(self.kind, item, plot),
            },
        )


class UnassignedPlotContentMixin(PlotEditMixin):
    """One of the plot's unassigned NPCs, foes, locations or handouts
    (``Plot.unassigned_<kind>s``), to delete from the register.

    NPCs follow the rules of ``scope=delete`` (``may_delete_linked``): only
    the plot's own, never player characters. A foe is rules content: it only
    leaves the plot's pool. Handouts and locations are deleted.
    """

    kinds = ("npc", "foe", "location", "handout")

    def get_item(self):
        kind = self.kwargs["kind"]
        if kind not in self.kinds:
            raise Http404()
        item = get_object_or_404(
            getattr(self.plot, f"unassigned_{kind}s")(), id=self.kwargs["pk"]
        )
        if kind == "npc" and not (
            may_manage_plot_npc(self.request.user, self.plot, item)
            and may_delete_linked("npc", item, self.plot)
        ):
            raise PermissionDenied()
        return item


class XhrDeleteUnassignedModalView(UnassignedPlotContentMixin, View):
    """Asks before an unassigned entry of the register is deleted (or, a foe,
    removed from the plot)."""

    def get(self, request, *args, **kwargs):
        return render(
            request,
            "plots/xhr_delete_unassigned_modal.html",
            {"plot": self.plot, "kind": self.kwargs["kind"], "item": self.get_item()},
        )


class DeleteUnassignedView(UnassignedPlotContentMixin, View):
    def post(self, request, *args, **kwargs):
        item = self.get_item()
        if self.kwargs["kind"] == "foe":
            self.plot.foes.remove(item)
        else:
            item.delete()
        return JsonResponse({"status": "ok"})


class XhrCreatePregenView(PlotEditMixin, View):
    """A new predefined character of the plot, made like a quick NPC (sidebar)."""

    template_name = "plots/sidebar/create_pregen.html"
    pregen = True
    url_name = "plots:create_pregen"

    def hint(self):
        return _(
            "Players choose one of these when they join a campaign with this "
            "plot. Fill in the full sheet later."
        )

    def render_form(self, form):
        return render(
            self.request,
            self.template_name,
            {
                "plot": self.plot,
                "pregen": self.pregen,
                "form": form,
                "role_suggestions": NPC_ROLE_SUGGESTIONS,
                "post_url": reverse(self.url_name, kwargs={"plot_pk": self.plot.pk}),
                "hint": self.hint(),
            },
        )

    def get(self, request, *args, **kwargs):
        return self.render_form(QuickNpcForm(plot=self.plot, pregen=self.pregen))

    def post(self, request, *args, **kwargs):
        form = QuickNpcForm(request.POST, plot=self.plot, pregen=self.pregen)
        if not form.is_valid():
            return self.render_form(form)
        character = create_quick_npc(
            self.plot,
            request.user,
            form.cleaned_data["name"],
            role=form.cleaned_data["role"],
            note=form.cleaned_data["note"],
            lineage=form.cleaned_data["lineage"],
            variant=form.cleaned_data["variant"],
            is_pregen=self.pregen,
        )
        response = HttpResponseRedirect(self.plot.get_editor_url())
        response["X-Object-Id"] = str(character.id)
        return response


class XhrCreateUnassignedNpcView(XhrCreatePregenView):
    """A new NPC of the plot that no scene links yet (register "+", sidebar)."""

    pregen = False
    url_name = "plots:create_unassigned_npc"

    def hint(self):
        return _(
            "The NPC waits under “Not in any scene” until you add it to a part. "
            "Fill in the full sheet later."
        )


class XhrCreateUnassignedMaterialView(PlotEditMixin, CreateView):
    """A new location or handout of the plot that no scene links yet
    (register "+", sidebar)."""

    template_name = "plots/sidebar/create_material.html"
    kind = None

    @property
    def model(self):
        return Location if self.kind == "location" else Handout

    def get_form_class(self):
        return LocationForm if self.kind == "location" else HandoutForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["kind"] = self.kind
        context["plot"] = self.plot
        context["post_url"] = reverse(
            f"plots:create_unassigned_{self.kind}", kwargs={"plot_pk": self.plot.pk}
        )
        return context

    def form_valid(self, form):
        form.instance.plot = self.plot
        response = super().form_valid(form)
        response["X-Object-Id"] = str(self.object.id)
        return response

    def get_success_url(self):
        return self.plot.get_editor_url()


class XhrCreateUnassignedLocationView(XhrCreateUnassignedMaterialView):
    kind = "location"


class XhrCreateUnassignedHandoutView(XhrCreateUnassignedMaterialView):
    kind = "handout"


class PlotCharacterSwitchMixin(PlotEditMixin):
    """Turning one of the plot's own NPCs into a predefined character, or back
    (``Character.set_pregen``)."""

    def get_character(self):
        character = get_object_or_404(
            self.plot.plot_npc_set.filter(campaign__isnull=True), id=self.kwargs["pk"]
        )
        if not may_manage_plot_npc(self.request.user, self.plot, character):
            raise PermissionDenied()
        return character


class XhrSwitchPregenModalView(PlotCharacterSwitchMixin, View):
    """Says what the switch does before it is done."""

    def get(self, request, *args, **kwargs):
        character = self.get_character()
        return render(
            request,
            "plots/xhr_switch_pregen_modal.html",
            {
                "plot": self.plot,
                "character": character,
                "link_count": character.plotelement_set.filter(plot=self.plot)
                .values("id")
                .distinct()
                .count(),
            },
        )


class SwitchPregenView(PlotCharacterSwitchMixin, View):
    """``?to=pregen`` or ``?to=npc``: the target, so a second click changes nothing.

    A new predefined character leaves the parts that linked it: ``unlinked``
    lists them and ``parts`` what players now see of them and their
    ancestors, so the spine updates just those parts in place.
    """

    targets = {"pregen": True, "npc": False}

    def post(self, request, *args, **kwargs):
        target = request.GET.get("to")
        if target not in self.targets:
            return HttpResponseBadRequest()
        character = self.get_character()
        unlinked = []
        if self.targets[target] and not character.is_pregen:
            unlinked = list(
                character.plotelement_set.filter(plot=self.plot)
                .order_by("id")
                .distinct()
            )
        character.set_pregen(self.targets[target])
        parts = {}
        for element in unlinked:
            parts.update(part_states(element))
        return JsonResponse(
            {
                "status": "ok",
                "is_pregen": character.is_pregen,
                "unlinked": [element.id for element in unlinked],
                "parts": parts,
            }
        )


class XhrQuickCreatePlotElementView(PlotEditMixin, View):
    def post(self, request, *args, **kwargs):
        plot = self.plot
        parent = None
        if self.kwargs.get("parent_pk"):
            parent = get_object_or_404(
                PlotElement, id=self.kwargs["parent_pk"], plot=plot
            )
        PlotElement.objects.filter(plot=plot, parent=parent).update(
            ordering=F("ordering") + 1
        )
        element = PlotElement.objects.create(
            plot=plot,
            parent=parent,
            name=_("New plot element"),
            ordering=0,
        )
        return JsonResponse(
            {
                "status": "ok",
                "plot_id": plot.id,
                "parent_id": parent.id if parent else "root",
                "element_id": element.id,
            }
        )


# Fields the inline editor (``inline_edit.js``) saves one at a time. A master
# also carries what ``for_campaign`` matches it by, its language and its image.
INLINE_PLOT_FIELDS = ("name", "player_abstract", "gm_description")
INLINE_MASTER_PLOT_FIELDS = (
    *INLINE_PLOT_FIELDS,
    "world_extension",
    "epoch_extension",
    "language",
    "extensions",
    "epoch_extensions",
    "image",
)
# Many-to-many fields of the inline editor: saved with ``save_m2m``.
INLINE_M2M_FIELDS = {"extensions", "epoch_extensions"}
INLINE_PLOT_ELEMENT_FIELDS = ("name", "player_summary", "gm_notes")
# Markdown texts: they may be emptied and are answered with their rendered HTML.
INLINE_MARKUP_FIELDS = {
    "player_abstract",
    "gm_description",
    "player_summary",
    "gm_notes",
}


def inline_field_value(instance, field):
    """The raw value and its display HTML, as ``inline_edit.js`` swaps them in."""
    if field in INLINE_MARKUP_FIELDS:
        value = getattr(instance, field) or ""
        plot = instance.plot if isinstance(instance, PlotElement) else instance
        html = WikiLinks.for_plot(plot).replace(phasesix_markup(value))
        return value, html
    if field in INLINE_M2M_FIELDS:
        extensions = list(getattr(instance, field).all())
        return (
            [extension.pk for extension in extensions],
            escape(", ".join(str(extension) for extension in extensions)),
        )
    if field == "language":
        return instance.language, escape(instance.get_language_display())
    if field == "image":
        return (
            instance.image.url if instance.image else "",
            render_to_string("plots/includes/_plot_thumbnail.html", {"plot": instance}),
        )
    if field in ("world_extension", "epoch_extension"):
        extension = getattr(instance, field)
        return extension.pk, escape(str(extension))
    return getattr(instance, field), escape(getattr(instance, field))


class InlineFieldMixin:
    """Save one allowed field from POST ``field`` and ``value``, answer JSON.

    ``value`` repeats for the extensions and further epochs; the image comes as an uploaded file
    in ``value``, and without one it is removed. Validation uses
    ``get_inline_form()``, so labels, widgets and querysets stay those of the
    full form. 200 ``{"value", "html"}`` or 400 ``{"error"}``.
    """

    def inline_saved(self, instance, field):
        """Called after ``field`` of ``instance`` is saved."""

    def post(self, request, *args, **kwargs):
        instance = self.get_inline_object()
        field = request.POST.get("field", "")
        if field not in self.get_inline_fields():
            return JsonResponse(
                {"error": _("This field cannot be edited here.")}, status=400
            )
        data, files = QueryDict(mutable=True), {}
        if field == "image":
            if "value" in request.FILES:
                files[field] = request.FILES["value"]
            else:
                data[f"{field}-clear"] = "on"
        else:
            data.setlist(field, request.POST.getlist("value"))
        form_class = modelform_factory(
            type(instance), form=self.get_inline_form(), fields=[field]
        )
        form = form_class(data, files, instance=instance)
        if field in INLINE_MARKUP_FIELDS:
            form.fields[field].required = False
        if not form.is_valid():
            errors = form.errors.get(field) or form.non_field_errors()
            return JsonResponse({"error": " ".join(errors)}, status=400)
        instance = form.save(commit=False)
        if field in INLINE_M2M_FIELDS:
            form.save_m2m()
        else:
            if field in INLINE_MARKUP_FIELDS:
                # The model's text columns are not nullable.
                setattr(instance, field, getattr(instance, field) or "")
            update_fields = [field]
            if hasattr(instance, "modified_at"):
                update_fields.append("modified_at")
            # Only this field: another one may be saving at the same moment.
            instance.save(update_fields=update_fields)
        self.inline_saved(instance, field)
        value, html = inline_field_value(instance, field)
        return JsonResponse({"value": value, "html": html})


class XhrPlotFieldView(InlineFieldMixin, PlotEditMixin, View):
    """One field of a plot, for its campaign's game master or staff (masters)."""

    def inline_saved(self, plot, field):
        # The plot's own epoch is no further one.
        if field == "epoch_extension":
            plot.epoch_extensions.remove(plot.epoch_extension_id)

    def get_plot(self):
        return get_object_or_404(
            Plot.objects.select_related("campaign"), id=self.kwargs["pk"]
        )

    def get_inline_object(self):
        return self.plot

    def get_inline_fields(self):
        if self.plot.is_master:
            return INLINE_MASTER_PLOT_FIELDS
        return INLINE_PLOT_FIELDS

    def get_inline_form(self):
        return MasterPlotDetailsForm if self.plot.is_master else PlotForm


class XhrPlotElementFieldView(InlineFieldMixin, PlotElementEditMixin, View):
    """One text field of a plot element, for whoever may edit its plot."""

    plot_element_kwarg = "pk"

    def get_inline_object(self):
        return self.plot_element

    def get_inline_fields(self):
        return INLINE_PLOT_ELEMENT_FIELDS

    def get_inline_form(self):
        return PlotElementForm


class XhrCreateOwnPlotView(LoginRequiredMixin, View):
    """Give a campaign without a plot its own plot; its page shows the kickoff wizard."""

    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["campaign_pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        if Plot.objects.filter(campaign=campaign).exists():
            return HttpResponse(status=409)
        create_own_plot(campaign, request.user, request.LANGUAGE_CODE)
        return JsonResponse({"status": "ok"})


class XhrCreatePlotFromDescriptionView(PlotEditMixin, FormView):
    template_name = "plots/xhr_plot_from_description_modal.html"
    form_class = PlotFromDescriptionForm

    def get_plot(self):
        if not user_may_use_ai(self.request.user):
            raise PermissionDenied()
        return get_object_or_404(Plot, id=self.kwargs["pk"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["post_url"] = reverse(
            "plots:create_plot_from_description", kwargs={"pk": self.plot.pk}
        )
        context["plot"] = self.plot
        return context

    def get_initial(self):
        initial = super().get_initial()
        if getattr(self, "plot", None):
            initial["language"] = self.plot.language
        return initial

    def form_valid(self, form):
        description = form.cleaned_data.get("description", "").strip()
        language = form.cleaned_data.get("language")
        if not description:
            form.add_error("description", _("Please provide a plot description."))
            return self.form_invalid(form)
        try:
            PlotOpenAIService(self.plot).create_from_description(
                description, language=language
            )
        except ValueError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)
        except Exception:
            logger.exception("Plot generation failed for plot=%s", self.plot.pk)
            form.add_error(None, _("Plot generation failed. Please try again."))
            return self.form_invalid(form)
        return super().form_valid(form)

    def get_success_url(self):
        return self.plot.get_editor_url()


def campaign_masters(plot):
    """Masters made from the campaign this plot belongs to, newest first."""
    return (
        Plot.objects.templates()
        .filter(homebrew_campaign_id=plot.campaign_id)
        .with_has_pregens()
        .order_by("-created_at")
    )


class CampaignPlotMasterMixin(LoginRequiredMixin):
    """Staff game masters of a campaign may turn its plot into masters."""

    def get_campaign_plot(self):
        plot = get_object_or_404(Plot, id=self.kwargs["pk"], campaign__isnull=False)
        if not (self.request.user.is_staff and plot.may_edit(self.request.user)):
            raise PermissionDenied()
        return plot


class XhrMasterPlotView(CampaignPlotMasterMixin, FormView):
    template_name = "plots/xhr_master_plot_modal.html"
    form_class = MasterPlotForm

    def dispatch(self, request, *args, **kwargs):
        self.plot = self.get_campaign_plot()
        self.preview = None
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        return {**super().get_initial(), "name": self.plot.name}

    def get_preview(self):
        if self.preview is None:
            self.preview = mastering_preview(self.plot, self.request.user)
        return self.preview

    def get_form_kwargs(self):
        from apps.table_phasesix import bridge

        has_table = bridge.tables_of(self.plot.campaign).exists()
        return {
            **super().get_form_kwargs(),
            "has_table": has_table,
            "homebrew": self.get_preview()["objects"],
        }

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = context["form"]
        preview = self.get_preview()
        for group in (*preview["groups"], *preview["table_groups"]):
            group["choices"] = [(obj, form.choice(obj)) for obj in group["objects"]]
        context["plot"] = self.plot
        context["masters"] = campaign_masters(self.plot)
        context["canon"] = preview
        return context

    def form_valid(self, form):
        self.master = self.plot.make_master(
            self.request.user,
            name=form.cleaned_data["name"],
            reset_visibility=form.cleaned_data["reset_visibility"],
            with_table=form.cleaned_data.get("with_table", False),
            canon=form.canon_objects(),
        )
        # Shown by the masters list the success page loads.
        for level, text in report_messages(
            [self.master.canon], lore=len(self.master.lore_copies)
        ):
            messages.add_message(self.request, level, text)
        return super().form_valid(form)

    def get_success_url(self):
        url = reverse("plots:plot_masters", kwargs={"pk": self.plot.pk})
        return f"{url}?created={self.master.pk}"


class XhrPlotMastersView(CampaignPlotMasterMixin, View):
    def get(self, request, *args, **kwargs):
        plot = self.get_campaign_plot()
        created = request.GET.get("created", "")
        return render(
            request,
            "plots/fragments/masters.html",
            {
                "plot": plot,
                "masters": campaign_masters(plot),
                "created": int(created) if created.isdigit() else None,
            },
        )


class XhrToggleMasterPublishedView(LoginRequiredMixin, View):
    def post(self, request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied()
        master = get_object_or_404(Plot.objects.templates(), id=kwargs["pk"])
        master.is_homebrew = not master.is_homebrew
        master.save(update_fields=["is_homebrew"])
        return JsonResponse({"status": "ok", "is_homebrew": master.is_homebrew})


class DeletePlotElementView(PlotElementEditMixin, View):
    """Delete a part; its children move up, its material is kept.

    What only it linked stays on the plot, unassigned (``unlinked_fate``).
    """

    plot_element_kwarg = "pk"

    def post(self, request, *args, **kwargs):
        plot_element = self.plot_element
        new_parent = plot_element.parent

        if new_parent is None:
            sibling_qs = PlotElement.objects.filter(
                plot=plot_element.plot, parent__isnull=True
            ).exclude(id=plot_element.id)
        else:
            sibling_qs = PlotElement.objects.filter(parent=new_parent).exclude(
                id=plot_element.id
            )

        children = list(plot_element.children.order_by("ordering"))
        child_count = len(children)
        shift_by = child_count - 1
        insertion_point = plot_element.ordering

        with transaction.atomic():
            if shift_by != 0:
                sibling_qs.filter(ordering__gt=insertion_point).update(
                    ordering=F("ordering") + shift_by
                )

            for index, child in enumerate(children):
                child.parent = new_parent
                child.ordering = insertion_point + index
                child.save(update_fields=["parent", "ordering"])

            plot_element.delete()

        return JsonResponse({"status": "ok"})


class XhrCreateHandoutView(PlotElementEditMixin, CreateView):
    """Sidebar: assign a handout of this plot to the part, or create a new one."""

    model = Handout
    template_name = "plots/sidebar/select_material.html"
    form_class = HandoutForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plot_element = self.plot_element
        context["post_url"] = reverse(
            "plots:create_handout", kwargs={"plot_element_pk": plot_element.pk}
        )
        context.update(
            material_picker_context(
                self.request, plot_element, "handout", context["form"]
            )
        )
        return context

    def render_to_response(self, context, **response_kwargs):
        return render_picker(self.request, self.template_name, context)

    def form_valid(self, form):
        plot_element = self.plot_element
        form.instance.plot = plot_element.plot
        plot_element.handouts.add(form.save())
        response = super().form_valid(form)
        response["X-Object-Id"] = str(self.object.id)
        return response

    def get_success_url(self):
        plot_element = self.plot_element
        return plot_element.plot.get_editor_url()


class XhrUpdateHandoutView(PlotElementEditMixin, UpdateView):
    """Sidebar: edit or delete a handout of this part."""

    model = Handout
    template_name = "plots/sidebar/edit_material.html"
    form_class = HandoutForm

    def get_queryset(self):
        return self.plot_element.handouts.all()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plot_element = self.plot_element
        context["post_url"] = reverse(
            "plots:update_handout",
            kwargs={"plot_element_pk": plot_element.pk, "pk": self.object.pk},
        )
        context["plot_element"] = plot_element
        context["delete_url"] = reverse(
            "plots:delete_handout",
            kwargs={"plot_element_pk": plot_element.pk, "pk": self.object.pk},
        )
        context["kind"] = "handout"
        return context

    def get_success_url(self):
        plot_element = self.plot_element
        return plot_element.plot.get_editor_url()


class DeleteHandoutView(PlotElementEditMixin, View):
    def post(self, request, *args, **kwargs):
        plot_element = self.plot_element
        handout = get_object_or_404(plot_element.handouts, id=self.kwargs["pk"])
        # It stays on the plot, unassigned.
        plot_element.handouts.remove(handout)
        return JsonResponse({"status": "ok"})


class AssignHandoutView(PlotElementEditMixin, View):
    def post(self, request, *args, **kwargs):
        plot_element = self.plot_element
        handout = get_object_or_404(plot_element.plot.handouts, id=kwargs["handout_pk"])

        plot_element.handouts.add(handout)
        return JsonResponse({"status": "ok"})


class XhrCreateLocationView(PlotElementEditMixin, CreateView):
    """Sidebar: assign a location of this plot to the part, or create a new one."""

    model = Location
    template_name = "plots/sidebar/select_material.html"
    form_class = LocationForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plot_element = self.plot_element
        context["post_url"] = reverse(
            "plots:create_location", kwargs={"plot_element_pk": plot_element.pk}
        )
        context.update(
            material_picker_context(
                self.request, plot_element, "location", context["form"]
            )
        )
        return context

    def render_to_response(self, context, **response_kwargs):
        return render_picker(self.request, self.template_name, context)

    def form_valid(self, form):
        plot_element = self.plot_element
        form.instance.plot = plot_element.plot
        plot_element.locations.add(form.save())
        response = super().form_valid(form)
        response["X-Object-Id"] = str(self.object.id)
        return response

    def get_success_url(self):
        plot_element = self.plot_element
        return plot_element.plot.get_editor_url()


class XhrUpdateLocationView(PlotElementEditMixin, UpdateView):
    """Sidebar: edit or delete a location of this part."""

    model = Location
    template_name = "plots/sidebar/edit_material.html"
    form_class = LocationForm

    def get_queryset(self):
        return self.plot_element.locations.all()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plot_element = self.plot_element
        context["post_url"] = reverse(
            "plots:update_location",
            kwargs={"plot_element_pk": plot_element.pk, "pk": self.object.pk},
        )
        context["plot_element"] = plot_element
        context["delete_url"] = reverse(
            "plots:delete_location",
            kwargs={"plot_element_pk": plot_element.pk, "pk": self.object.pk},
        )
        context["kind"] = "location"
        return context

    def get_success_url(self):
        plot_element = self.plot_element
        return plot_element.plot.get_editor_url()


class DeleteLocationView(PlotElementEditMixin, View):
    def post(self, request, *args, **kwargs):
        plot_element = self.plot_element
        location = get_object_or_404(plot_element.locations, id=self.kwargs["pk"])
        # It stays on the plot, unassigned.
        plot_element.locations.remove(location)
        return JsonResponse({"status": "ok"})


class AssignLocationView(PlotElementEditMixin, View):
    def post(self, request, *args, **kwargs):
        plot_element = self.plot_element
        location = get_object_or_404(
            plot_element.plot.locations, id=kwargs["location_pk"]
        )

        plot_element.locations.add(location)
        return JsonResponse({"status": "ok"})


def material_picker_context(request, plot_element, kind, form):
    """The location or handout sidebar: the plot's others to choose, a new one."""
    plot = plot_element.plot
    if kind == "location":
        existing = plot.locations.exclude(id__in=plot_element.locations.all())
        title = _("Locations of this plot")
        empty_text = _("No other locations in this plot yet.")
    else:
        existing = plot.handouts.exclude(id__in=plot_element.handouts.all())
        title = _("Handouts of this plot")
        empty_text = _("No other handouts in this plot yet.")
    existing = existing.order_by("name")
    picker = Picker(
        request,
        reverse(f"plots:create_{kind}", kwargs={"plot_element_pk": plot_element.pk}),
        [
            PickerGroup(
                "existing",
                title,
                existing,
                "plots/sidebar/_material_picker_row.html",
                search_fields=("name", "description"),
                empty_text=empty_text,
            )
        ],
        f"picker-{kind}-{plot_element.pk}",
    )
    return {
        "plot_element": plot_element,
        "object": plot_element,
        "plot": plot,
        "kind": kind,
        "existing": existing,
        "picker": picker,
        "create_first": picker_starts_on_create(picker.total, form),
    }


def picker_starts_on_create(choices, form):
    """A picker sidebar opens on "Create new" when there is nothing to choose
    or its form came back with errors, else on "Choose"."""
    return not choices or bool(form.errors)


def npc_picker_context(request, element, form=None):
    """The NPC sidebar: the plot's other NPCs, its unassigned ones (linked
    again, not copied), the user's characters (copied in), a new NPC."""
    plot = element.plot
    current = element.npc.all()
    assigned_characters = (
        Character.objects.filter(plotelement__plot=plot)
        .with_wiki_page()
        .distinct()
        .exclude(id__in=current)
    )
    unassigned_characters = plot.unassigned_npcs().with_wiki_page()
    characters = (
        Character.objects.filter(created_by=request.user)
        .exclude(id__in=current)
        .exclude(id__in=assigned_characters.values("id"))
        .exclude(id__in=unassigned_characters.values("id"))
        .exclude(id__in=plot.pregens().values("id"))
        .select_related("campaign", "plot__campaign", "wiki_page__world")
    )
    row = "plots/sidebar/_npc_picker_row.html"
    picker = Picker(
        request,
        reverse("plots:select_plot_npc", kwargs={"pk": element.pk}),
        [
            PickerGroup(
                "plot-npcs",
                _("Already in this plot"),
                assigned_characters.order_by("name"),
                row,
                action="assign",
            ),
            PickerGroup(
                "unassigned-npcs",
                _("Unassigned"),
                unassigned_characters.order_by("name"),
                row,
                hint=_("NPCs of this plot that no part links any more."),
                action="assign",
            ),
            PickerGroup(
                "own-characters",
                _("Copy in one of your characters"),
                characters.order_by("name"),
                row,
                hint=_(
                    "The plot gets its own copy as an NPC; your character stays as it is."
                ),
                empty_text=_("You have no other characters yet."),
                action="copy",
            ),
        ],
        f"picker-npc-{element.pk}",
    )
    form = form or QuickNpcForm(plot=plot)
    return {
        "object": element,
        "plot": plot,
        "kind": "npc",
        "picker": picker,
        "form": form,
        "role_suggestions": NPC_ROLE_SUGGESTIONS,
        "create_first": picker_starts_on_create(picker.total, form),
    }


class XhrSelectPlotNpcView(PlotElementEditMixin, View):
    plot_element_kwarg = "pk"

    def get(self, request, *args, **kwargs):
        return render_picker(
            request,
            "plots/sidebar/select_npc.html",
            npc_picker_context(request, self.plot_element),
        )


class XhrCreatePlotNpcView(PlotElementEditMixin, View):
    """Create a quick NPC in the sidebar and link it to the element."""

    plot_element_kwarg = "pk"

    def post(self, request, *args, **kwargs):
        form = QuickNpcForm(request.POST, plot=self.plot)
        if not form.is_valid():
            return render(
                request,
                "plots/sidebar/select_npc.html",
                npc_picker_context(request, self.plot_element, form),
            )
        npc = create_quick_npc(
            self.plot,
            request.user,
            form.cleaned_data["name"],
            role=form.cleaned_data["role"],
            note=form.cleaned_data["note"],
            element=self.plot_element,
            lineage=form.cleaned_data["lineage"],
            variant=form.cleaned_data["variant"],
        )
        response = HttpResponseRedirect(self.plot.get_editor_url())
        response["X-Object-Id"] = str(npc.id)
        return response


#: The foe picker's filters: GET ``role`` (a ``Foe.Role`` value) and ``tier``
#: (1 to 4).
FOE_PICKER_FILTERS = (
    PickerFilter(
        "role", Foe._meta.get_field("role").verbose_name, Foe.Role.choices, "role"
    ),
    PickerFilter(
        "tier",
        Foe._meta.get_field("tier").verbose_name,
        [(tier, str(tier)) for tier in range(Foe.TIER_MIN, Foe.TIER_MAX + 1)],
        "tier",
    ),
)


def foe_picker_context(request, plot, element=None):
    """The foe sidebar: the foes ``plot`` offers, for ``element`` (without the
    ones it links) or, without one, for the plot's pool (without the pool).

    The rows are filtered by ``FOE_PICKER_FILTERS`` (``picker.filters``)."""
    taken = element.foes.all() if element is not None else plot.foes.all()
    foes = (
        Foe.objects.for_plot(plot)
        .exclude(id__in=taken)
        .select_related("type", "wiki_page__world")
        .order_by("name_de")
    )
    lore = Q(is_homebrew=True, homebrew_plot__isnull=False)
    row = "plots/sidebar/_foe_picker_row.html"
    search_fields = ("name_de", "name_en")
    groups = []
    master = plot if plot.is_master else None
    # A master lists its plot lore apart; new lore foes are made in the
    # curators desk's lore form, campaign homebrew in the homebrew editor.
    if master:
        groups.append(
            PickerGroup(
                "lore",
                _("Plot lore"),
                foes.filter(lore),
                row,
                search_fields=search_fields,
                empty_text=_("No plot lore foes yet."),
            )
        )
    groups.append(
        PickerGroup(
            "foes",
            _("Foes of this world"),
            foes.exclude(lore),
            row,
            search_fields=search_fields,
            empty_text=_("No foes available."),
        )
    )
    if element is not None:
        url = reverse("plots:select_plot_foe", kwargs={"pk": element.pk})
    else:
        url = reverse("plots:select_unassigned_foe", kwargs={"plot_pk": plot.pk})
    picker = Picker(
        request,
        url,
        groups,
        f"picker-foe-{element.pk if element is not None else 'plot'}",
        filters=FOE_PICKER_FILTERS,
    )
    return {
        "object": element,
        "plot": plot,
        "kind": "foe",
        "picker": picker,
        "campaign": plot.campaign,
        "master": master,
        "create_first": not foes.exists(),
    }


class XhrSelectUnassignedFoeView(PlotEditMixin, View):
    """Register "+": pick a foe into the plot's pool, in no scene yet."""

    def get(self, request, *args, **kwargs):
        return render_picker(
            request,
            "plots/sidebar/select_foe.html",
            foe_picker_context(request, self.plot),
        )


class AddUnassignedFoeView(PlotEditMixin, View):
    """Put a foe the plot may link into its pool, unassigned."""

    def post(self, request, *args, **kwargs):
        foe = get_object_or_404(
            Foe.objects.linkable_by_plot(self.plot), id=kwargs["foe_pk"]
        )
        self.plot.foes.add(foe)
        return JsonResponse({"status": "ok"})


class XhrSelectPlotFoeView(PlotElementEditMixin, View):
    plot_element_kwarg = "pk"

    def get(self, request, *args, **kwargs):
        return render_picker(
            request,
            "plots/sidebar/select_foe.html",
            foe_picker_context(request, self.plot, self.plot_element),
        )


class AddPlotNpcView(PlotElementEditMixin, View):
    plot_element_kwarg = "pk"

    def post(self, request, *args, **kwargs):
        plot_element = self.plot_element
        character = get_object_or_404(Character, id=kwargs["character_pk"])

        # Only your own characters may be cloned into a plot, and the originals
        # of the wiki pages you may see.
        if character.created_by_id != request.user.id and not (
            character.is_original and character.may_view_sheet(request.user)
        ):
            raise PermissionDenied()
        plot = self.plot

        # The copy is an NPC, even of a predefined character.
        clone = character.clone(plot=plot, created_by=request.user, is_pregen=False)
        plot_element.npc.add(clone)
        return JsonResponse({"status": "ok"})


class AssignPlotNpcView(PlotElementEditMixin, View):
    plot_element_kwarg = "pk"

    def post(self, request, *args, **kwargs):
        plot_element = self.plot_element
        character = get_object_or_404(Character, id=kwargs["character_pk"])

        plot = plot_element.plot
        # A predefined character is in no part; make it an NPC first.
        if character.plot_id != plot.id or character.is_unclaimed_pregen:
            raise PermissionDenied()
        if not may_manage_plot_npc(request.user, plot, character):
            raise PermissionDenied()

        plot_element.npc.add(character)
        return JsonResponse({"status": "ok"})


class DeletePlotNpcView(PlotElementEditMixin, View):
    def post(self, request, *args, **kwargs):
        plot_element = self.plot_element
        character = get_object_or_404(plot_element.npc, id=self.kwargs["pk"])

        if not may_manage_plot_npc(request.user, plot_element.plot, character):
            raise PermissionDenied()

        # The plot's own NPC stays in the plot, unassigned.
        plot_element.npc.remove(character)
        return JsonResponse({"status": "ok"})


class AssignPlotFoeView(PlotElementEditMixin, View):
    plot_element_kwarg = "pk"

    def post(self, request, *args, **kwargs):
        foe = get_object_or_404(
            Foe.objects.linkable_by_plot(self.plot), id=kwargs["foe_pk"]
        )
        self.plot_element.foes.add(foe)
        return JsonResponse({"status": "ok"})


class DeletePlotFoeView(PlotElementEditMixin, View):
    def post(self, request, *args, **kwargs):
        foe = get_object_or_404(self.plot_element.foes, id=self.kwargs["pk"])
        self.plot_element.foes.remove(foe)
        return JsonResponse({"status": "ok"})


class XhrUpdatePlotNpcView(PlotElementEditMixin, UpdateView):
    model = Character
    template_name = "plots/xhr_plot_npc_modal.html"
    form_class = PlotNpcForm

    def get_queryset(self):
        return Character.objects.filter(plotelement__id=self.kwargs["plot_element_pk"])

    def get_object(self, queryset=None):
        character = super().get_object(queryset)
        plot_element = self.plot_element
        if not may_manage_plot_npc(self.request.user, plot_element.plot, character):
            raise PermissionDenied()
        return character

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        add_fallback_hints(form, self.request.user)
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plot_element = self.plot_element
        context["post_url"] = reverse(
            "plots:update_plot_npc",
            kwargs={"plot_element_pk": plot_element.pk, "pk": self.object.pk},
        )
        context["plot_element"] = plot_element
        return context

    def get_success_url(self):
        plot_element = self.plot_element
        return plot_element.plot.get_editor_url()


class XhrUpdatePlotFoeView(PlotElementEditMixin, DetailView):
    model = Foe
    template_name = "plots/xhr_plot_foe_modal.html"

    def get_queryset(self):
        return self.plot_element.foes.all()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["plot_element"] = self.plot_element
        return context


class PlotLibraryView(TemplateView):
    """The master plots on the material page: the brand world's, or every
    world's on the generic site.

    Optional GET filters narrow them, alone or together: ``length``, a
    ``LENGTH_BANDS`` key, ``complexity``, a ``Plot.Complexity`` value, and on
    the generic site ``world``, the identifier of a world extension with
    masters the user may see (``worlds``). Plots without that value drop out; an unknown
    value is ignored. The page offers them as chip links (``filters``), each
    keeping the other filters.

    The masters come in play order (``library_plots``). Where the list is one
    world's (a brand site, or the world filter), each carries its rank in that
    order (``ranked_chronicles``), counted among all of the world's masters the
    user sees, whatever the other filters leave.
    """

    template_name = "plots/library.html"

    @cached_property
    def worlds(self):
        """The world filter's choices, generic site only: the world extensions
        of the masters the user may see, in the library's order. They are
        what the cards name as a plot's world (the default world's generic
        extension included, which has no visible world page)."""
        if self.request.world is not None:
            return []
        return list(
            Extension.objects.filter(
                pk__in=library_plots(self.request.user).values("world_extension_id")
            ).order_by("ordering", "identifier", "pk")
        )

    @cached_property
    def world_pages(self):
        """For the world tiles: each world extension's world page (its image,
        name and claim), the default world's too; extensions without a world
        get none. ``{extension_id: World}``."""
        worlds = {}
        for world in World.objects.filter(extension__in=self.worlds).order_by(
            "-is_default", "pk"
        ):
            worlds.setdefault(world.extension_id, world)
        return worlds

    @cached_property
    def world_counts(self):
        """How many masters the user may see per world extension, whatever
        the other filters leave."""
        return dict(
            library_plots(self.request.user)
            .order_by()
            .values_list("world_extension_id")
            .annotate(count=Count("pk"))
        )

    def selected_filters(self):
        """The valid filters of the request: ``{"length": ..., "complexity": ...,
        "world": ...}``."""
        selected = {}
        length = self.request.GET.get("length")
        if length in LENGTH_BANDS:
            selected["length"] = length
        complexity = self.request.GET.get("complexity")
        if complexity in {str(value) for value in Plot.Complexity.values}:
            selected["complexity"] = complexity
        world = self.request.GET.get("world")
        if world in {extension.identifier for extension in self.worlds}:
            selected["world"] = world
        return selected

    def filter_groups(self, selected):
        """The chip rows: for each filter an "all" chip and one per value, each
        a link that keeps the other filters. The world row only with more than
        one world to choose from."""

        def link(name, value):
            params = {**selected, name: value}
            if value is None:
                params.pop(name)
            return f"?{urlencode(params)}" if params else self.request.path

        rows = [
            ("length", _("Length"), list(LENGTH_BAND_LABELS.items())),
            (
                "complexity",
                _("Complexity"),
                [(str(value), text) for value, text in Plot.Complexity.choices],
            ),
        ]
        if len(self.worlds) > 1:
            rows.append(
                (
                    "world",
                    _("World"),
                    [
                        (extension.identifier, extension.name)
                        for extension in self.worlds
                    ],
                )
            )
        groups = []
        for name, label, choices in rows:
            if name == "world":
                groups.append(self.world_group(label, link, selected))
                continue
            chips = [
                {
                    "value": None,
                    "label": _("All"),
                    "url": link(name, None),
                    "active": name not in selected,
                }
            ]
            chips += [
                {
                    "value": value,
                    "label": text,
                    "url": link(name, value),
                    "active": selected.get(name) == value,
                }
                for value, text in choices
            ]
            if name == "complexity":
                for chip in chips:
                    chip["level"] = int(chip["value"]) if chip["value"] else None
            groups.append({"name": name, "label": label, "chips": chips})
        return groups

    def world_group(self, label, link, selected):
        """The world row as tiles: "all worlds" and one per world extension,
        with its world page (for the image) and its number of masters."""
        chips = [
            {
                "value": None,
                "label": _("All worlds"),
                "url": link("world", None),
                "active": "world" not in selected,
                "world": None,
                "count": sum(self.world_counts.values()),
            }
        ]
        for extension in self.worlds:
            world = self.world_pages.get(extension.pk)
            chips.append(
                {
                    "value": extension.identifier,
                    "label": extension.name,
                    "url": link("world", extension.identifier),
                    "active": selected.get("world") == extension.identifier,
                    "world": world,
                    "world_url": (
                        world.get_absolute_url()
                        if world and world.may_view(self.request.user)
                        else None
                    ),
                    "count": self.world_counts.get(extension.pk, 0),
                }
            )
        return {"name": "world", "label": label, "chips": chips}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # The cards show their content warnings (content_warning_labels).
        plots = library_plots(self.request.user, self.request.world).prefetch_related(
            plot_warnings_prefetch()
        )
        selected = self.selected_filters()
        one_world = self.request.world is not None
        if "world" in selected:
            plots = plots.filter(world_extension__identifier=selected["world"])
            one_world = True
        world_plots = plots
        if "length" in selected:
            plots = plots.of_length(selected["length"])
        if "complexity" in selected:
            plots = plots.of_complexity(int(selected["complexity"]))
        if one_world:
            plots = ranked_chronicles(plots, among=world_plots)
        context["plots"] = plots
        # The hint on the marks: whenever a mark shows, also when the other
        # filters leave only optional plots of an ordered world.
        context["play_ordered"] = one_world and any(
            plot.play_rank or plot.play_optional for plot in plots
        )
        context["play_optional"] = one_world and any(
            plot.play_optional for plot in plots
        )
        context["selected_filters"] = selected
        context["filters"] = filters = self.filter_groups(selected)
        context["world_filter"] = next(
            (group for group in filters if group["name"] == "world"), None
        )
        context["scope_filters"] = [
            group for group in filters if group["name"] != "world"
        ]
        context["chosen_world"] = next(
            (
                chip
                for chip in (context["world_filter"] or {}).get("chips", [])
                if chip["active"] and chip["value"]
            ),
            None,
        )
        return context


class PlotLibraryDetailView(DetailView):
    """A master plot of the material page, told like the world's chronicle
    page (``chronicle_context``); its wiki links only lead into a world the
    user may view."""

    context_object_name = "plot"
    template_name = "plots/library_plot.html"

    def get_queryset(self):
        return library_plots(self.request.user, self.request.world)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        world = resolve.plot_world(self.object)
        if world is not None and not world.may_view(self.request.user):
            world = None
        context.update(
            chronicle_context(self.object, self.request.user, world, self.request.path)
        )
        return context
