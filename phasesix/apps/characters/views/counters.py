"""Character sheet counters: health, dice, stress, protection, money, rest and foes."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext
from django.views import View
from django.views.generic import TemplateView, UpdateView

from apps.armory.models import ProtectionType
from apps.campaigns.consumers import roll_and_send
from apps.characters.forms import CharacterFoeForm
from apps.characters.models import (
    CIVIC_SCORE_STEPS,
    Character,
    CharacterAttribute,
    CharacterFoe,
    CharacterRiotGearProtectionUsed,
    CharacterStatusEffect,
)
from apps.characters.utils import crit_successes
from apps.characters.views.base import OK, CharacterEditView
from apps.rules import protection
from apps.rules.models import StatusEffect


class XhrCharacterRestView(CharacterEditView, TemplateView):
    template_name = "characters/modals/rest.html"

    def get_context_data(self, **kwargs):
        character = get_object_or_404(Character, id=kwargs["pk"])
        # As the POST (CharacterEditView): only who may edit the character.
        if not character.may_edit(self.request.user):
            raise PermissionDenied()
        context = super().get_context_data(**kwargs)
        context["object"] = character
        return context

    def edit(self, request, character, **kwargs):
        """Roll the rest, then apply it to the locked row
        (``Character.change_counters``): only the fields a rest changes are
        written, from their current values."""
        # Before the dice are rolled.
        character.check_counters()
        minimum_roll = character.rest_minimum_roll

        def regained(roll):
            """The points a rest roll brings back: one per success, more for
            critical ones."""
            return sum(crit_successes(d) + 1 for d in roll if d >= minimum_roll)

        health_regained = regained(
            roll_and_send(
                character.id,
                f"{character.rest_wound_dice}d6",
                gettext("Rest wound roll"),
                gettext("Wound roll"),
                minimum_roll=minimum_roll,
                user=request.user,
            )
        )
        arcana_regained = None
        if "magic" in character.extension_enabled:
            arcana_regained = regained(
                roll_and_send(
                    character.id,
                    f"{character.rest_arcana_dice}d6",
                    gettext("Rest arcana roll"),
                    gettext("Arcana roll"),
                    minimum_roll=minimum_roll,
                    user=request.user,
                )
            )
        horror = "horror" in character.extension_enabled
        dread_unresolved = False
        if horror and character.is_consumed_by_dread:
            rest_stress_roll = roll_and_send(
                character.id,
                f"{character.rest_stress_dice}d6",
                gettext("Rest resolve dread"),
                gettext("Resolve dread roll"),
                minimum_roll=minimum_roll,
                user=request.user,
            )
            dread_unresolved = not any(d >= minimum_roll for d in rest_stress_roll)

        def rest(current):
            current.bonus_dice_used = 0
            current.destiny_dice_used = 0
            current.rerolls_used = 0
            if current.health < current.max_health:
                current.health = min(
                    current.max_health, current.health + health_regained
                )
            current.boost = 0
            if arcana_regained is not None:
                arcana = current.current_arcana
                if arcana < current.max_arcana:
                    arcana = min(current.max_arcana, arcana + arcana_regained)
                current.arcana = arcana
            if horror:
                if dread_unresolved:
                    current.base_stress += 1
                    current.quirks_gained += 1
                current.stress = current.calculated_base_stress

        character.change_counters(
            [
                "bonus_dice_used",
                "destiny_dice_used",
                "rerolls_used",
                "health",
                "boost",
                "arcana",
                "base_stress",
                "quirks_gained",
                "stress",
            ],
            rest,
        )
        return HttpResponseRedirect(character.get_absolute_url())


class XhrCharacterStatusEffectsChangeView(CharacterEditView):
    forbidden_response = {"status": "forbidden", "value": 0}

    def edit(self, request, character, **kwargs):
        status_effect = get_object_or_404(StatusEffect, id=kwargs["status_effect_pk"])
        obj, created = CharacterStatusEffect.objects.get_or_create(
            character=character, status_effect=status_effect
        )

        if kwargs["mode"] == "decrease":
            if obj.base_value > 0:
                obj.base_value -= 1
                obj.save()
            if obj.base_value <= 0:
                obj.delete()
        if kwargs["mode"] == "increase":
            obj.base_value += 1
            obj.save()

        return JsonResponse(OK)


class CharacterModifyAttributeView(View):
    def post(self, request, *args, **kwargs):
        character_attribute = CharacterAttribute.objects.get(
            id=kwargs["character_attribute_pk"]
        )
        if character_attribute.character.may_edit(request.user):
            if self.kwargs["mode"] == "bonus":
                character_attribute.modifier += 1
            elif self.kwargs["mode"] == "malus":
                character_attribute.modifier -= 1
            elif self.kwargs["mode"] == "set_zero":
                character_attribute.modifier = 0
            character_attribute.save()
        return JsonResponse({"status": "ok"})


class CharacterModifyStressView(CharacterEditView):
    forbidden_response = OK

    def edit(self, request, character, **kwargs):
        character.modify_stress(kwargs["kind"], kwargs["mode"])
        return JsonResponse(OK)


class CharacterModifyCivicScoreView(CharacterEditView):
    """Raise or lower the civic score (Sternlos) by one of ``CIVIC_SCORE_STEPS``;
    the shown value stays in 0..100. Only for characters with the extension
    project2070."""

    def edit(self, request, character, **kwargs):
        step = CIVIC_SCORE_STEPS.get(kwargs["step"])
        if step is None or not character.extension_enabled.get("project2070"):
            raise Http404()
        character.modify_civic_score(step)
        return JsonResponse({**OK, "value": character.civic_score})


class CharacterModifyDiceView(CharacterEditView):
    forbidden_response = OK

    def edit(self, request, character, **kwargs):
        character.modify_dice(kwargs["mode"])
        return JsonResponse(OK)


class CharacterSpendProtectionView(CharacterEditView):
    forbidden_response = OK

    def edit(self, request, character, **kwargs):
        character.check_counters()
        protection_type = ProtectionType.objects.get(id=kwargs["protection_type_pk"])
        qs = CharacterRiotGearProtectionUsed.objects.filter(
            character_riot_gear__riot_gear=kwargs["riot_gear_pk"],
            character_riot_gear__character=character,
            protection_type=protection_type,
        )
        if qs.exists():
            obj = qs.first()
            obj.value += 1
            obj.save()
        else:
            character_riot_gear = character.characterriotgear_set.filter(
                riot_gear=kwargs["riot_gear_pk"]
            ).first()
            CharacterRiotGearProtectionUsed.objects.create(
                character_riot_gear=character_riot_gear,
                protection_type=protection_type,
                value=1,
            )
        character.clear_aspect_modifiers_cache()
        return JsonResponse(OK)


class CharacterUnspendProtectionView(CharacterEditView):
    forbidden_response = OK

    def edit(self, request, character, **kwargs):
        character.check_counters()
        protection_type = ProtectionType.objects.get(id=kwargs["protection_type_pk"])
        obj = CharacterRiotGearProtectionUsed.objects.filter(
            character_riot_gear__riot_gear=kwargs["riot_gear_pk"],
            character_riot_gear__character=character,
            protection_type=protection_type,
        ).first()
        if obj is not None:
            if obj.value > 1:
                obj.value -= 1
                obj.save()
            else:
                obj.delete()
        character.clear_aspect_modifiers_cache()
        return JsonResponse(OK)


class CharacterRestoreAllProtectionView(CharacterEditView):
    forbidden_response = OK

    def edit(self, request, character, **kwargs):
        character.check_counters()
        CharacterRiotGearProtectionUsed.objects.filter(
            character_riot_gear__character=character
        ).delete()
        character.clear_aspect_modifiers_cache()
        return JsonResponse(OK)


class CharacterModifyHealthView(CharacterEditView):
    forbidden_response = OK

    def edit(self, request, character, **kwargs):
        character.modify_health(kwargs["mode"])
        return JsonResponse(OK)


class XhrCharacterModifyReputationView(CharacterEditView):
    """Award reputation with an optional reason, logged in the character's chronicle."""

    def edit(self, request, character, **kwargs):
        try:
            amount = int(request.POST.get("amount", 0))
        except ValueError:
            amount = 0
        if amount:
            character.award_reputation(
                amount,
                reason=request.POST.get("reason", "").strip()[:200],
                awarded_by=request.user,
            )
        return HttpResponseRedirect(
            reverse(
                "characters:xhr_sidebar",
                kwargs={"pk": character.pk, "sidebar_template": "reputation"},
            )
        )


