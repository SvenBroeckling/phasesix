from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.text import get_text_list
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import (
    CreateView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
)
from django_htmx.http import HttpResponseClientRedirect
from taflor_server.api import remove_files_on_error

from apps.campaigns import own_worlds
from apps.campaigns.access import (
    remember_invite,
    require_campaign_visible,
    valid_invite,
)
from apps.campaigns.deletion import delete_campaign, deleted_homebrew_count
from apps.campaigns.foe_campaigns import foe_campaign_choices
from apps.campaigns.forms import (
    ApplyCampaignSettingsForm,
    CampaignSettingsGameForm,
    CampaignSettingsIntegrationForm,
    ChangePlayerForm,
    DeleteCampaignForm,
    label_currency_map,
)
from apps.campaigns.homebrew import (
    campaign_homebrew,
    characters_using,
    delete_effects,
    homebrew_sections,
    set_homebrew_visibility,
)
from apps.campaigns.models import Campaign, Roll
from apps.campaigns.person_plots import person_original, person_plot_choices
from apps.campaigns.statistics import campaign_statistics
from apps.characters.forms import CreateCharacterExtensionsForm
from apps.characters.models import Character, Contact
from apps.characters.utils import is_tirakan_world
from apps.characters.views.sheet import sheet_section_context
from apps.content_warnings.lists import plot_warnings_prefetch
from apps.curators_desk.lore import (
    field_rows,
    lore_form,
    lore_formsets,
    lore_formsets_valid,
    save_lore_formsets,
)
from apps.homebrew.visibility import sees_campaign_secrets
from apps.plots.kickoff import create_own_plot
from apps.plots.models import (
    Handout,
    Location,
    Plot,
    _copy_field_file,
)
from apps.plots.visibility import (
    PlotContent,
    campaign_plot_context,
    is_player_preview,
)
from apps.portal.profile import render_own_profile_lists
from apps.rules.models import Extension, Foe
from apps.table_phasesix import bridge
from apps.table_phasesix.cloning import clone_plot_table
from apps.worlds.models import WikiPage
from apps.worlds.shown import NO_VIEWER, Reader
from apps.worlds.wiki_links import WikiLinks
from phasesix.transactions import atomic_without_cache
from phasesix.utils import archive_response


def campaign_character_creation_url(campaign):
    return reverse(
        "characters:create_character_data",
        kwargs={
            "epoch_pk": campaign.epoch_extension.id,
            "world_pk": campaign.world_extension.id,
            "campaign_pk": campaign.id,
            "hash": campaign.campaign_hash,
            "type": "pc",
        },
    )


class CreateCampaignView(TemplateView):
    template_name = "campaigns/create_campaign_start.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            world_extension = self.request.world.extension
        except AttributeError:
            world_extension = None
        # Masters in a master world the user may not use are not offered.
        plots = Plot.objects.available_to(self.request.user).exclude(
            world_extension__in=own_worlds.unusable_master_extension_ids(
                self.request.user
            )
        )
        if world_extension:
            plots = plots.filter(world_extension=world_extension)
            if world_extension.fixed_epoch:
                plots = plots.filter(epoch_extension=world_extension.fixed_epoch)
        context["plots"] = (
            plots.with_has_pregens()
            .prefetch_related(plot_warnings_prefetch())
            .order_by("name")
        )
        context["world_extension"] = world_extension
        if world_extension:
            if world_extension.fixed_epoch:
                if world_extension.fixed_extensions.exists():
                    context["own_plot_url"] = reverse(
                        "campaigns:create_data",
                        kwargs={
                            "world_pk": world_extension.id,
                            "epoch_pk": world_extension.fixed_epoch.id,
                        },
                    )
                else:
                    context["own_plot_url"] = reverse(
                        "campaigns:create_extensions",
                        kwargs={
                            "world_pk": world_extension.id,
                            "epoch_pk": world_extension.fixed_epoch.id,
                        },
                    )
            else:
                context["own_plot_url"] = reverse(
                    "campaigns:create_epoch",
                    kwargs={"world_pk": world_extension.id},
                )
        else:
            context["own_plot_url"] = reverse("campaigns:create_world")
        return context


class CreateCampaignWorldView(TemplateView):
    """The core worlds, "Your own world" (the generic world extension), the
    master worlds the game master may use and their own worlds that bring
    their own rules."""

    template_name = "campaigns/create_campaign.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["extensions"] = own_worlds.world_extensions(self.request.user)
        context["generic_extension"] = own_worlds.generic_world_extension()
        context["own_extension_ids"] = own_worlds.your_world_extension_ids(
            self.request.user
        )
        # The user's worlds made on their own, to set the campaign in one;
        # they play on the generic world extension.
        if context["generic_extension"]:
            context["standalone_worlds"] = own_worlds.standalone_worlds(
                self.request.user
            )
        return context


def chosen_own_world_pk(request):
    """The ``?own_world=`` a campaign is set in from the world step, or None."""
    value = request.GET.get("own_world", "")
    return int(value) if value.isdigit() else None


class CreateCampaignEpochView(TemplateView):
    template_name = "campaigns/create_campaign_epoch.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["world_pk"] = self.kwargs["world_pk"]
        context["extensions"] = Extension.objects.selectable(Extension.TYPE_EPOCH)
        context["own_world_pk"] = chosen_own_world_pk(self.request)
        return context


class CreateCampaignExtensionsView(FormView):
    template_name = "campaigns/create_campaign_extensions.html"
    form_class = CreateCharacterExtensionsForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["world_pk"] = self.kwargs["world_pk"]
        context["epoch_pk"] = self.kwargs["epoch_pk"]
        context["extensions"] = Extension.objects.selectable(Extension.TYPE_EXTENSION)
        context["own_world_pk"] = chosen_own_world_pk(self.request)
        return context


def default_currency_map(world, epoch, plot=None):
    """The currency map a new campaign starts with: a master plot's world's,
    else its epoch's; without a plot, the chosen world's, else the epoch's.
    None when none of them has one."""
    extensions = (
        (plot.world_extension, plot.epoch_extension) if plot else (world, epoch)
    )
    return next(
        (
            extension.currency_map
            for extension in extensions
            if extension is not None and extension.currency_map_id
        ),
        None,
    )


