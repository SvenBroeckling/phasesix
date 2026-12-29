"""The character sheet: detail page, sidebars, fragments, notes, contacts and PDF."""

from dataclasses import dataclass

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db.models import Prefetch, prefetch_related_objects
from django.http import Http404, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.text import format_lazy
from django.utils.translation import get_language, gettext
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import (
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
)

from apps.armory.models import ProtectionType
from apps.body_modifications.models import SocketLocation
from apps.campaigns.models import Roll
from apps.characters.forms import (
    AddCharacterToStartPageForm,
    CharacterImageForm,
    ContactForm,
)
from apps.characters.models import (
    CIVIC_SCORE_MAX,
    CIVIC_SCORE_MIN,
    CIVIC_SCORE_STEPS,
    Character,
    CharacterAttribute,
    CharacterBodyModification,
    CharacterFoe,
    CharacterItem,
    CharacterNote,
    CharacterQuirk,
    CharacterRecipe,
    CharacterRiotGear,
    CharacterSkill,
    CharacterSpell,
    CharacterSpellTemplate,
    CharacterTemplate,
    CharacterVehicle,
    CharacterWeapon,
)
from apps.characters.openai import (
    CharacterLeadImageService,
    CharacterRandomFillService,
    LeadImageError,
)
from apps.characters.sheet_pdf import render_character_sheet
from apps.characters.template_removal import TemplateRemoval
from apps.characters.views.base import CharacterEditView
from apps.characters.views.creation import variant_missing
from apps.magic.models import SpellTemplateModifier
from apps.portal.models import user_may_use_ai
from apps.portal.profile import render_own_profile_lists
from apps.rules.models import Knowledge, StatusEffect, Template
from apps.worlds.models import WorldLeadImage
from apps.worlds.shown import add_fallback_hints
from phasesix.utils import archive_response


class CharacterSheetAccessMixin:
    """Refuses the sheet of a plot NPC to everyone but its editors.

    The object is a character or one of its children (``.character``).
    """

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        character = (
            obj if isinstance(obj, Character) else getattr(obj, "character", None)
        )
        if character is not None and not character.may_view_sheet(
            self.request.user, self.request
        ):
            raise PermissionDenied()
        return obj


def sheet_section_context(character):
    """The ``show_*`` flags of the sheet sections the character's extensions enable.

    Body modifications need the extension bodymod to be added
    (``body_modifications_addable``); a character without it that still holds
    some sees them, read-only. Vehicles likewise need the extension vehicles
    (``vehicles_addable``)."""
    enabled = character.extension_enabled
    bodymod = bool(enabled.get("bodymod"))
    vehicles = bool(enabled.get("vehicles"))
    return {
        "show_magic": bool(enabled.get("magic") and character.is_magical),
        "show_pantheon": bool(enabled.get("pantheon")),
        "show_body_modifications": bodymod
        or character.characterbodymodification_set.exists(),
        "body_modifications_addable": bodymod,
        "show_horror": bool(enabled.get("horror")),
        "show_civic": bool(enabled.get("project2070")),
        "show_recipes": bool(enabled.get("potions")),
        "show_vehicles": vehicles or character.charactervehicle_set.exists(),
        "vehicles_addable": vehicles,
    }


class CharacterDetailView(CharacterSheetAccessMixin, DetailView):
    model = Character

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["may_edit"] = self.object.may_edit(self.request.user)
        context["may_view_sheet"] = self.object.may_view_sheet(
            self.request.user, self.request
        )
        context["may_archive"] = self.object.may_archive(self.request.user)
        # Left creation before its variant was chosen: the way back to that step.
        context["variant_missing"] = context["may_edit"] and variant_missing(
            self.object, self.request.user
        )
        context.update(sheet_section_context(self.object))
        if self.request.user.is_superuser:
            context["start_page_lead_images"] = list(
                WorldLeadImage.objects.filter(character=self.object).select_related(
                    "world"
                )
            )
        return context


