"""The character creation wizard."""

from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.mail import mail_admins
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.translation import gettext
from django.views.generic import DetailView, FormView, TemplateView

from apps.armory.models import CurrencyMapUnit
from apps.campaigns.models import Campaign
from apps.characters.card_list import (
    CardListMixin,
    card_context,
    inline_panes,
    list_url,
)
from apps.characters.character_objects import CreationTemplateObject
from apps.characters.forms import (
    CreateCharacterDataForm,
    CreateCharacterExtensionsForm,
)
from apps.characters.models import Character, CharacterAttribute, CharacterSkill
from apps.characters.views.base import CharacterEditView, id_or_404
from apps.homebrew.models import (
    exclude_foreign_homebrew,
    homebrew_for_character,
)
from apps.homebrew.visibility import sees_campaign_secrets
from apps.pantheon.models import Entity
from apps.plots.models import PlotElement
from apps.rules.models import (
    Attribute,
    Extension,
    Lineage,
    Skill,
    Template,
)


def offered_templates(character, user):
    """The templates ``user`` may give ``character`` while creating it."""
    return homebrew_for_character(
        Template.objects.choosable_for(character), character, user
    )


def has_variant_choice(character, user):
    """Whether creation asks for the variant: it is still open and at least
    two are on offer. The only one on offer is given without a question."""
    return character.in_creation and len(character.variants_on_offer(user)[:2]) > 1


def give_only_variant(character, user):
    """Give a character in creation the variant that needs no question: the
    only one on offer, also if there were more when the form was sent."""
    if not character.in_creation or character.variant is not None:
        return
    variants = character.variants_on_offer(user)[:2]
    if len(variants) == 1:
        character.set_variant(variants[0])


def variant_missing(character, user):
    """Whether the variant step has to come first: no template and no end of
    creation before the choice."""
    return (
        character.in_creation
        and character.variant is None
        and has_variant_choice(character, user)
    )


class CreateCharacterView(TemplateView):
    template_name = "characters/create_character.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["extensions"] = Extension.objects.selectable(Extension.TYPE_WORLD)
        return context


class CreateCharacterEpochView(TemplateView):
    template_name = "characters/create_character_epoch.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["world_pk"] = self.kwargs["world_pk"]
        context["extensions"] = Extension.objects.selectable(Extension.TYPE_EPOCH)
        return context


class CreateCharacterExtensionsView(FormView):
    template_name = "characters/create_character_extensions.html"
    form_class = CreateCharacterExtensionsForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["world_pk"] = self.kwargs["world_pk"]
        context["epoch_pk"] = self.kwargs["epoch_pk"]
        context["extensions"] = Extension.objects.selectable(Extension.TYPE_EXTENSION)
        return context


class CreationScopeMixin:
    """Whose homebrew a character being created may draw from: the campaign
    of a valid invite link (URL kwargs, or the query of the creation form's
    info requests) or the plot of a ``plot_element_pk`` its editor creates
    an NPC for."""

    @cached_property
    def campaign_to_join(self):
        """The campaign of a valid invite link. A campaign whose players pick
        a predefined character and may not create their own refuses (403)."""
        campaign_pk = self.kwargs.get("campaign_pk", None)
        campaign_hash = self.kwargs.get("hash", "")
        if campaign_pk is None:
            # The info view gets them from the creation form's query.
            campaign_pk = self.request.GET.get("campaign_pk") or None
            campaign_hash = self.request.GET.get("hash", "")
        if campaign_pk is not None:
            campaign = Campaign.objects.filter(id=campaign_pk).first()
            if campaign is not None and campaign.campaign_hash == campaign_hash:
                if not campaign.allows_custom_characters:
                    raise PermissionDenied()
                return campaign
        return None

    @cached_property
    def homebrew_scope(self):
        """``(campaign, master, secrets)``: whose homebrew lineages and
        entities the new character may have.

        An NPC of a plot element its editor creates gets the homebrew of the
        plot's campaign, hidden objects included, or the lore of its master;
        a character joining a campaign that campaign's homebrew as the user
        sees it (``sees_campaign_secrets``: what players see, unless the game
        master creates it); any other character canon content only.
        """
        element_pk = self.request.GET.get("plot_element_pk")
        if element_pk:
            element = (
                PlotElement.objects.filter(pk=element_pk).select_related("plot").first()
            )
            if element is not None and element.plot.may_edit(self.request.user):
                plot = element.plot
                return plot.campaign, (plot if plot.is_master else None), True
        campaign = self.campaign_to_join
        secrets = campaign is not None and sees_campaign_secrets(
            campaign, self.request.user
        )
        return campaign, None, secrets

    def offered(self, queryset):
        """``queryset`` without the homebrew the new character may not have."""
        campaign, master, secrets = self.homebrew_scope
        return exclude_foreign_homebrew(
            queryset, campaign=campaign, plot=master, secrets=secrets
        )

    def offered_variants(self, lineage, extensions):
        """The variants of ``lineage`` the new character may have, in
        ``extensions``; ``npc_only`` ones for the NPC of a plot element."""
        campaign, master, secrets = self.homebrew_scope
        return lineage.variants_on_offer(
            extensions,
            for_npc=bool(self.request.GET.get("plot_element_pk")),
            campaign=campaign,
            plot=master,
            secrets=secrets,
        )

    def scope_query(self):
        """The query that hands this scope on to the info view."""
        values = {}
        if self.campaign_to_join is not None:
            values["campaign_pk"] = self.campaign_to_join.pk
            values["hash"] = self.campaign_to_join.campaign_hash
        if self.request.GET.get("plot_element_pk"):
            values["plot_element_pk"] = self.request.GET["plot_element_pk"]
        return urlencode(values)


