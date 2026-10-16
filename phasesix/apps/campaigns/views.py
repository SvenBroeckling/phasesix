from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
    StreamingHttpResponse,
)
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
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

from apps.campaigns.forms import (
    CampaignSettingsGameForm,
    CampaignSettingsIntegrationForm,
)
from apps.campaigns.foundry import FoundryModule
from apps.campaigns.models import Campaign, CampaignFoe, Roll
from apps.characters.forms import CreateCharacterExtensionsForm
from apps.characters.models import Character, Contact
from apps.characters.utils import is_tirakan_world
from apps.plots.models import Handout, Location, Plot, PlotElement, _copy_field_file
from apps.plots.visibility import prepare_campaign_plot_elements
from apps.rules.models import Extension, Foe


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
        plots = Plot.objects.filter(
            cloned_from__isnull=True,
            campaign__isnull=True,
        )
        if world_extension:
            plots = plots.filter(world_extension=world_extension)
            if world_extension.fixed_epoch:
                plots = plots.filter(epoch_extension=world_extension.fixed_epoch)
        context["plots"] = plots.order_by("name")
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
    template_name = "campaigns/create_campaign.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["extensions"] = Extension.objects.selectable(Extension.TYPE_WORLD)
        return context


class CreateCampaignEpochView(TemplateView):
    template_name = "campaigns/create_campaign_epoch.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["world_pk"] = self.kwargs["world_pk"]
        context["extensions"] = Extension.objects.selectable(Extension.TYPE_EPOCH)
        return context


class CreateCampaignExtensionsView(FormView):
    template_name = "campaigns/create_campaign_extensions.html"
    form_class = CreateCharacterExtensionsForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["world_pk"] = self.kwargs["world_pk"]
        context["epoch_pk"] = self.kwargs["epoch_pk"]
        context["extensions"] = Extension.objects.selectable(Extension.TYPE_EXTENSION)
        return context


class CreateCampaignDataView(CreateView):
    model = Campaign
    fields = (
        "name",
        "abstract",
        "ingame_act_date",
        "currency_map",
        "starting_template_points",
    )

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if is_tirakan_world(self.request.world):
            form.fields.pop("currency_map", None)
        return form

    def form_valid(self, form):
        obj = form.save(commit=False)
        obj.created_by = self.request.user
        obj.epoch_extension = Extension.objects.get(pk=self.kwargs["epoch_pk"])
        obj.world_extension = Extension.objects.get(pk=self.kwargs["world_pk"])
        if is_tirakan_world(self.request.world):
            obj.currency_map = self.request.world.extension.currency_map
        plot_pk = self.request.GET.get("plot_pk")
        if plot_pk:
            plot = get_object_or_404(
                Plot.objects.filter(cloned_from__isnull=True, campaign__isnull=True),
                pk=plot_pk,
            )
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
        obj.save()

        extensions = Extension.objects.filter(
            pk__in=self.request.GET.getlist("extensions")
        )
        if obj.world_extension.fixed_extensions.exists():
            extensions = obj.world_extension.fixed_extensions.all()
        obj.extensions.set(extensions)
        if plot_pk:
            plot.clone(campaign=obj)
        else:
            plot = Plot.objects.create(
                name=obj.name,
                language=self.request.LANGUAGE_CODE,
                player_abstract=obj.abstract or "",
                gm_description="",
                epoch_extension=obj.epoch_extension,
                world_extension=obj.world_extension,
                created_by=self.request.user,
                campaign=obj,
            )
            plot.extensions.set(obj.extensions.all())
            PlotElement.objects.create(
                plot=plot,
                name=_("How to edit this plot"),
                gm_notes=_(
                    "Toggle the Edit plot switch, then use Add Element in the properties panel."
                ),
            )
        return super().form_valid(form)

    def get_success_url(self):
        return self.object.get_absolute_url()

    def get_initial(self):
        initial = super().get_initial()
        plot_pk = self.request.GET.get("plot_pk")
        if not plot_pk:
            return initial
        plot = get_object_or_404(
            Plot.objects.filter(cloned_from__isnull=True, campaign__isnull=True),
            pk=plot_pk,
        )
        initial.setdefault("name", plot.name)
        if plot.player_abstract:
            initial.setdefault("abstract", plot.player_abstract)
        elif plot.gm_description:
            initial.setdefault("abstract", plot.gm_description)
        return initial