class CreateCampaignDataView(LoginRequiredMixin, CreateView):
    """The last wizard step: the campaign's data, then the campaign.

    Only for logged-in users, and only on a world extension the wizard offers
    them (``own_worlds.world_extensions``): not on another user's private or
    inactive master world or on another user's world with its own rules.
    """

    model = Campaign
    fields = (
        "name",
        "abstract",
        "ingame_act_date",
        "currency_map",
        "starting_template_points",
    )

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        offered = own_worlds.world_extensions(request.user)
        if not offered.filter(pk=self.world.pk).exists():
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    @cached_property
    def plot(self):
        """The master plot the campaign starts from (``?plot_pk=``), or None."""
        plot_pk = self.request.GET.get("plot_pk")
        if not plot_pk:
            return None
        return get_object_or_404(
            Plot.objects.available_to(self.request.user), pk=plot_pk
        )

    @cached_property
    def world(self):
        return get_object_or_404(Extension, pk=self.kwargs["world_pk"])

    @cached_property
    def epoch(self):
        return get_object_or_404(Extension, pk=self.kwargs["epoch_pk"])

    @cached_property
    def currency_map(self):
        """The preselected currency map (``default_currency_map``); on the
        Tirakan site, which does not ask, the campaign's: there it falls back
        to the site's world, as a campaign needs one."""
        currency_map = default_currency_map(self.world, self.epoch, self.plot)
        if currency_map is None and is_tirakan_world(self.request.world):
            currency_map = self.request.world.extension.currency_map
        return currency_map

    @cached_property
    def gets_own_world(self):
        """Whether the campaign is set in a world of its own, not a core world."""
        return own_worlds.is_own_world_extension(self.world)

    @cached_property
    def fixed_world(self):
        """The world that brings the chosen world extension (a master world or
        one of the game master's worlds), or the world of theirs chosen on the
        world step (``?own_world=``)."""
        fixed = own_worlds.fixed_own_world(self.world, self.request.user)
        pk = chosen_own_world_pk(self.request)
        if fixed is None and pk and self.gets_own_world:
            fixed = own_worlds.own_worlds(self.request.user).filter(pk=pk).first()
        return fixed

    def selected_extensions(self):
        """The extensions the campaign gets: the world's fixed ones, the master's,
        or the chosen ones."""
        if self.world.fixed_extensions.exists():
            return self.world.fixed_extensions.all()
        if self.plot is not None:
            # A campaign started from a master takes over its extensions.
            return self.plot.extensions.filter(is_mandatory=False)
        return Extension.objects.filter(pk__in=self.request.GET.getlist("extensions"))

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if is_tirakan_world(self.request.world):
            form.fields.pop("currency_map", None)
        else:
            label_currency_map(form.fields["currency_map"])
        if self.gets_own_world and self.fixed_world is None:
            choices = own_worlds.own_worlds(self.request.user)
            if choices.exists():
                form.fields["own_world"] = forms.ModelChoiceField(
                    queryset=choices,
                    required=False,
                    label=_("World"),
                    empty_label=_("A new world, named after the campaign"),
                    help_text=_(
                        "Set the campaign in one of your worlds to share its wiki "
                        "with your other campaigns there."
                    ),
                )
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.fixed_world:
            world = self.fixed_world
        elif self.gets_own_world:
            world = _("Your own world")
        else:
            world = self.world
        context["own_world"] = self.gets_own_world
        context["fixed_world"] = self.fixed_world
        # A master world of others: its creator and members write the wiki.
        context["fixed_world_is_shared"] = bool(
            self.fixed_world and not self.fixed_world.may_edit(self.request.user)
        )
        context["creation_summary"] = {
            "world": world,
            "epoch": self.epoch,
            "extensions": self.selected_extensions(),
            "plot": self.plot,
        }
        return context

    def form_valid(self, form):
        obj = form.save(commit=False)
        obj.created_by = self.request.user
        obj.epoch_extension = self.epoch
        obj.world_extension = self.world
        if is_tirakan_world(self.request.world):
            obj.currency_map = self.currency_map
        plot = self.plot
        if plot:
            if (
                plot.world_extension_id != obj.world_extension_id
                or plot.epoch_extension_id != obj.epoch_extension_id
            ):
                form.add_error(
                    None,
                    _("Selected plot does not match the chosen world or epoch."),
                )
                return self.form_invalid(form)
            if plot.image:
                obj.image = _copy_field_file(plot.image)
            if plot.backdrop_image:
                obj.backdrop_image = _copy_field_file(plot.backdrop_image)
                obj.backdrop_image_focal_x = plot.backdrop_image_focal_x
                obj.backdrop_image_focal_y = plot.backdrop_image_focal_y
        if self.gets_own_world:
            obj.world = (
                self.fixed_world
                or form.cleaned_data.get("own_world")
                or own_worlds.create_own_world(obj.name, self.request.user)
            )
        obj.save()

        obj.extensions.set(self.selected_extensions())
        if plot:
            npc_map, lore_map = {}, {}
            with remove_files_on_error(), transaction.atomic():
                plot.clone(
                    campaign=obj,
                    npc_map=npc_map,
                    owner=self.request.user,
                    lore_map=lore_map,
                )
                clone_plot_table(
                    plot,
                    obj,
                    npc_map,
                    created_by=self.request.user,
                    lore_map=lore_map,
                )
        else:
            create_own_plot(obj, self.request.user, self.request.LANGUAGE_CODE)
        return super().form_valid(form)

    def get_success_url(self):
        return self.object.get_absolute_url()

    def get_initial(self):
        initial = super().get_initial()
        if self.currency_map is not None:
            initial["currency_map"] = self.currency_map
        plot = self.plot
        if plot is None:
            return initial
        initial.setdefault("name", plot.name)
        initial.setdefault("starting_template_points", plot.starting_template_points)
        if plot.player_abstract:
            initial.setdefault("abstract", plot.player_abstract)
        elif plot.gm_description:
            initial.setdefault("abstract", plot.gm_description)
        return initial