class CreateCharacterDataView(CreationScopeMixin, FormView):
    form_class = CreateCharacterDataForm
    template_name = "characters/character_form.html"

    def dispatch(self, request, *args, **kwargs):
        # Campaign NPCs are made in the campaign plot, so a campaign link only
        # creates player characters.
        if kwargs.get("type", "pc") != "pc":
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    @property
    def selected_extensions(self):
        return Extension.objects.filter(
            id__in=[
                self.kwargs["epoch_pk"],
                self.kwargs["world_pk"],
                *self.request.GET.getlist("extensions"),
            ]
        )

    @property
    def lineages(self):
        lineages = Lineage.objects.for_extensions(self.selected_extensions)
        # NPC-only lineages are for the NPCs of a plot element, not for players.
        if not self.request.GET.get("plot_element_pk"):
            lineages = lineages.playable()
        return self.offered(lineages).distinct()

    @property
    def entities(self):
        return self.offered(
            Entity.objects.for_extensions(self.selected_extensions)
        ).distinct()

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["lineage"].queryset = self.lineages
        form.fields["entity"].queryset = self.entities

        world = Extension.objects.get(id=self.kwargs["world_pk"])
        if world.currency_map is not None:
            form.fields["currency_map"].widget = forms.HiddenInput()
        if self.campaign_to_join:
            form.fields["currency_map"].widget = forms.HiddenInput()
            form.fields["seed_money"].widget = forms.HiddenInput()
        qs = Extension.objects.filter(
            id__in=self.request.GET.getlist("extensions"), identifier="pantheon"
        )
        if (
            not qs.exists()
            and not world.fixed_extensions.filter(identifier="pantheon").exists()
            and not (
                self.campaign_to_join
                and self.campaign_to_join.extensions.filter(
                    identifier="pantheon"
                ).exists()
            )
        ):
            form.fields["entity"].widget = forms.HiddenInput()
            form.fields["attitude"].widget = forms.HiddenInput()

        return form

    @transaction.atomic
    def form_valid(self, form):
        self.object = Character.objects.create(
            name=form.cleaned_data["name"],
            currency_map=form.cleaned_data["currency_map"],
            date_of_birth=form.cleaned_data["date_of_birth"],
            lineage=form.cleaned_data["lineage"],
            health=form.cleaned_data["lineage"].base_max_health,
            arcana=form.cleaned_data["lineage"].base_max_arcana,
            size=form.cleaned_data["size"],
            weight=form.cleaned_data["weight"],
            entity=form.cleaned_data["entity"],
            attitude=form.cleaned_data["attitude"],
            pronoun=form.cleaned_data["pronoun"],
            in_creation=True,
        )
        self.object.extensions.add(form.cleaned_data["epoch"])
        self.object.extensions.add(form.cleaned_data["world"])

        self.object.charactercurrency_set.create(
            currency_map_unit=CurrencyMapUnit.objects.get(
                currency_map=form.cleaned_data["currency_map"], is_common=True
            ),
            quantity=form.cleaned_data["seed_money"],
        )

        for e in form.cleaned_data["extensions"]:
            self.object.extensions.add(e)
        CharacterSkill.objects.bulk_create(
            CharacterSkill(character=self.object, skill=skill)
            for skill in Skill.objects.all()
        )
        CharacterAttribute.objects.bulk_create(
            CharacterAttribute(character=self.object, attribute=attribute)
            for attribute in Attribute.objects.all()
        )

        if self.campaign_to_join is not None:
            for ext in self.campaign_to_join.extensions.all():
                self.object.extensions.add(ext)
            self.object.campaign = self.campaign_to_join

        self.object.created_by = (
            self.request.user if self.request.user.is_authenticated else None
        )
        self.object.save()

        plot_element_pk = self.request.GET.get("plot_element_pk")
        if plot_element_pk:
            plot_element = get_object_or_404(PlotElement, pk=plot_element_pk)
            plot = plot_element.plot
            if not plot.may_edit(self.request.user):
                raise PermissionDenied()
            self.object.plot = plot
            self.object.save()
            plot_element.npc.add(self.object)

        # Of several variants the next step asks for one (``get_success_url``).
        give_only_variant(self.object, self.request.user)

        return super().form_valid(form)

    def get_initial(self):
        world = Extension.objects.get(id=self.kwargs["world_pk"])

        extensions = Extension.objects.filter(
            id__in=self.request.GET.getlist("extensions")
        )
        if world.fixed_extensions.exists():
            extensions = world.fixed_extensions.all()

        initial = {
            "epoch": self.kwargs["epoch_pk"],
            "world": self.kwargs["world_pk"],
            "lineage": self.lineages.earliest("id"),
            "extensions": extensions,
        }

        if world.currency_map is not None:
            initial["currency_map"] = world.currency_map

        # Campaign overrides world currency map and seed money
        if self.campaign_to_join is not None:
            initial["seed_money"] = self.campaign_to_join.seed_money
            initial["currency_map"] = self.campaign_to_join.currency_map
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["extensions"] = Extension.objects.active().filter(
            type__in=[Extension.TYPE_EXTENSION, Extension.TYPE_WORLD],
            is_mandatory=False,
        )
        context["campaign"] = self.campaign_to_join
        extensions = [("extensions", e.pk) for e in self.get_initial()["extensions"]]
        context["info_query"] = "&".join(
            filter(None, [self.scope_query(), urlencode(extensions)])
        )
        context["world_pk"] = self.kwargs["world_pk"]
        context["epoch_pk"] = self.kwargs["epoch_pk"]
        context["creation_summary"] = {
            "world": Extension.objects.get(id=self.kwargs["world_pk"]),
            "epoch": Extension.objects.get(id=self.kwargs["epoch_pk"]),
            "extensions": self.get_initial()["extensions"],
            "campaign": self.campaign_to_join,
        }
        return context

    def get_success_url(self):
        step = (
            "create_character_variant"
            if variant_missing(self.object, self.request.user)
            else "create_character_constructed"
        )
        return reverse(f"characters:{step}", kwargs={"pk": self.object.id})