class CampaignDetailView(DetailView):
    model = Campaign

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["may_join"] = self.kwargs.get("hash", "") == self.object.campaign_hash
        context["may_edit"] = self.object.may_edit(self.request.user)
        context["is_player"] = self.object.is_player(self.request.user)
        context["invite_link"] = self.request.build_absolute_uri(
            reverse(
                "campaigns:detail",
                kwargs={"slug": self.object.slug, "hash": self.object.campaign_hash},
            )
        )
        if getattr(self.object, "plot", None):
            context["foundry_manifest_link"] = self.request.build_absolute_uri(
                reverse(
                    "campaigns:foundry_manifest",
                    kwargs={
                        "slug": self.object.slug,
                        "token": self.object.foundry_token,
                    },
                )
            )
        return context


def _foundry_module(request, campaign, slug, token):
    url_kwargs = {"slug": slug, "token": token}
    return FoundryModule(
        campaign,
        request.build_absolute_uri(
            reverse("campaigns:foundry_manifest", kwargs=url_kwargs)
        ),
        request.build_absolute_uri(
            reverse("campaigns:foundry_download", kwargs=url_kwargs)
        ),
    )


class FoundryManifestView(View):
    def get(self, request, slug, token, *args, **kwargs):
        campaign = get_object_or_404(Campaign, slug=slug, foundry_token=token)
        module = _foundry_module(request, campaign, slug, token)
        return JsonResponse(module.manifest())