class CampaignDetailView(DetailView):
    """The campaign page; a participants-only campaign shows it to its game
    master and players, and to whoever follows the invite link to join
    (``apps.campaigns.access``, which its sidebars and fragments share)."""

    model = Campaign

    def get_object(self, queryset=None):
        campaign = super().get_object(queryset)
        if valid_invite(campaign, self.kwargs.get("hash", "")):
            # The page's sidebars and fragments let this visitor in too.
            remember_invite(self.request, campaign)
        else:
            require_campaign_visible(self.request, campaign)
        return campaign

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        invited = self.kwargs.get("hash", "") == self.object.campaign_hash
        context["may_edit"] = self.object.may_edit(user)
        context["is_player"] = self.object.is_player(user)
        # A player who opens the invite link again gets their characters, not
        # the join dialog: it would offer them a second predefined character.
        own_characters = list(self.object.characters_played_by(user))
        context["own_characters"] = own_characters
        context["may_join"] = invited and not own_characters
        context["plays_already"] = invited and bool(own_characters)
        # Everyone else who is not in the campaign learns how to join it.
        context["needs_invite"] = not invited and not (
            context["may_edit"] or context["is_player"]
        )
        if context["plays_already"] and self.object.allows_custom_characters:
            context["campaign_character_creation_url"] = (
                campaign_character_creation_url(self.object)
            )
        context["may_view_rolls"] = self.object.may_view_rolls(self.request.user)
        context["may_view_settings"] = self.object.may_view_settings(self.request.user)
        context["invite_link"] = self.request.build_absolute_uri(
            reverse(
                "campaigns:detail",
                kwargs={"slug": self.object.slug, "hash": self.object.campaign_hash},
            )
        )
        return context