class CreateCharacterInfoView(CreationScopeMixin, TemplateView):
    """The help next to a field of the creation form. A lineage or entity is
    described only if the form may offer it (``CreationScopeMixin``)."""

    template_name = "characters/_create_character_info.html"

    def get_context_data(self, **kwargs):
        field = self.request.GET.get("field")
        value = self.request.GET.get("value")
        try:
            return getattr(self, f"{field}_info")(value)
        except AttributeError:
            return {}

    def entity_info(self, value):
        if not value:
            return {
                "title": gettext("Entity"),
                "description": gettext(
                    "Choose an entity if your character follows one. Leave this empty if they do not."
                ),
            }
        try:
            entity = self.offered(Entity.objects.all()).filter(id=value).first()
        except ValueError:
            return {}
        if entity is None:
            return {}
        pictured = entity.shown_image_owner(self.request.user)
        return {
            "title": entity.name,
            "description": entity.shown_text(self.request.user).plain,
            "image": pictured.image if pictured else None,
        }

    def name_info(self, value):
        return {
            "title": gettext("Name"),
            "description": gettext("Choose a suitable name for your character."),
        }

    def size_info(self, value):
        world = Extension.objects.get(id=self.kwargs["world_pk"]).world_set.latest("id")
        return {
            "title": gettext("Size"),
            "description": gettext("Enter the size of your character in %(unit)s.")
            % {"unit": world.info_name_cm},
        }

    def weight_info(self, value):
        world = Extension.objects.get(id=self.kwargs["world_pk"]).world_set.latest("id")
        return {
            "title": gettext("Weight"),
            "description": gettext("Enter the weight of your character in %(unit)s.")
            % {"unit": world.info_name_kg},
        }

    def pronoun_info(self, value):
        return {
            "title": gettext("Pronouns"),
            "description": gettext(
                "At several places in the interface, your character will be referred to using their"
                " pronouns. Choose the pronouns that best describe your character."
            ),
        }

    def date_of_birth_info(self, value):
        return {
            "title": gettext("Date of birth"),
            "description": gettext("Enter the birthdate of your character."),
        }

    def seed_money_info(self, value):
        return {
            "title": gettext("Seed Money"),
            "description": gettext(
                """Specify a starting capital for your character. The seed money is usually
            defined by the game master and determines how much equipment the character can have at the
            beginning of the game."""
            ),
        }

    def lineage_info(self, value):
        try:
            lineage = self.offered(Lineage.objects.all()).filter(id=value).first()
        except ValueError:
            return {}
        if lineage is None:
            return {}
        world = Extension.objects.filter(pk=self.kwargs["world_pk"])
        campaign = self.campaign_to_join
        extensions = Extension.objects.filter(
            Q(pk__in=[self.kwargs["world_pk"], self.kwargs["epoch_pk"]])
            | Q(pk__in=world.values("fixed_extensions"))
            | Q(pk__in=self.request.GET.getlist("extensions"))
            | Q(pk__in=campaign.extensions.values("pk") if campaign else [])
        )
        variants = self.offered_variants(lineage, extensions).for_cards()
        world_id = self.kwargs["world_pk"]
        return {
            "title": lineage.name,
            "description": lineage.description,
            "lineage": lineage,
            "variants": variants,
            "variant_images": any(variant.image_for(world_id) for variant in variants),
            "image_world_id": world_id,
        }

    def attitude_info(self, value):
        return {
            "title": gettext("Attitude"),
            "description": gettext(
                """The attitude indicates the morality of the character. The value ranges
            from 0 to 100, with an attitude of 0 corresponding to a deeply evil character and a value of 100
            corresponding to a good character. The value is freely selectable and can be changed by actions in the game.
            """
            ),
        }

    def currency_map_info(self, value):
        return {
            "title": gettext("Currency Map"),
            "description": gettext(
                """The currency map specifies which currency units are available to the character.
            It is usually set by the campaign or the world."""
            ),
        }