class CharacterStartPageView(View):
    """Shared superuser check and character lookup for the start page actions."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied()
        self.character = get_object_or_404(Character, slug=kwargs["slug"])
        return super().dispatch(request, *args, **kwargs)


class AddCharacterToStartPageView(CharacterStartPageView, FormView):
    template_name = "characters/modals/add_to_start_page.html"
    form_class = AddCharacterToStartPageForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["character"] = self.character
        return context

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["character"] = self.character
        kwargs["brand_world"] = self.request.world
        return kwargs

    def form_valid(self, form):
        """Errors stay in the modal: the form is rendered again with them."""
        try:
            CharacterLeadImageService(
                character=self.character, world=form.cleaned_data["world"]
            ).create()
        except LeadImageError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)

        messages.success(self.request, _("The character was added to the start page."))
        return HttpResponseRedirect(self.character.get_absolute_url())


class RemoveCharacterFromStartPageView(CharacterStartPageView):
    template_name = "characters/modals/remove_from_start_page.html"

    def get_lead_images(self):
        return WorldLeadImage.objects.filter(character=self.character).select_related(
            "world"
        )

    def get(self, request, *args, **kwargs):
        return render(
            request,
            self.template_name,
            {"character": self.character, "lead_images": self.get_lead_images()},
        )

    def post(self, request, *args, **kwargs):
        deleted, _ignored = self.get_lead_images().delete()
        if deleted:
            messages.success(
                request, _("The character was removed from the start page.")
            )
        else:
            messages.info(request, _("The character is not on any start page."))
        return HttpResponseRedirect(self.character.get_absolute_url())


class CloneCharacterView(View):
    def post(self, request, *args, **kwargs):
        character = get_object_or_404(Character, slug=kwargs["slug"])
        if not character.may_edit(request.user):
            raise PermissionDenied()

        # The copy is its maker's; a visitor's copy of their own character has none.
        user = request.user if request.user.is_authenticated else None
        clone = character.clone(created_by=user)
        messages.success(
            request,
            _("Character cloned. You are now viewing the duplicate."),
        )
        return HttpResponseRedirect(clone.get_absolute_url())


class CharacterFillRandomView(View):
    def post(self, request, *args, **kwargs):
        character = get_object_or_404(Character, pk=kwargs["pk"])
        if not character.may_edit(request.user):
            raise PermissionDenied()
        if not user_may_use_ai(request.user):
            raise PermissionDenied()

        try:
            added = CharacterRandomFillService(
                character, request.user
            ).fill_randomly_from_openai()
        except ValueError as exc:
            messages.error(request, gettext(str(exc)))
            return HttpResponseRedirect(character.get_absolute_url())
        except Exception:
            messages.error(request, _("Random fill failed. Please try again later."))
            return HttpResponseRedirect(character.get_absolute_url())

        summary = ", ".join(f"{key}: {value}" for key, value in added.items() if value)
        if summary:
            messages.success(
                request,
                _("Random fill complete. Added: %(summary)s") % {"summary": summary},
            )
        else:
            messages.info(request, _("Random fill complete. No changes were added."))
        return HttpResponseRedirect(character.get_absolute_url())


class XhrDiceLogView(ListView):
    template_name = "characters/dice_log.html"
    paginate_by = 8

    def get_queryset(self):
        character = get_object_or_404(Character, id=self.kwargs["pk"])
        if not character.may_view_sheet(self.request.user, self.request):
            raise PermissionDenied()
        if character.campaign:
            return Roll.objects.filter(campaign=character.campaign)
        return Roll.objects.filter(character=character)


class XhrDeleteCharacterView(View):
    def post(self, request, *args, **kwargs):
        obj = Character.objects.get(id=kwargs["pk"])
        if obj.created_by == self.request.user:
            messages.info(request, _("Character deleted."))
            obj.delete()
        if request.htmx:
            response = HttpResponse(status=204)
            response["HX-Redirect"] = reverse("index")
            return response
        return HttpResponseRedirect(reverse("index"))


# The value breakdowns (``apps.characters.breakdown``) each character sidebar
# gets: ``<name>_breakdown`` in its context is ``character.<name>_breakdown()``.
SIDEBAR_BREAKDOWNS = {
    "wounds": ("max_health",),
    "protection": ("base_protection",),
    "combat": ("evasion", "actions", "minimum_roll"),
    "dice": (
        "bonus_dice",
        "destiny_dice",
        "rerolls",
        "minimum_roll",
        "rest_minimum_roll",
    ),
    "horror": ("base_stress", "max_stress"),
    "magic": ("max_arcana", "spell_points", "spell_minimum_roll"),
    "biostrain": ("bio_strain", "energy_produced", "energy_consumed"),
    "languages": ("languages",),
    "contacts": ("contacts",),
    "civic_score": ("civic_score",),
}

# Per value of a sidebar with several breakdowns: its name in a compact row and
# the title of its own section (sidebar/_breakdown_group.html).
BREAKDOWN_TITLES = {
    "evasion": (_("Evasion"), _("Where the evasion comes from")),
    "actions": (_("Actions"), _("Where the actions come from")),
    "minimum_roll": (_("Minimum Roll"), _("Where the minimum roll comes from")),
    "bonus_dice": (_("Bonus Dice"), _("Where the bonus dice come from")),
    "destiny_dice": (_("Destiny Dice"), _("Where the destiny dice come from")),
    "rerolls": (_("Rerolls"), _("Where the rerolls come from")),
    "rest_minimum_roll": (
        _("Rest Minimum Roll"),
        _("Where the rest minimum roll comes from"),
    ),
    "base_stress": (_("Base stress"), _("Where the base stress comes from")),
    "max_stress": (_("Stress maximum"), _("Where the maximum comes from")),
    "max_arcana": (_("Arcana"), _("Where the arcana come from")),
    "spell_points": (_("Spell points"), _("Where the spell points come from")),
    "spell_minimum_roll": (
        _("Spell minimum roll"),
        _("Where the spell minimum roll comes from"),
    ),
    "bio_strain": (_("Biostrain"), _("Where the biostrain comes from")),
    "energy_produced": (_("Energy produced"), _("Where the energy comes from")),
    "energy_consumed": (_("Energy consumed"), _("What uses the energy")),
}


@dataclass(frozen=True)
class BreakdownItem:
    """One value of a sidebar with several breakdowns. A value with one source
    or none is ``compact``: it shares one card with the other compact values
    instead of a section of its own."""

    name: str
    label: str
    title: str
    breakdown: object

    @property
    def entries(self):
        return self.breakdown.entries if self.breakdown is not None else ()

    @property
    def compact(self):
        return len(self.entries) <= 1

    @property
    def entry(self):
        return self.entries[0] if self.entries else None


def breakdown_or_none(method, *args):
    """``method(*args)``, or None for a character that lacks a row the value
    reads (an attribute or skill); the sidebar then shows no sources."""
    try:
        return method(*args)
    except ObjectDoesNotExist:
        return None


def civic_steps(score):
    """The civic score sidebar's buttons: key (CharacterModifyCivicScoreView's
    step), label, accessible name, and off where the score cannot move that way."""
    return [
        {
            "key": key,
            "label": label,
            "title": title,
            "disabled": score <= CIVIC_SCORE_MIN
            if CIVIC_SCORE_STEPS[key] < 0
            else score >= CIVIC_SCORE_MAX,
        }
        for key, label, title in (
            ("minus5", "−5", _("Lower the civic score by 5")),
            ("minus1", "−1", _("Lower the civic score by 1")),
            ("plus1", "+1", _("Raise the civic score by 1")),
            ("plus5", "+5", _("Raise the civic score by 5")),
        )
    ]


class XhrSidebarView(CharacterSheetAccessMixin, DetailView):
    # Mapping from sidebar_template to model
    template_model_map = {
        "attribute": CharacterAttribute,
        "body_modification": CharacterBodyModification,
        "biostrain": Character,
        "character": Character,
        "civic_score": Character,
        "combat": Character,
        "create_note": Character,
        "contacts": Character,
        "currency": Character,
        "dice": Character,
        "magic": Character,
        "grace": Character,
        "horror": Character,
        "initiative": Character,
        "quirk": CharacterQuirk,
        "item": CharacterItem,
        "knowledge": Character,  # Context depends on knowledge_pk
        "languages": Character,
        "note": CharacterNote,
        "priest_action": Character,  # Context depends on priest_action_pk
        "protection": Character,
        "reputation": Character,
        "foe": CharacterFoe,
        "riot_gear": CharacterRiotGear,
        "skill": CharacterSkill,
        "spell": CharacterSpell,
        "template": CharacterTemplate,
        # A template's shadow by the character's row, so the sheet's access
        # rule applies (a template by id would reach any homebrew).
        "template_shadow": CharacterTemplate,
        "lineage_rules": Character,
        "weapon": CharacterWeapon,
        "weaponless": Character,
        "wounds": Character,
        "recipe": CharacterRecipe,
        "vehicle_rules": CharacterVehicle,
    }

    def get_model(self):
        sidebar_template = self.kwargs.get("sidebar_template")
        model = self.template_model_map.get(sidebar_template)
        if not model:
            raise Http404("Invalid sidebar template")
        return model

    def get_queryset(self):
        return self.get_model().objects.all()

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        # Like the sheet's notes (character_notes): a private note only for its editors.
        if (
            isinstance(obj, CharacterNote)
            and obj.is_private
            and not obj.may_edit(self.request.user)
        ):
            raise Http404()
        return obj

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        sidebar_template = self.kwargs.get("sidebar_template")

        # Common context
        try:
            context["may_edit"] = self.object.may_edit(self.request.user)
        except AttributeError:
            context["may_edit"] = False
        # The original of a wiki page refuses its counters (``check_counters``).
        character = getattr(self.object, "character", self.object)
        context["may_count"] = context["may_edit"] and not character.is_original

        # Additional context for specific templates
        if sidebar_template == "civic_score":
            # Only Sternlos characters have a civic score.
            if not self.object.extension_enabled.get("project2070"):
                raise Http404()
            context["civic_steps"] = civic_steps(self.object.civic_score)
        elif sidebar_template == "character":
            context["character_form"] = CharacterImageForm(instance=self.object)
            add_fallback_hints(context["character_form"], self.request.user)
        elif sidebar_template == "wounds":
            context["status_effects"] = StatusEffect.objects.filter(
                is_active=True
            ).order_by("ordering")
        elif sidebar_template == "protection":
            context["protection_types"] = ProtectionType.objects.all()
        elif sidebar_template == "knowledge":
            knowledge = get_object_or_404(Knowledge, id=self.kwargs["knowledge_pk"])
            context["knowledge"] = knowledge
            context["knowledge_breakdown"] = breakdown_or_none(
                self.object.knowledge_breakdown, knowledge
            )
        elif sidebar_template == "attribute":
            context["attribute_breakdown"] = breakdown_or_none(self.object.breakdown)
        elif sidebar_template == "spell":
            # Cast is off without enough arcana (CharacterCastSpellView refuses it).
            context["can_cast"] = (
                self.object.arcana_cost <= self.object.character.current_arcana
            )
        elif sidebar_template == "skill":
            context["skill_breakdown"] = breakdown_or_none(self.object.breakdown)
        elif sidebar_template == "initiative":
            # Quickness gives the dice, deftness breaks a tie (rulebook, "Initiative").
            rows = self.object.attribute_rows()
            context["quickness"] = rows.get("quickness")
            context["deftness"] = rows.get("deftness")
        elif sidebar_template == "priest_action":
            # Only one the character may use, not any priest action by id.
            context["priest_action"] = get_object_or_404(
                self.object.priest_actions, id=self.kwargs["priest_action_pk"]
            )
        names = SIDEBAR_BREAKDOWNS.get(sidebar_template, ())
        for name in names:
            context[f"{name}_breakdown"] = breakdown_or_none(
                getattr(self.object, f"{name}_breakdown")
            )
        if len(names) > 1:
            context["breakdown_items"] = [
                BreakdownItem(
                    name, *BREAKDOWN_TITLES[name], context[f"{name}_breakdown"]
                )
                for name in names
            ]
        if sidebar_template == "vehicle_rules":
            from apps.vehicles.rules import vehicle_rules

            # The asked rule first (a help button of the vehicle panel names it).
            topic = self.request.GET.get("topic", "")
            from apps.characters.wire_pilot import can_wire_pilot

            rules = vehicle_rules(
                self.object.vehicle,
                self.object.values(),
                wire_pilot=self.object.jacked_in
                or can_wire_pilot(self.object.character),
            )
            context["topic"] = topic
            context["rules"] = sorted(rules, key=lambda rule: rule.key != topic)
        if sidebar_template == "biostrain":
            context["socket_items"] = [
                BreakdownItem(
                    f"sockets_{location.identifier}",
                    location.name,
                    format_lazy(_("Free sockets: {location}"), location=location.name),
                    breakdown_or_none(
                        self.object.sockets_breakdown, location.identifier
                    ),
                )
                for location in SocketLocation.objects.all()
                # A location added in the admin has no ``base_sockets_*`` field
                # on the lineage yet, so it has no breakdown to show.
                if hasattr(self.object.lineage, f"base_sockets_{location.identifier}")
            ]
        return context

    def get_template_names(self):
        sidebar_template = self.kwargs.get("sidebar_template")
        return [f"characters/sidebar/{sidebar_template}.html"]


class XhrRemoveTemplateView(TemplateView):
    """The confirmation before a template leaves the character (its sidebar's
    Remove): what goes with it, and the button that removes it through
    ``xhr_character_objects``. Only for those who may edit the character, as
    the removal itself, and not for the variant, which stays."""

    template_name = "characters/modals/remove_template.html"

    def get(self, request, *args, **kwargs):
        character = get_object_or_404(Character, id=kwargs["pk"])
        if not character.may_edit(request.user):
            raise PermissionDenied()
        character_template = get_object_or_404(
            character.charactertemplate_set.select_related("template"),
            id=kwargs["character_template_pk"],
        )
        character.check_template_removable(character_template.template)
        return self.render_to_response(
            self.get_context_data(
                character=character,
                character_template=character_template,
                removal=TemplateRemoval.of(request, character_template),
            )
        )


#: The fragments that list the character's spells (``characterspell_set.all``).
SPELL_FRAGMENTS = {"combat", "magic"}


def prefetch_fragment_rows(character, fragment):
    """Load what ``fragment`` lists of ``character`` up front, so its rows do
    not query one by one: the spells with what their cards show, and their
    modifications with the modifiers their values are computed from
    (``CharacterSpell.applied_rows`` uses this prefetch), and the templates
    with what their cards show."""
    if fragment == "advancement":
        prefetch_related_objects(
            [character],
            Prefetch(
                "charactertemplate_set__template",
                queryset=Template.objects.for_cards(),
            ),
        )
    if fragment in SPELL_FRAGMENTS:
        prefetch_related_objects(
            [character],
            Prefetch(
                "characterspell_set",
                queryset=CharacterSpell.objects.select_related(
                    "spell__type__reference_attribute",
                    "spell__variant",
                    "spell__shape",
                    "spell__origin",
                    "spell__created_by__profile",
                ).prefetch_related(
                    Prefetch(
                        "characterspelltemplate_set",
                        queryset=CharacterSpellTemplate.objects.select_related(
                            "spell_template"
                        ).prefetch_related(
                            Prefetch(
                                "spell_template__spelltemplatemodifier_set",
                                queryset=SpellTemplateModifier.objects.select_related(
                                    "variant_change", "type_change", "shape_change"
                                ),
                            )
                        ),
                    )
                ),
            ),
        )


class XhrDetailFragmentView(CharacterSheetAccessMixin, DetailView):
    model = Character

    def get_object(self, queryset=None):
        character = super().get_object(queryset)
        prefetch_fragment_rows(character, self.kwargs["fragment_template"])
        return character

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["fragment_template"] = self.kwargs["fragment_template"]
        context["may_edit"] = self.object.may_edit(self.request.user)
        # As in the sidebars (``XhrSidebarView``).
        context["may_count"] = context["may_edit"] and not self.object.is_original
        if self.kwargs["fragment_template"] == "body_modifications":
            # Held body modifications stay visible without bodymod; adding needs it.
            from apps.characters.body_mod_sheet import body_panel

            context["body_modifications_addable"] = bool(
                self.object.extension_enabled.get("bodymod")
            )
            context["body"] = body_panel(self.object)
        if self.kwargs["fragment_template"] == "vehicles":
            from apps.characters.vehicle_sheet import vehicle_panels

            # Held vehicles stay visible without the extension; adding needs it.
            context["vehicles_addable"] = bool(
                self.object.extension_enabled.get("vehicles")
            )
            context["vehicles"] = vehicle_panels(self.object)
        return context

    def get_template_names(self):
        return ["characters/fragments/" + self.kwargs["fragment_template"] + ".html"]


class ChangeImageView(View):
    def post(self, request, *args, **kwargs):
        character = get_object_or_404(Character, id=kwargs["pk"])
        # The way back to the sheet names the character.
        if not character.may_view_sheet(request.user, request):
            raise PermissionDenied()
        if not character.may_edit(request.user):
            return HttpResponseRedirect(character.get_absolute_url())
        if not request.user.is_authenticated:  # anonymous users may not upload images
            return HttpResponseRedirect(character.get_absolute_url())
        form = CharacterImageForm(request.POST, instance=character, files=request.FILES)
        if form.is_valid():
            form.save()
        return HttpResponseRedirect(character.get_absolute_url())


class XhrCreateNoteView(CharacterEditView):
    def edit(self, request, character, **kwargs):
        character.characternote_set.create(
            is_private=request.POST.get("private", "off") == "on",
            subject=request.POST.get("subject", None),
            text=request.POST.get("text", None),
        )
        return HttpResponseRedirect(character.get_absolute_url())


class XhrUpdateNoteView(View):
    def post(self, request, *args, **kwargs):
        note = CharacterNote.objects.get(id=kwargs["note_pk"])

        if not note.may_edit(request.user):
            raise PermissionDenied()

        note.is_private = request.POST.get("private", "off") == "on"
        note.subject = request.POST.get("subject", None)
        note.text = request.POST.get("text", None)
        note.save()
        return HttpResponseRedirect(note.character.get_absolute_url())


class XhrDeleteNoteView(View):
    def post(self, request, *args, **kwargs):
        note = CharacterNote.objects.get(id=kwargs["note_pk"])
        character = note.character

        if not character.may_edit(request.user):
            raise PermissionDenied()

        note.delete()
        return HttpResponseRedirect(character.get_absolute_url())


class CharacterPDFView(CharacterSheetAccessMixin, DetailView):
    """The character sheet PDF of the rulebook project, filled with the character."""

    model = Character

    def get(self, request, *args, **kwargs):
        character = self.get_object()
        language_codes = [code for code, _name in settings.LANGUAGES]
        language = get_language()
        if language not in language_codes:
            language = settings.LANGUAGE_CODE
        pdf = render_character_sheet(character, language, request.user)
        if pdf is None:
            raise Http404("No character sheet PDF has been uploaded.")
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{character.slug}.pdf"'
        return response


class XhrEditCharacterDescriptionView(UpdateView):
    template_name = "characters/modals/edit_description.html"
    fields = ["description", "size", "weight", "date_of_birth"]
    model = Character

    def get_object(self, queryset=None):
        character = super().get_object(queryset)
        if not character.may_edit(self.request.user):
            raise PermissionDenied()
        return character

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        add_fallback_hints(form, self.request.user)
        return form


class XhrToggleFavoriteView(View):
    def post(self, request, *args, **kwargs):
        character = get_object_or_404(Character, pk=kwargs["pk"])
        if not character.may_edit(request.user):
            raise PermissionDenied

        character.is_favorite = not character.is_favorite
        character.save()

        return render(
            request,
            "shared/_favorite_button.html",
            {
                "url": reverse(
                    "characters:xhr_toggle_favorite", kwargs={"pk": character.pk}
                ),
                "is_favorite": character.is_favorite,
            },
        )


class XhrArchiveCharacterView(View):
    """The owner archives (``archive=1``) or unarchives (``archive=0``) their
    player character. The result shows in place (``view``): on the profile
    the card moves between the list and its "Archived" section, on the sheet
    the action flips; a toast says what happened."""

    def post(self, request, *args, **kwargs):
        character = get_object_or_404(Character, pk=kwargs["pk"])
        if not character.may_archive(request.user):
            raise PermissionDenied
        archived = request.POST.get("archive") == "1"
        character.set_archived(archived)
        if archived:
            message = gettext(
                "Archived. It no longer shows in your menu and on the start page. "
                "Your profile lists it under Archived."
            )
        else:
            message = gettext("No longer archived.")
        view = request.POST.get("view")
        if view == "profile":
            response = HttpResponse(render_own_profile_lists(request, ["pcs"]))
        elif view == "sheet":
            response = render(
                request, "characters/_archive_action.html", {"character": character}
            )
        else:
            response = HttpResponse(status=204)
        return archive_response(
            request, response, character, message, character.get_absolute_url()
        )


class XhrContactView(CharacterSheetAccessMixin, DetailView):
    model = Character
    template_name = "characters/modals/contacts.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form"] = ContactForm(character=self.object, user=self.request.user)
        return context

    def post(self, request, *args, **kwargs):
        character = self.get_object()
        if not character.may_edit(request.user):
            return JsonResponse({"status": "forbidden"})
        form = ContactForm(request.POST, character=character, user=request.user)
        if form.is_valid():
            form.save()
        return HttpResponseRedirect(character.get_absolute_url())

    def delete(self, request, *args, **kwargs):
        character = self.get_object()
        if not character.may_edit(request.user):
            return JsonResponse({"status": "forbidden"})
        get_object_or_404(
            character.contact_set, id=request.GET.get("contact_id")
        ).delete()
        return HttpResponseRedirect(character.get_absolute_url())