class CloneCampaignView(View):
    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, slug=kwargs["slug"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()

        clone = campaign.clone()
        messages.success(
            request,
            _(
                "Campaign cloned. You are now viewing the duplicate. Everything but player characters is copied."
            ),
        )
        return HttpResponseRedirect(clone.get_absolute_url())


class XhrDiceLogView(ListView):
    template_name = "campaigns/dice_log.html"
    paginate_by = 8

    def get_queryset(self):
        campaign = get_object_or_404(Campaign, id=self.kwargs["pk"])
        if not campaign.may_view_rolls(self.request.user):
            raise PermissionDenied()
        return Roll.objects.filter(campaign=campaign).select_related("character")


class XhrCampaignFragmentView(DetailView):
    model = Campaign

    def get_object(self, queryset=None):
        campaign = super().get_object(queryset)
        require_campaign_visible(self.request, campaign)
        return campaign

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["fragment_template"] = self.kwargs["fragment_template"]
        context["may_edit"] = self.object.may_edit(self.request.user)
        fragment = self.kwargs["fragment_template"]
        if fragment == "homebrew":
            # The game master sees everything with why players see it or not;
            # players, visitors and the GM's player preview what players see.
            secrets = sees_campaign_secrets(self.object, request=self.request)
            as_player = is_player_preview(self.request, self.object)
            sections = homebrew_sections(self.object, secrets=secrets)
            context["as_player"] = as_player
            context["may_edit"] = context["may_edit"] and not as_player
            context["sees_homebrew_secrets"] = secrets
            context["homebrew_sections"] = sections
            context["homebrew_has_objects"] = any(s["objects"] for s in sections)
            if secrets:
                # The game master's summary line: how much of it players see.
                count = sum(len(s["objects"]) for s in sections)
                hidden = sum(s["hidden_count"] for s in sections)
                context["homebrew_object_count"] = count
                context["homebrew_hidden_count"] = hidden
                context["homebrew_shown_count"] = count - hidden
        if fragment == "settings":
            if not self.object.may_view_settings(self.request.user):
                raise PermissionDenied()
            context["archived"] = self.object.is_archived_by(self.request.user)
            plot = Plot.objects.filter(campaign=self.object).first()
            # The plot's further epochs: for its game master only.
            if plot is not None and context["may_edit"]:
                context["show_further_epochs"] = True
                context["further_epochs"] = list(
                    plot.epoch_extensions.filter(type=Extension.TYPE_EPOCH).order_by(
                        "ordering", "pk"
                    )
                )
        if fragment == "statistics":
            if not self.object.may_view_rolls(self.request.user):
                raise PermissionDenied()
            context.update(campaign_statistics(self.object))
        if self.kwargs["fragment_template"] == "dramaturgy":
            plot = Plot.objects.filter(campaign=self.object).first()
            if plot:
                context.update(
                    campaign_plot_context(plot, self.object, self.request.user)
                )
            else:
                context["content"] = PlotContent(None, self.object, self.request.user)
                # Masters of every epoch of the world: adopting one takes over
                # its epoch and extensions (see XhrAssignCampaignPlotView).
                available_plots = list(
                    Plot.objects.available_to(self.request.user)
                    .filter(world_extension=self.object.world_extension)
                    .with_has_pregens()
                    .select_related("epoch_extension")
                    .prefetch_related(plot_warnings_prefetch())
                    .order_by("name")
                )
                for plot in available_plots:
                    plot.scope_change = self.object.plot_scope_change(plot)
                context["available_plots"] = available_plots
        return context

    def get_template_names(self):
        return ["campaigns/fragments/" + self.kwargs["fragment_template"] + ".html"]


class CampaignHomebrewMixin:
    """One homebrew object of a campaign, for its game master alone.

    Anyone else gets 403; an object outside the campaign's homebrew (canon
    content, another campaign's homebrew, plot lore) 404.
    """

    def dispatch(self, request, *args, **kwargs):
        self.campaign = get_object_or_404(Campaign, pk=kwargs["pk"])
        if not self.campaign.may_edit(request.user):
            raise PermissionDenied()
        self.object_type = kwargs["object_type"]
        queryset = campaign_homebrew(self.campaign, self.object_type)
        self.model = queryset.model
        self.object = get_object_or_404(queryset, pk=kwargs["homebrew_pk"])
        return super().dispatch(request, *args, **kwargs)

    def render_modal(self, template_name, status=200, **extra):
        context = {
            "campaign": self.campaign,
            "object_type": self.object_type,
            "homebrew_object": self.object,
            **extra,
        }
        return render(self.request, template_name, context, status=status)

    def done(self):
        return HttpResponseRedirect(self.campaign.get_absolute_url() + "#homebrew")


class XhrCampaignHomebrewFormView(CampaignHomebrewMixin, View):
    """Edit one homebrew object of a campaign in German and English (modal form).

    The form is the one the master editor edits plot lore with; owner,
    extensions and the other homebrew fields stay as they are.
    """

    template_name = "campaigns/modals/homebrew_form.html"

    def render_form(self, form, formsets):
        return self.render_modal(
            self.template_name,
            form=form,
            field_rows=field_rows(form),
            formsets=formsets,
        )

    def get(self, request, *args, **kwargs):
        return self.render_form(
            lore_form(self.model, instance=self.object),
            lore_formsets(self.model, instance=self.object),
        )

    def post(self, request, *args, **kwargs):
        form = lore_form(self.model, request.POST, request.FILES, instance=self.object)
        formsets = lore_formsets(self.model, request.POST, instance=self.object)
        form_valid = form.is_valid()
        if not lore_formsets_valid(formsets) or not form_valid:
            return self.render_form(form, formsets)
        with transaction.atomic():
            form.save()
            save_lore_formsets(formsets, self.object)
        return self.done()


class XhrDeleteCampaignHomebrewView(CampaignHomebrewMixin, View):
    """Ask before deleting a homebrew object (GET), delete it (POST).

    An object a character still holds is not deleted: that would take it off
    the character's sheet unseen. The modal names the characters instead.
    """

    template_name = "campaigns/modals/delete_homebrew.html"

    def render_confirmation(self, status=200):
        return self.render_modal(
            self.template_name,
            status=status,
            characters=list(characters_using(self.object)),
            effects=delete_effects(self.object),
        )

    def get(self, request, *args, **kwargs):
        return self.render_confirmation()

    def post(self, request, *args, **kwargs):
        # Who uses it is read after the lock, so not from the cache.
        with atomic_without_cache():
            # Locked, so no character takes it up between the check and the delete.
            locked = (
                self.model.objects.select_for_update().filter(pk=self.object.pk).first()
            )
            if locked is None:
                return self.done()
            if characters_using(locked).exists():
                return self.render_confirmation(status=409)
            locked.delete()
        return self.done()


class XhrHomebrewVisibilityView(View):
    """The game master shows or hides one homebrew object of the Homebrew tab
    (``homebrew_pk``) or all of a section (without it) to the players.

    POST ``visible=1`` shows, ``visible=0`` hides (a form field or a query
    parameter); without ``visible`` one object is switched by what players
    see now (the register's eye): shown is hidden, hidden is shown. Anyone but the game
    master gets 403, an unknown type or an object outside the campaign's
    homebrew 404. The answer is JSON, see ``set_homebrew_visibility``.
    """

    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, pk=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        queryset = campaign_homebrew(campaign, kwargs["object_type"])
        homebrew_pk = kwargs.get("homebrew_pk")
        # A form field, or in the URL for an action trigger (no body).
        value = request.POST.get("visible", request.GET.get("visible"))
        if value not in (None, "0", "1"):
            return JsonResponse({"error": "visible: 1 or 0"}, status=400)
        if homebrew_pk is None:
            if value is None:
                return JsonResponse({"error": "visible: 1 or 0"}, status=400)
        else:
            queryset = queryset.filter(pk=homebrew_pk)
            if not queryset.exists():
                raise Http404("No such homebrew of this campaign.")
        visible = None if value is None else value == "1"
        objects = set_homebrew_visibility(
            campaign, queryset, visible, section=homebrew_pk is None
        )
        if homebrew_pk is None:
            return JsonResponse(
                {
                    "status": "ok",
                    "object_type": kwargs["object_type"],
                    "visible": visible,
                    "objects": objects,
                }
            )
        state = objects[0]
        return JsonResponse(
            {
                "status": "ok",
                "object_type": kwargs["object_type"],
                **state,
                # The register's eye (plot-object-visibility-toggled): items
                # are in no scene, so no parts change.
                "kind": kwargs["object_type"],
                "object_id": state["id"],
                "is_visible": state["shown_to_players"],
                "element_ids": [],
                "parts": {},
            }
        )


class XhrCampaignPlotPreviewView(View):
    def get(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        plot = get_object_or_404(Plot, id=kwargs["plot_pk"])
        if plot.campaign_id != campaign.id and not (
            Plot.objects.available_to(request.user).filter(pk=plot.pk).exists()
        ):
            raise PermissionDenied()
        context = campaign_plot_context(plot, campaign, request.user)
        # A preview is read-only and its content has no campaign sidebars yet.
        context.update({"can_edit": False, "read_only": True})
        return render(request, "campaigns/modals/plot_preview.html", context)


class AssignCampaignPlotMixin:
    """The GM's campaign and a store plot they may adopt for it."""

    def get_campaign_and_plot(self):
        campaign = get_object_or_404(Campaign, id=self.kwargs["pk"])
        if not campaign.may_edit(self.request.user):
            raise PermissionDenied()
        plot = (
            Plot.objects.available_to(self.request.user)
            .filter(id=self.kwargs["plot_pk"], world_extension=campaign.world_extension)
            .first()
        )
        if plot is None:
            raise PermissionDenied()
        return campaign, plot


class XhrAssignCampaignPlotView(AssignCampaignPlotMixin, View):
    """Adopt a store plot, replacing the campaign's plot.

    The campaign takes over the plot's epoch and extensions, and so do its
    player characters. If they differ from the campaign's, ``?scope=switch``
    confirms that; without it the answer is 409 ``scope_differs``.

    A plot that carries a table brings a copy of it along. If the campaign
    already has a table, ``?table=overwrite`` replaces the campaign's tables
    with it and ``?table=keep`` adopts the plot without its table; without
    either the answer is 409 ``table_exists``. The button asks both in one
    modal first, see ``XhrAssignCampaignPlotTableView``.
    """

    def post(self, request, *args, **kwargs):
        campaign, plot = self.get_campaign_and_plot()
        scope_change = campaign.plot_scope_change(plot)
        if scope_change and request.GET.get("scope") != "switch":
            return JsonResponse({"status": "scope_differs"}, status=409)
        choice = request.GET.get("table")
        with_table = plot.has_table
        if with_table and bridge.tables_of(campaign).exists():
            if choice not in ("overwrite", "keep"):
                return JsonResponse({"status": "table_exists"}, status=409)
            with_table = choice == "overwrite"
        npc_map, lore_map = {}, {}
        with remove_files_on_error(), transaction.atomic():
            existing_plot = Plot.objects.filter(campaign=campaign).first()
            if existing_plot:
                existing_plot.delete_with_content()
            plot.clone(
                campaign=campaign,
                npc_map=npc_map,
                owner=request.user,
                lore_map=lore_map,
            )
            if scope_change:
                campaign.adopt_plot_scope(plot)
                campaign.sync_plot_scope()
            if with_table:
                # Deleting the tables also deletes their files (Taflor's signals).
                # A queryset delete is fine (Taflor G15): files go after the commit.
                bridge.tables_of(campaign).delete()
                clone_plot_table(
                    plot,
                    campaign,
                    npc_map,
                    created_by=request.user,
                    lore_map=lore_map,
                )
        return JsonResponse({"status": "ok"})


class XhrAssignCampaignPlotTableView(AssignCampaignPlotMixin, View):
    """Ask before adopting a plot: whether the campaign switches to the plot's
    epoch and extensions, and whether its table overwrites the campaign's.
    One modal for both questions."""

    def get(self, request, *args, **kwargs):
        campaign, plot = self.get_campaign_and_plot()
        return render(
            request,
            "campaigns/modals/plot_table_question.html",
            {
                "object": campaign,
                "plot": plot,
                "scope_change": campaign.plot_scope_change(plot),
                "table_conflict": plot.has_table
                and bridge.tables_of(campaign).exists(),
            },
        )


class XhrRemoveCampaignPlotView(View):
    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        plot = Plot.objects.filter(campaign=campaign).first()
        if plot:
            plot.delete_with_content()
        return JsonResponse({"status": "ok"})


class XhrRemoveCampaignPlotModalView(View):
    def get(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        plot = Plot.objects.filter(campaign=campaign).first()
        return render(
            request,
            "campaigns/modals/remove_plot.html",
            {"campaign": campaign, "plot": plot},
        )


class XhrCloneCampaignModalView(View):
    def get(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, slug=kwargs["slug"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        return render(
            request,
            "campaigns/modals/clone_campaign.html",
            {"campaign": campaign},
        )


class XhrSwitchCharacterNPCView(View):
    """The game master turns a PC into an NPC of the campaign plot or back
    (the character sidebar's action trigger, a POST). Anyone else is refused."""

    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        character = get_object_or_404(
            # A free predefined character changes player instead.
            campaign.characters().exclude(id__in=campaign.free_pregens().values("id")),
            id=kwargs["character_pk"],
        )
        character.switch_pc_npc_campaign()
        return JsonResponse({"status": "ok"})


class ClaimPregenView(LoginRequiredMixin, View):
    """A joining player takes one of the campaign plot's free predefined
    characters (join dialog). The invite hash must be the campaign's current
    one; the row is locked, so a character already taken is refused. A player
    who already plays a character in the campaign gets no second one: the
    user's row is locked too, so two claims sent at once cannot both pass.
    An archived character (``characters_played_by``) doesn't stand in the
    way."""

    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, pk=kwargs["pk"])
        if not valid_invite(campaign, kwargs["hash"]):
            raise PermissionDenied()
        with transaction.atomic():
            get_user_model().objects.select_for_update().filter(
                pk=request.user.pk
            ).first()
            # FOR UPDATE, so the read bypasses cachalot: a plain query could
            # come from Redis, and cachalot drops that entry only after the
            # other claim's COMMIT has already released the user lock. A
            # parallel claim would then still read "no characters".
            own_characters = list(
                campaign.characters_played_by(request.user).select_for_update(
                    of=("self",)
                )
            )
            if own_characters:
                pregen = None
            else:
                pregen = (
                    campaign.free_pregens()
                    .select_for_update(of=("self",))
                    .filter(pk=kwargs["character_pk"])
                    .first()
                )
                if pregen is not None:
                    pregen.claim(request.user)
        if own_characters:
            messages.error(
                request,
                _("You already play %(characters)s in %(campaign)s.")
                % {
                    "characters": get_text_list(
                        [character.name for character in own_characters], _("and")
                    ),
                    "campaign": campaign.name,
                },
            )
            return HttpResponseRedirect(campaign.get_absolute_url())
        if pregen is None:
            messages.error(
                request,
                _("Someone else has already taken this character. Choose another one."),
            )
            return HttpResponseRedirect(
                reverse(
                    "campaigns:detail",
                    kwargs={"slug": campaign.slug, "hash": kwargs["hash"]},
                )
            )
        messages.success(
            request,
            _("You now play %(character)s in %(campaign)s.")
            % {"character": pregen.name, "campaign": campaign.name},
        )
        return HttpResponseRedirect(pregen.get_absolute_url())


class XhrRemoveCharacterView(View):
    """The game master takes a PC or an NPC out of the campaign
    (``Character.remove_from_campaign``; the character sidebar's action
    trigger, a POST). Anyone else is refused."""

    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        character = get_object_or_404(campaign.characters(), id=kwargs["character_pk"])
        character.remove_from_campaign()
        return JsonResponse({"status": "ok"})


class XhrFoeCampaignPickerView(TemplateView):
    """The "Add to campaign" modal of the foe on a wiki page: the user's
    campaigns in the page's world (``foe_campaign_choices``), each with an add
    button or the mark that the foe is on its plot already."""

    template_name = "campaigns/modals/foe_campaign_picker.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        page = get_object_or_404(
            WikiPage.objects.visible_to(self.request.user).select_related(
                "world", "foe"
            ),
            pk=self.kwargs["wiki_page_pk"],
        )
        foe = getattr(page, "foe", None)
        if foe is None:
            raise Http404
        context["foe"] = foe
        context["choices"] = foe_campaign_choices(self.request.user, page.world, foe)
        return context


class XhrAddFoeToCampaignView(View):
    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        foe = get_object_or_404(
            Foe.objects.linkable_by_campaign(campaign), id=kwargs["foe_pk"]
        )
        # On the campaign's plot, in no scene yet.
        campaign.get_or_create_plot().foes.add(foe)
        if request.htmx:
            # The picker's row, now marked as added.
            campaign.has_foe = True
            return render(
                request,
                "campaigns/modals/_foe_campaign_row.html",
                {
                    "campaign": campaign,
                    "foe": foe,
                    "just_added": True,
                    "show_epochs": request.GET.get("epochs") == "1",
                },
            )
        return JsonResponse({"status": "ok"})


class PersonPageMixin:
    """For the wiki page of a person whose original the user may see."""

    @cached_property
    def page(self):
        page = get_object_or_404(
            WikiPage.objects.visible_to(self.request.user).select_related(
                "world", "character__wiki_page__world"
            ),
            pk=self.kwargs["wiki_page_pk"],
        )
        if person_original(page, self.request.user) is None:
            raise Http404
        return page


class XhrPersonPlotPickerView(PersonPageMixin, TemplateView):
    """The "Copy to my plot" modal of a person on a wiki page: the user's plots
    in the page's world (``person_plot_choices``)."""

    template_name = "campaigns/modals/person_plot_picker.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page"] = self.page
        context["choices"] = person_plot_choices(self.request.user, self.page)
        return context


class XhrCopyPersonView(PersonPageMixin, View):
    """Put a copy of a person's original on the plot of a campaign or on a
    master plot (``kind``) as an NPC in no scene. The copy is the user's and
    keeps the wiki page. Answers with the picker's row."""

    def post(self, request, *args, **kwargs):
        model = {"campaign": Campaign, "plot": Plot}.get(kwargs["kind"])
        if model is None:
            raise Http404
        page = self.page
        target = get_object_or_404(model, pk=kwargs["pk"])
        if not target.may_edit(request.user):
            raise PermissionDenied()
        plot = target.get_or_create_plot() if model is Campaign else target
        page.character.clone(plot=plot, created_by=request.user, is_pregen=False)
        target.has_copy = True
        return render(
            request,
            "campaigns/modals/_person_plot_row.html",
            {
                "target": target,
                "kind": kwargs["kind"],
                "page": page,
                "just_added": True,
            },
        )


class XhrCampaignSettingsView(UpdateView):
    model = Campaign
    template_name = "campaigns/modals/settings.html"

    def get_object(self, queryset=None):
        campaign = super().get_object(queryset)
        if not campaign.may_edit(self.request.user):
            raise PermissionDenied()
        return campaign

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["mode"] = self.kwargs["mode"]
        return context

    def get_form_class(self):
        if self.kwargs["mode"] == "integration":
            return CampaignSettingsIntegrationForm
        elif self.kwargs["mode"] == "game":
            return CampaignSettingsGameForm
        raise Exception(f"Unknown mode: {self.kwargs['mode']}")

    def form_valid(self, form):
        with transaction.atomic():
            response = super().form_valid(form)
            changed = getattr(form, "changed_character_fields", [])
            if {"epoch_extension", "extensions"} & set(changed):
                self.object.sync_plot_scope()
            if hasattr(form, "save_further_epochs"):
                form.save_further_epochs()
        if not changed:
            return response
        form = ApplyCampaignSettingsForm(
            initial={"changed": ApplyCampaignSettingsForm.changed_groups(changed)}
        )
        context = _apply_settings_context(self.object, form, changed)
        if not (
            context["character_count"]
            or context["out_of_scope_foes"]
            or context["out_of_scope_templates"]
        ):
            return response
        return render(self.request, "campaigns/modals/apply_settings.html", context)


def _apply_settings_context(campaign, form, changed_fields=()):
    """Context of the apply step; ``changed_fields`` names what the GM changed."""
    out_of_scope = campaign.out_of_scope_content()
    labels = {
        "epoch_extension": _("epoch"),
        "extensions": _("extensions"),
        "currency_map": _("currency"),
    }
    changed_labels = [labels[f] for f in labels if f in changed_fields]
    return {
        "object": campaign,
        "form": form,
        "character_count": campaign.player_characters().count(),
        "changed_list": get_text_list(changed_labels, _("and")),
        "currency_changed": "currency_map" in changed_fields,
        "out_of_scope_foes": list(out_of_scope["foes"]),
        "out_of_scope_templates": list(out_of_scope["templates"]),
    }


class XhrApplyCampaignSettingsView(View):
    """Second step of the game settings: hand the changes on to the PCs."""

    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        form = ApplyCampaignSettingsForm(request.POST)
        if not form.is_valid():
            return render(
                request,
                "campaigns/modals/apply_settings.html",
                _apply_settings_context(campaign, form),
            )
        if form.cleaned_data["apply_to_characters"]:
            changed = form.cleaned_data["changed"]
            campaign.apply_settings_to_characters(
                rules=ApplyCampaignSettingsForm.RULES in changed,
                currency=ApplyCampaignSettingsForm.CURRENCY in changed,
            )
        return HttpResponseRedirect(campaign.get_absolute_url())


def join_context(request, campaign):
    """What the join dialog offers: the free predefined characters, each with
    its claim URL (carrying the invite hash), and whether players may create
    their own character."""
    pregens = list(campaign.free_pregens().with_wiki_page().order_by("name"))
    for pregen in pregens:
        pregen.claim_url = reverse(
            "campaigns:claim_pregen",
            kwargs={
                "pk": campaign.pk,
                "character_pk": pregen.pk,
                "hash": campaign.campaign_hash,
            },
        )
    return {
        "free_pregens": pregens,
        # A player who has a character here takes no second predefined one
        # (ClaimPregenView refuses it), but may create an own character.
        "own_characters": list(campaign.characters_played_by(request.user)),
        "may_create_character": campaign.allows_custom_characters,
        "invite_url": reverse(
            "campaigns:detail",
            kwargs={"slug": campaign.slug, "hash": campaign.campaign_hash},
        ),
    }


class BaseSidebarView(DetailView):
    def get_template_names(self):
        return ["campaigns/sidebar/" + self.kwargs["sidebar_template"] + ".html"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            context["may_edit"] = self.object.pc_or_npc_campaign.may_edit(
                self.request.user
            )
        except AttributeError:
            context["may_edit"] = self.object.may_edit(self.request.user)
        if isinstance(self.object, Campaign):
            creation_url = campaign_character_creation_url(self.object)
            context["campaign_character_creation_url"] = creation_url
            if self.kwargs.get("sidebar_template") == "join":
                context.update(join_context(self.request, self.object))
            # With predefined characters to choose from, the invite page (which
            # opens this dialog again) is the way back after logging in.
            next_url = (
                context.get("invite_url")
                if context.get("free_pregens")
                else creation_url
            )
            next_query = urlencode({"next": next_url})
            context["campaign_character_login_url"] = f"{reverse('login')}?{next_query}"
            context["campaign_character_registration_url"] = (
                f"{reverse('django_registration_register')}?{next_query}"
            )
        return context


class XhrSidebarView(BaseSidebarView):
    model = Campaign

    def get_object(self, queryset=None):
        campaign = super().get_object(queryset)
        require_campaign_visible(self.request, campaign)
        return campaign

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.kwargs["sidebar_template"] == "npc":
            plot = Plot.objects.filter(campaign=self.object).first()
            context["characters"] = (
                PlotContent(plot, self.object, self.request.user).npcs if plot else []
            )
        return context


class XhrCharacterSidebarView(BaseSidebarView):
    """A character's card in the campaign sidebar (``character``) or its
    portrait (``character_portrait``).

    Who may see it is decided before anything is rendered: without a campaign
    the character page's rule (``Character.may_view_card``), within one the
    campaign's (a plot NPC as far as the plot reveals it, below). Other
    templates of ``campaigns/sidebar/`` are not for characters: 404.
    """

    model = Character
    templates = ("character", "character_portrait")

    def get_object(self, queryset=None):
        if self.kwargs["sidebar_template"] not in self.templates:
            raise Http404()
        character = super().get_object(queryset)
        if not character.may_view_card(self.request.user):
            raise PermissionDenied()
        if character.pc_or_npc_campaign is not None:
            require_campaign_visible(self.request, character.pc_or_npc_campaign)
        return character

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        campaign = self.object.pc_or_npc_campaign
        context["campaign"] = campaign
        as_player = bool(campaign) and is_player_preview(self.request, campaign)
        context["as_player"] = as_player
        context["may_edit"] = (
            campaign.may_edit(self.request.user) and not as_player
            if campaign
            else False
        )
        if campaign:
            if self.object.plot_id:
                context["may_view"] = (
                    PlotContent(
                        self.object.plot,
                        campaign,
                        self.request.user,
                        as_player=as_player,
                    )
                    .queryset("pregens" if self.object.is_pregen else "npcs")
                    .filter(pk=self.object.pk)
                    .exists()
                )
            else:
                context["may_view"] = True
            if not context["may_view"]:
                raise PermissionDenied()
        else:
            # Without a campaign, get_object let only those through who may
            # see the character page.
            context["may_view"] = True
        # A plot character's sheet is only for its editors, not in the player
        # preview.
        context["may_open_sheet"] = context["may_view"] and (
            not self.object.is_plot_character
            or (not as_player and self.object.may_view_sheet(self.request.user))
        )
        # Game values (the table's character panel) are for the GM only; the
        # panel's sections edit as the character's sheet allows.
        context["show_game_values"] = context["may_edit"]
        if context["show_game_values"]:
            context["panel_may_edit"] = self.object.may_edit(self.request.user)
            context.update(sheet_section_context(self.object))
        context["wiki_links"] = WikiLinks.for_plot(None, campaign)
        return context


class XhrAddNpcToPlayerContactsView(View):
    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["campaign_pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()

        # A character a part links, or one of the plot's own NPCs in no scene.
        npc = get_object_or_404(
            Character.objects.filter(
                Q(plotelement__plot__campaign=campaign)
                | Q(plot__campaign=campaign, campaign__isnull=True),
                id=kwargs["character_pk"],
            ).distinct()
        )
        # What every player of the campaign may read, also of a wiki page.
        description = npc.shown_text(Reader(NO_VIEWER, campaign=campaign)).linked
        for character in campaign.character_set.all():
            Contact.objects.get_or_create(
                character=character,
                name=npc.name,
                defaults={"description": description},
            )

        return HttpResponse(
            # Replaces its entry in the GM's actions menu (campaigns/sidebar/_character_gm_actions.html).
            '<button type="button" class="dropdown-item" disabled>'
            '<i class="fas fa-user-check fa-fw" aria-hidden="true"></i> '
            + str(_("Added to player contacts"))
            + "</button>"
        )


def plot_sidebar_context(context, request, kwargs):
    """Campaign and edit rights of a plot sidebar; a player preview may not edit."""
    campaign = get_object_or_404(Campaign, id=kwargs["campaign_pk"])
    as_player = is_player_preview(request, campaign)
    context["campaign"] = campaign
    context["as_player"] = as_player
    context["may_edit"] = campaign.may_edit(request.user) and not as_player
    context["wiki_links"] = WikiLinks.for_plot(None, campaign)
    return context


class XhrPlotHandoutSidebarView(DetailView):
    model = Handout
    template_name = "campaigns/sidebar/handout.html"

    def get_queryset(self):
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        require_campaign_visible(self.request, campaign)
        plot = Plot.objects.filter(campaign=campaign).first()
        return PlotContent(
            plot,
            campaign,
            self.request.user,
            as_player=is_player_preview(self.request, campaign),
        ).queryset("handouts")

    def get_context_data(self, **kwargs):
        return plot_sidebar_context(
            super().get_context_data(**kwargs), self.request, self.kwargs
        )


class XhrPlotLocationSidebarView(DetailView):
    model = Location
    template_name = "campaigns/sidebar/location.html"

    def get_queryset(self):
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        require_campaign_visible(self.request, campaign)
        plot = Plot.objects.filter(campaign=campaign).first()
        return PlotContent(
            plot,
            campaign,
            self.request.user,
            as_player=is_player_preview(self.request, campaign),
        ).queryset("locations")

    def get_context_data(self, **kwargs):
        return plot_sidebar_context(
            super().get_context_data(**kwargs), self.request, self.kwargs
        )


class XhrPlotItemSidebarView(DetailView):
    """One of the campaign's items (``PlotContent.items``) in the sidebar, for
    the game master alone (403 for everyone else; none in the player preview)."""

    template_name = "campaigns/sidebar/item.html"

    def get_queryset(self):
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        if not campaign.may_edit(self.request.user):
            raise PermissionDenied()
        plot = Plot.objects.filter(campaign=campaign).first()
        return (
            PlotContent(
                plot,
                campaign,
                self.request.user,
                as_player=is_player_preview(self.request, campaign),
            )
            .queryset("items")
            .select_related("type", "attribute", "skill", "knowledge")
        )

    def get_context_data(self, **kwargs):
        return plot_sidebar_context(
            super().get_context_data(**kwargs), self.request, self.kwargs
        )


class XhrPlotFoeSidebarView(DetailView):
    model = Foe
    template_name = "campaigns/sidebar/plot_foe.html"

    def get_queryset(self):
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        require_campaign_visible(self.request, campaign)
        plot = Plot.objects.filter(campaign=campaign).first()
        return PlotContent(
            plot,
            campaign,
            self.request.user,
            as_player=is_player_preview(self.request, campaign),
        ).queryset("foes")

    def get_context_data(self, **kwargs):
        return plot_sidebar_context(
            super().get_context_data(**kwargs), self.request, self.kwargs
        )


class XhrCampaignGameLogView(ListView):
    paginate_by = 20

    def get_queryset(self):
        # The next pages of the dice log: its rule (XhrDiceLogView).
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        if not campaign.may_view_rolls(self.request.user):
            raise PermissionDenied()
        return Roll.objects.filter(campaign=campaign)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["campaign"] = Campaign.objects.get(id=self.kwargs["campaign_pk"])
        return context


class XhrCampaignToggleFavoriteView(View):
    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, pk=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied

        campaign.is_favorite = not campaign.is_favorite
        campaign.save()

        return render(
            request,
            "shared/_favorite_button.html",
            {
                "url": reverse(
                    "campaigns:xhr_toggle_favorite", kwargs={"pk": campaign.pk}
                ),
                "is_favorite": campaign.is_favorite,
            },
        )


class XhrArchiveCampaignView(View):
    """A participant archives (``archive=1``) or unarchives (``archive=0``) the
    campaign for themselves only. The result shows in place (``view``): on the
    profile the card moves between the list and its "Archived" section, with
    the campaign's NPCs; in the campaign settings the button flips; a toast
    says what happened."""

    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, pk=kwargs["pk"])
        if not campaign.may_archive(request.user):
            raise PermissionDenied
        archived = request.POST.get("archive") == "1"
        campaign.set_archived_by(request.user, archived)
        if archived:
            message = gettext(
                "Archived for you. It no longer shows in your menu and on the start "
                "page. Your profile lists it under Archived. Nothing changes for the "
                "other participants."
            )
        else:
            message = gettext("No longer archived.")
        view = request.POST.get("view")
        if view == "profile":
            response = HttpResponse(
                render_own_profile_lists(request, ["campaigns", "npcs"])
            )
        elif view == "settings":
            response = render(
                request,
                "campaigns/fragments/_archive_settings.html",
                {"campaign": campaign, "archived": archived},
            )
        else:
            response = HttpResponse(status=204)
        return archive_response(
            request, response, campaign, message, campaign.get_absolute_url()
        )


class GameMasterCampaignMixin:
    """Resolves ``self.campaign`` from ``pk``; only its game master gets through."""

    def dispatch(self, request, *args, **kwargs):
        self.campaign = get_object_or_404(Campaign, pk=kwargs["pk"])
        if not self.campaign.may_edit(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class XhrGettingStartedView(GameMasterCampaignMixin, View):
    """The game master's getting-started checklist, refreshed after plot changes."""

    def get(self, request, *args, **kwargs):
        return render(
            request,
            "campaigns/plot/_getting_started.html",
            {"campaign": self.campaign, "may_edit": True},
        )


class HideGettingStartedView(GameMasterCampaignMixin, View):
    def post(self, request, *args, **kwargs):
        self.campaign.getting_started_hidden = True
        self.campaign.save(update_fields=["getting_started_hidden"])
        return HttpResponse(status=204)


class XhrSessionZeroView(GameMasterCampaignMixin, View):
    """The game master's session zero checklist (``campaigns/plot/_session_zero.html``).

    POST ticks a point: ``key`` (``apps.campaigns.session_zero.KEYS``) and
    ``done`` ("1" ticks it, anything else unticks it); an unknown key is a
    400. The answer is the checklist again, unfolded.
    """

    def render_checklist(self, is_open):
        return render(
            self.request,
            "campaigns/plot/_session_zero.html",
            {"campaign": self.campaign, "session_zero_open": is_open},
        )

    def get(self, request, *args, **kwargs):
        return self.render_checklist(False)

    def post(self, request, *args, **kwargs):
        try:
            self.campaign.set_session_zero_point(
                request.POST.get("key"), request.POST.get("done") == "1"
            )
        except ValueError:
            return HttpResponseBadRequest()
        if not request.htmx:
            return HttpResponseRedirect(self.campaign.get_absolute_url())
        return self.render_checklist(True)


def delete_campaign_summary(campaign):
    """What deleting ``campaign`` removes, and the player characters it keeps."""
    plot = Plot.objects.filter(campaign=campaign).first()
    summary = {
        "plot": plot,
        "homebrew_count": deleted_homebrew_count(campaign),
        "table_count": bridge.tables_of(campaign).count(),
        "roll_count": campaign.roll_set.count(),
        "player_characters": list(campaign.character_set.order_by("name")),
    }
    if plot is not None:
        summary.update(
            element_count=plot.plotelement_set.count(),
            npc_count=plot.plot_npc_set.filter(
                campaign__isnull=True, is_pregen=False
            ).count(),
            pregen_count=plot.pregens().count(),
        )
    return summary


class XhrDeleteCampaignView(GameMasterCampaignMixin, View):
    """The game master deletes the campaign (modal with an htmx form).

    The form asks for the campaign's name. Success sends the browser to the
    game master's profile, which lists their campaigns: by ``HX-Redirect``
    for the htmx form, by a plain redirect otherwise.
    """

    template_name = "campaigns/modals/delete_campaign.html"

    def render_form(self, form):
        context = {"campaign": self.campaign, "form": form}
        context.update(delete_campaign_summary(self.campaign))
        return render(self.request, self.template_name, context)

    def get(self, request, *args, **kwargs):
        return self.render_form(DeleteCampaignForm(campaign=self.campaign))

    def post(self, request, *args, **kwargs):
        form = DeleteCampaignForm(request.POST, campaign=self.campaign)
        if not form.is_valid():
            return self.render_form(form)
        name = self.campaign.name
        delete_campaign(self.campaign)
        messages.success(
            request, _("The campaign “%(name)s” was deleted.") % {"name": name}
        )
        url = request.user.profile.get_absolute_url()
        if request.htmx:
            return HttpResponseClientRedirect(url)
        return HttpResponseRedirect(url)


class XhrChangePlayerView(GameMasterCampaignMixin, View):
    """The game master hands a PC or a free predefined character to another
    player, or puts a predefined character back (modal form)."""

    template_name = "campaigns/modals/change_player.html"

    def get_character(self):
        campaign = self.campaign
        return get_object_or_404(
            Character.objects.filter(
                Q(campaign=campaign) | Q(pk__in=campaign.free_pregens().values("pk"))
            ),
            pk=self.kwargs["character_pk"],
        )

    def render_form(self, form, character):
        return render(
            self.request,
            self.template_name,
            {"campaign": self.campaign, "character": character, "form": form},
        )

    def get(self, request, *args, **kwargs):
        character = self.get_character()
        form = ChangePlayerForm(campaign=self.campaign, character=character)
        return self.render_form(form, character)

    def post(self, request, *args, **kwargs):
        character = self.get_character()
        form = ChangePlayerForm(
            request.POST, campaign=self.campaign, character=character
        )
        if not form.is_valid():
            return self.render_form(form, character)
        character.change_player(form.selected_user())
        return HttpResponseRedirect(self.campaign.get_absolute_url())