# The largest quantity ``CharacterCurrency.quantity`` (an IntegerField) holds.
MAX_CURRENCY_QUANTITY = 2147483647


class XhrModifyCurrencyView(CharacterEditView):
    """Set the quantity of each unit of the character's currency map.

    Reads ``currency-unit-<id>`` for the map's own units and ignores every other
    field. An empty or missing field leaves that unit as it is. A value that is
    not a whole number from 0 to ``MAX_CURRENCY_QUANTITY`` changes nothing and
    renders the currency sidebar again (status 400) with ``error_message`` and
    the values as typed (``typed_quantities``, unit id -> text).
    """

    def edit(self, request, character, **kwargs):
        units = list(character.currency_map.currencymapunit_set.all())
        quantities = {}
        for unit in units:
            raw = request.POST.get(f"currency-unit-{unit.id}", "").strip()
            if not raw:
                continue
            try:
                quantity = int(raw)
            except ValueError:
                quantity = -1
            if not 0 <= quantity <= MAX_CURRENCY_QUANTITY:
                return self.invalid(
                    request,
                    character,
                    units,
                    gettext("%(unit)s: enter a whole number from 0 to %(max)s.")
                    % {"unit": unit.name, "max": MAX_CURRENCY_QUANTITY},
                )
            quantities[unit] = quantity
        with transaction.atomic():
            for unit, quantity in quantities.items():
                rows = character.charactercurrency_set.filter(currency_map_unit=unit)
                if not rows.update(quantity=quantity):
                    character.charactercurrency_set.create(
                        currency_map_unit=unit, quantity=quantity
                    )
        return HttpResponseRedirect(character.get_absolute_url())

    def invalid(self, request, character, units, error_message):
        typed = {
            unit.id: request.POST[f"currency-unit-{unit.id}"]
            for unit in units
            if f"currency-unit-{unit.id}" in request.POST
        }
        return render(
            request,
            "characters/sidebar/currency.html",
            {
                "object": character,
                "may_edit": True,
                "error_message": error_message,
                "typed_quantities": typed,
            },
            status=400,
        )