class CharacterCreationAccessMixin:
    """The creation steps of a character are only for those who may edit it."""

    def get_object(self, queryset=None):
        character = super().get_object(queryset)
        if not character.may_edit(self.request.user):
            raise PermissionDenied()
        return character


class CreateCharacterVariantView(CharacterCreationAccessMixin, DetailView):
    """The step between the form and the templates, if the lineage has two or
    more variants on offer: the character gets one of them. Until creation is
    finished another one may replace it here."""

    template_name = "characters/create_character_variant.html"
    model = Character

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        if not self.object.in_creation:
            return redirect(self.object.get_absolute_url())
        if not has_variant_choice(self.object, request.user):
            return self.next_step()
        return self.render_to_response(self.get_context_data())

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            variants=self.object.variants_on_offer(self.request.user).for_cards(),
            chosen=self.object.variant,
            image_world_id=self.object.image_world_id,
            **kwargs,
        )

    def next_step(self):
        give_only_variant(self.object, self.request.user)
        return redirect("characters:create_character_constructed", pk=self.object.pk)

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        self.object = self.get_object(Character.objects.select_for_update(of=("self",)))
        if not self.object.in_creation:
            raise PermissionDenied()
        if not has_variant_choice(self.object, request.user):
            return self.next_step()
        variant = get_object_or_404(
            self.object.variants_on_offer(request.user),
            pk=id_or_404(request.POST.get("variant")),
        )
        if not self.may_afford(variant):
            context = self.get_context_data(too_expensive=variant)
            return self.render_to_response(context, status=400)
        self.object.set_variant(variant)
        return self.next_step()

    def may_afford(self, variant):
        """Whether the points still cover the templates chosen so far. Without
        any the variant is free to choose, whatever it costs."""
        current = self.object.variant
        extra = variant.cost - (current.cost if current else 0)
        return (
            extra <= max(self.object.remaining_template_points, 0)
            or not self.object.charactertemplate_set.exclude(
                template__variant_of=self.object.lineage_id
            ).exists()
        )