class FoundryDownloadView(View):
    def get(self, request, slug, token, *args, **kwargs):
        campaign = get_object_or_404(
            Campaign.objects.select_related("plot"), slug=slug, foundry_token=token
        )
        module = _foundry_module(request, campaign, slug, token)
        archive = module.archive()

        def chunks():
            while chunk := archive.read(64 * 1024):
                yield chunk

        response = StreamingHttpResponse(chunks(), content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="{module.filename}"'
        return response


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
        campaign = Campaign.objects.get(id=self.kwargs["pk"])
        return Roll.objects.filter(campaign=campaign)


class XhrCampaignFragmentView(DetailView):
    model = Campaign

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["fragment_template"] = self.kwargs["fragment_template"]
        context["may_edit"] = self.object.may_edit(self.request.user)
        if self.kwargs["fragment_template"] == "dramaturgy":
            context["available_plots"] = Plot.objects.filter(
                world_extension=self.object.world_extension,
                epoch_extension=self.object.epoch_extension,
                cloned_from__isnull=True,
                campaign__isnull=True,
            ).order_by("name")
        return context

    def get_template_names(self):
        return ["campaigns/fragments/" + self.kwargs["fragment_template"] + ".html"]


class XhrCampaignPlotPreviewView(View):
    def get(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        plot = get_object_or_404(Plot, id=kwargs["plot_pk"])
        if plot.campaign_id and plot.campaign_id != campaign.id:
            raise PermissionDenied()
        root_elements = list(plot.root_elements)
        prepare_campaign_plot_elements(root_elements, campaign, request.user)
        return render(
            request,
            "campaigns/modals/plot_preview.html",
            {"campaign": campaign, "plot": plot, "root_elements": root_elements},
        )


class XhrAssignCampaignPlotView(View):
    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        plot = get_object_or_404(Plot, id=kwargs["plot_pk"])
        if plot.cloned_from_id or plot.campaign_id:
            raise PermissionDenied()
        existing_plot = Plot.objects.filter(campaign=campaign).first()
        if existing_plot:
            existing_plot.delete()
        plot.clone(campaign=campaign)
        return JsonResponse({"status": "ok"})


class XhrRemoveCampaignPlotView(View):
    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()
        plot = Plot.objects.filter(campaign=campaign).first()
        if plot:
            Handout.objects.filter(plotelement__plot=plot).delete()
            Location.objects.filter(plotelement__plot=plot).delete()
            Character.objects.filter(plotelement__plot=plot).delete()
            plot.delete()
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
    def post(self, request, *args, **kwargs):
        campaign = Campaign.objects.get(id=kwargs["pk"])
        if campaign.may_edit(request.user):
            character = get_object_or_404(
                campaign.characters(), id=kwargs["character_pk"]
            )
            character.switch_pc_npc_campaign()
        return JsonResponse({"status": "ok"})


class XhrRemoveCharacterView(View):
    def post(self, request, *args, **kwargs):
        campaign = Campaign.objects.get(id=kwargs["pk"])
        if campaign.may_edit(request.user):
            character = get_object_or_404(
                campaign.characters(), id=kwargs["character_pk"]
            )
            character.campaign = None
            character.npc_campaign = None
            character.save()
        return JsonResponse({"status": "ok"})


class XhrAddFoeToCampaignView(View):
    def post(self, request, *args, **kwargs):
        campaign = Campaign.objects.get(id=kwargs["pk"])
        if campaign.may_edit(request.user):
            foe = Foe.objects.get(id=kwargs["foe_pk"])
            campaign.campaignfoe_set.create(foe=foe, health=foe.health)
        return JsonResponse({"status": "ok"})


class XhrCampaignFoeHealthView(View):
    """The GM wounds or heals a foe of the campaign by one point, between 0 and the
    foe's health. ``save()`` (not ``update()``) so the table's tokens follow."""

    http_method_names = ["post"]
    MODES = {"wound": -1, "heal": 1}

    def post(self, request, *args, **kwargs):
        step = self.MODES.get(kwargs["mode"])
        if step is None:
            raise Http404
        with transaction.atomic():
            campaign_foe = get_object_or_404(
                CampaignFoe.objects.select_for_update(of=("self",)).select_related(
                    "campaign", "foe"
                ),
                pk=kwargs["pk"],
            )
            if not campaign_foe.campaign.may_edit(request.user):
                raise PermissionDenied()
            maximum = max(campaign_foe.foe.health, campaign_foe.health)
            health = min(max(campaign_foe.health + step, 0), maximum)
            if health != campaign_foe.health:
                campaign_foe.health = health
                campaign_foe.save(update_fields=["health"])
        return JsonResponse(
            {"status": "ok", "health": health, "max": campaign_foe.foe.health}
        )


class XhrRemoveFoeView(View):
    def post(self, request, *args, **kwargs):
        campaign = Campaign.objects.get(id=kwargs["pk"])
        if campaign.may_edit(request.user):
            campaign.campaignfoe_set.filter(id=kwargs["foe_pk"]).delete()
        return JsonResponse({"status": "ok"})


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
            next_query = urlencode({"next": creation_url})
            context["campaign_character_login_url"] = f"{reverse('login')}?{next_query}"
            context["campaign_character_registration_url"] = (
                f"{reverse('django_registration_register')}?{next_query}"
            )
        return context


class XhrSidebarView(BaseSidebarView):
    model = Campaign

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.kwargs["sidebar_template"] == "npc":
            plot = Plot.objects.filter(campaign=self.object).first()
            if plot:
                visible_to = (
                    ("G", "P", "A")
                    if self.object.may_edit(self.request.user)
                    else (
                        ("P", "A")
                        if self.object.is_player(self.request.user)
                        else ("A",)
                    )
                )
                context["characters"] = (
                    Character.objects.filter(
                        plotelement__plot=plot,
                        plotelement__npc_visibility__in=visible_to,
                    )
                    .distinct()
                    .order_by("name")
                )
            else:
                context["characters"] = Character.objects.none()
        return context


class XhrCharacterSidebarView(BaseSidebarView):
    model = Character

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        campaign = self.object.pc_or_npc_campaign
        if campaign is None and self.object.plot_id:
            campaign = self.object.plot.campaign
        context["campaign"] = campaign
        context["may_edit"] = (
            campaign.may_edit(self.request.user) if campaign else False
        )
        if campaign:
            if self.object.plot_id:
                visible_to = (
                    ("G", "P", "A")
                    if campaign.may_edit(self.request.user)
                    else ("P", "A")
                    if campaign.is_player(self.request.user)
                    else ("A",)
                )
                context["may_view"] = PlotElement.objects.filter(
                    plot=self.object.plot,
                    npc=self.object,
                    npc_visibility__in=visible_to,
                ).exists()
            else:
                context["may_view"] = True
            if not context["may_view"]:
                raise PermissionDenied()
        else:
            context["may_view"] = False
        return context


class XhrAddNpcToPlayerContactsView(View):
    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, id=kwargs["campaign_pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()

        npc = get_object_or_404(
            Character.objects.filter(
                id=kwargs["character_pk"], plotelement__plot__campaign=campaign
            ).distinct()
        )
        for character in campaign.character_set.all():
            Contact.objects.get_or_create(
                character=character,
                name=npc.name,
                defaults={"description": npc.description},
            )

        return HttpResponse(
            '<button class="btn btn-outline-primary w-100 btn-sm mb-2" disabled>'
            '<i class="fas fa-user-check fa-fw"></i> '
            + str(_("Added to player contacts"))
            + "</button>"
        )


class XhrFoeSidebarView(BaseSidebarView):
    model = CampaignFoe

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not self.object.campaign.may_edit(self.request.user):
            raise PermissionDenied()
        return context


class XhrPlotHandoutSidebarView(DetailView):
    model = Handout
    template_name = "campaigns/sidebar/handout.html"

    def get_queryset(self):
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        visible_to = (
            ("G", "P", "A")
            if campaign.may_edit(self.request.user)
            else (("P", "A") if campaign.is_player(self.request.user) else ("A",))
        )
        return Handout.objects.filter(
            plotelement__plot__campaign=campaign,
            plotelement__handouts_visibility__in=visible_to,
        ).distinct()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        context["campaign"] = campaign
        context["may_edit"] = campaign.may_edit(self.request.user)
        return context


class XhrPlotLocationSidebarView(DetailView):
    model = Location
    template_name = "campaigns/sidebar/location.html"

    def get_queryset(self):
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        visible_to = (
            ("G", "P", "A")
            if campaign.may_edit(self.request.user)
            else (("P", "A") if campaign.is_player(self.request.user) else ("A",))
        )
        return Location.objects.filter(
            plotelement__plot__campaign=campaign,
            plotelement__locations_visibility__in=visible_to,
        ).distinct()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        context["campaign"] = campaign
        context["may_edit"] = campaign.may_edit(self.request.user)
        return context


class XhrPlotFoeSidebarView(DetailView):
    model = Foe
    template_name = "campaigns/sidebar/plot_foe.html"

    def get_queryset(self):
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        visible_to = (
            ("G", "P", "A")
            if campaign.may_edit(self.request.user)
            else (("P", "A") if campaign.is_player(self.request.user) else ("A",))
        )
        return Foe.objects.filter(
            plotelement__plot__campaign=campaign,
            plotelement__foes_visibility__in=visible_to,
        ).distinct()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
        context["campaign"] = campaign
        context["may_edit"] = campaign.may_edit(self.request.user)
        return context


class XhrSearchFoeSidebarView(DetailView):
    template_name = "campaigns/sidebar/search_foe.html"
    model = Campaign

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["may_edit"] = self.object.may_edit(self.request.user)
        foes = Foe.objects.all()

        if self.request.world is not None:
            foes = foes.filter(extensions=self.request.world.extension)

        context["foes"] = foes.order_by("name_de")
        return context


class XhrSelectNPCView(DetailView):
    model = Campaign
    template_name = "campaigns/fragments/select_npc.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["characters"] = Character.objects.filter(
            created_by=self.request.user
        ).exclude(id__in=self.object.npc_set.all())
        context["campaign"] = self.object
        return context


class CloneNPCView(View):
    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, pk=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()

        character = get_object_or_404(Character, pk=kwargs["character_pk"])
        character.clone(new_npc_campaign=campaign)
        return render(
            request,
            "campaigns/fragments/select_npc.html",
            {
                "characters": Character.objects.filter(
                    created_by=self.request.user
                ).exclude(id__in=campaign.npc_set.all()),
                "campaign": campaign,
            },
        )


class AssignNPCView(View):
    def post(self, request, *args, **kwargs):
        campaign = get_object_or_404(Campaign, pk=kwargs["pk"])
        if not campaign.may_edit(request.user):
            raise PermissionDenied()

        character = get_object_or_404(
            Character, pk=kwargs["character_pk"], created_by=request.user
        )
        character.npc_campaign = campaign
        character.save()
        messages.success(request, _("NPC assigned to this campaign."))
        return render(
            request,
            "campaigns/fragments/select_npc.html",
            {
                "characters": Character.objects.filter(
                    created_by=self.request.user
                ).exclude(id__in=campaign.npc_set.all()),
                "campaign": campaign,
            },
        )


class XhrCampaignGameLogView(ListView):
    paginate_by = 20

    def get_queryset(self):
        campaign = get_object_or_404(Campaign, id=self.kwargs["campaign_pk"])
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

        icon_class = "fas" if campaign.is_favorite else "far"
        template = f'<i class="{icon_class} fa-star fa-2x text-warning"></i>'
        return HttpResponse(template)