class CharacterModifyGraceView(CharacterEditView):
    forbidden_response = OK

    def edit(self, request, character, **kwargs):
        character.modify_grace(kwargs["mode"])
        return JsonResponse(OK)


class CharacterModifyAttitudeView(CharacterEditView):
    forbidden_response = OK

    def edit(self, request, character, **kwargs):
        character.modify_attitude(kwargs["mode"])
        return JsonResponse(OK)


class XhrEditFoeView(UpdateView):
    form_class = CharacterFoeForm
    template_name = "characters/modals/edit_foe.html"
    model = CharacterFoe

    def get_object(self, queryset=None):
        foe = super().get_object(queryset)
        if not foe.may_edit(self.request.user):
            raise PermissionDenied()
        return foe

    def get_success_url(self):
        return self.object.character.get_absolute_url()


class CharacterFoeModifyHealthView(View):
    """A wound, heal or boost click on a companion, for whoever may edit its
    character. The row is locked while it is read and changed, so the click
    counts from the current health, also when the table changed it at the
    same moment (``table.operations.write_pet_health``)."""

    def post(self, request, *args, **kwargs):
        with transaction.atomic():
            foe = get_object_or_404(
                CharacterFoe.objects.select_for_update(of=("self",)),
                id=kwargs["pk"],
            )
            if foe.may_edit(request.user):
                foe.modify_health(kwargs["mode"])
        return JsonResponse(OK)


class CharacterFoeProtectionView(View):
    """Spend one point of a companion's protection, restore one, or restore all
    (``action`` from the URL: ``spend``, ``restore``, ``restore-all``).

    For whoever may edit its character, as its health. The row is locked
    while its spent points (``CharacterFoe.protection_used``) are rewritten,
    so a health change or a second click at the same moment loses nothing.
    Spending more than the foe has, or restoring more than was spent, keeps
    the bound. 200 ``{"status", "protection": [{"protection_type", "value",
    "used", "available"}]}``; 400 ``{"error"}`` for a kind of protection the
    foe does not have.
    """

    def post(self, request, *args, **kwargs):
        with transaction.atomic():
            foe = get_object_or_404(
                CharacterFoe.objects.select_for_update(of=("self",)).select_related(
                    "character"
                ),
                id=kwargs["pk"],
            )
            if not foe.may_edit(request.user):
                raise PermissionDenied()
            try:
                rows = protection.change_companion(
                    foe, kwargs["action"], kwargs.get("protection_type_pk")
                )
            except ValueError:
                return JsonResponse(protection.refusal(), status=400)
        return JsonResponse(protection.answer(rows))