class XhrCreateCharacterPreviewView(CharacterCreationAccessMixin, DetailView):
    model = Character
    template_name = "characters/fragments/character.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"fragment_template": "character", "model_name": "Character"})
        return context


class CreateCharacterConstructedView(
    CardListMixin, CharacterCreationAccessMixin, DetailView
):
    """The template step of a new character: a lazy card list of the templates
    it may start with (``CreationTemplateObject``), one tab's first cards with
    the page, the others and the search from the server (``card_list``)."""

    template_name = "characters/create_character_constructed.html"
    model = Character

    def get_character_object(self):
        character = self.get_object()
        return CreationTemplateObject(
            self.request,
            character,
            campaign=character.pc_or_npc_campaign,
            user=self.request.user,
        )

    def get_object(self, queryset=None):
        if not hasattr(self, "_character"):
            self._character = super().get_object(queryset)
        return self._character

    def get(self, request, *args, **kwargs):
        if variant_missing(self.get_object(), request.user):
            return self.variant_step()
        return super().get(request, *args, **kwargs)

    def variant_step(self):
        return redirect("characters:create_character_variant", pk=self.kwargs["pk"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        character_object = self.character_object
        panes = inline_panes(self.request, character_object)
        context.update(
            card_context(self.request, character_object),
            panes=panes,
            initial_pane=character_object.initial_pane,
            has_objects=any(pane.total for pane, _page in panes),
            list_url=list_url(self.request, character_object),
            warnings=self.object.warnings(self.request.world),
            has_variant_choice=has_variant_choice(self.object, self.request.user),
        )
        return context

    def post(self, request, *args, **kwargs):
        with transaction.atomic():
            # Locked, so that no variant is chosen while creation ends.
            obj = self.get_object(Character.objects.select_for_update(of=("self",)))
            if variant_missing(obj, request.user):
                return self.variant_step()
            give_only_variant(obj, request.user)
            obj.set_initial_reputation(
                obj.reputation_spent + obj.remaining_template_points
            )
            obj.health = obj.max_health
            obj.arcana = obj.max_arcana
            obj.in_creation = False
            obj.save()
        if not settings.DEBUG:
            mail_admins(
                "PhaseSix: New Character",
                render_to_string(
                    "characters/mail/character_created_admin_notification.html",
                    {"character": obj, "base_url": settings.BASE_URL},
                ),
            )
        return HttpResponseRedirect(obj.get_absolute_url())


class XhrConstructedAddTemplateView(CharacterEditView):
    forbidden_response = {"status": "noop"}

    def edit(self, request, character, **kwargs):
        if variant_missing(character, request.user):
            return JsonResponse(self.forbidden_response)
        template = get_object_or_404(
            offered_templates(character, request.user),
            id=id_or_404(request.POST.get("template_id")),
        )
        remaining_points = character.remaining_template_points
        if template.cost > remaining_points:
            return JsonResponse({"status": "notenoughpoints"})
        character.add_template(template)
        return JsonResponse(
            {
                "status": "ok",
                "warnings": character.warnings(self.request.world),
                "remaining_points": remaining_points - template.cost,
            }
        )


class XhrConstructedRemoveTemplateView(CharacterEditView):
    forbidden_response = {"status": "noop"}

    def edit(self, request, character, **kwargs):
        template = get_object_or_404(
            Template, id=id_or_404(request.POST.get("template_id"))
        )
        # Refuses the variant, which its own step replaces.
        character.remove_template(template)
        return JsonResponse(
            {
                "status": "ok",
                "warnings": character.warnings(self.request.world),
                "remaining_points": character.remaining_template_points,
            }
        )
