"""Weapons, riot gear, items, body modifications and the object shop."""

from dataclasses import dataclass, field

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import (
    Http404,
    HttpResponseBadRequest,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.html import escape
from django.utils.http import urlencode
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import TemplateView

from apps.armory.models import AttackMode, WeaponModification
from apps.campaigns.consumers import roll_and_send
from apps.campaigns.models import Campaign
from apps.characters.card_list import CardListMixin
from apps.characters.character_objects import get_character_object_class
from apps.characters.models import Character, CharacterWeapon
from apps.characters.views.base import FORBIDDEN, OK, CharacterEditView, id_or_404
from apps.characters.wire_pilot import (
    can_wire_pilot,
    is_jacked_in,
    jack_in,
    jack_out_if_unplugged,
)
from apps.vehicles.rules import uses_fuel


class CharacterAttackView(View):
    def post(self, request, *args, **kwargs):
        character_weapon = CharacterWeapon.objects.get(id=kwargs["characterweapon_pk"])
        attack_mode = AttackMode.objects.get(id=kwargs["attack_mode_pk"])

        if not character_weapon.character.may_edit(request.user):
            raise PermissionDenied()
        if character_weapon.is_broken:
            # A broken weapon can neither attack nor parry (the parry is rolled
            # like an attack); the sheet offers no such roll.
            return HttpResponseBadRequest("The weapon is broken.")

        character_weapon.capacity_used += attack_mode.capacity_consumed
        character_weapon.save()
        roll_and_send(
            character_weapon.character.id,
            f"{character_weapon.value_for_attack_mode(attack_mode)}d6",
            header=character_weapon.weapon.name,
            description=f"{attack_mode.name} {character_weapon.roll_info_display}",
            minimum_roll=character_weapon.character.minimum_roll,
            user=request.user,
            can_crit=attack_mode.can_crit,
        )
        return HttpResponseRedirect(character_weapon.character.get_absolute_url())


class CharacterReloadView(View):
    def post(self, request, *args, **kwargs):
        character_weapon = CharacterWeapon.objects.get(id=kwargs["characterweapon_pk"])

        if not character_weapon.character.may_edit(request.user):
            return JsonResponse({"status": "forbidden"})

        character_weapon.capacity_used = 0
        character_weapon.save()

        return JsonResponse({"status": "ok"})


class XhrRemoveWeaponModificationView(CharacterEditView):
    """Take a modification off one of the character's weapons. The weapon
    sidebar's remove gets ``{"status": "ok"}``; the modifications modal posts
    ``return_to=modal`` and follows the redirect back to itself (WM2)."""

    forbidden_response = FORBIDDEN

    def edit(self, request, character, **kwargs):
        weapon = get_object_or_404(
            character.characterweapon_set, id=kwargs["weapon_pk"]
        )
        weapon_mod = get_object_or_404(
            WeaponModification, id=kwargs["weapon_modification_pk"]
        )
        weapon.modifications.remove(weapon_mod)
        if request.POST.get("return_to") == "modal":
            return HttpResponseRedirect(
                weapon_modification_modal_url(
                    character, weapon, changed=weapon_mod.pk, done="removed"
                )
            )
        return JsonResponse(OK)


class ConditionView(CharacterEditView):
    """Damage or repair a piece of the character's equipment by 10 points,
    within 0 to 100 like the MCP. Only 0 % has a rule effect: the piece is
    broken (``is_broken``) until a repair raises it again."""

    forbidden_response = FORBIDDEN
    related_name = None
    lookup_kwarg = None
    STEPS = {"damage": -10, "repair": 10}

    def edit(self, request, character, **kwargs):
        step = self.STEPS.get(kwargs["mode"])
        if step is None:
            raise Http404("No such change.")
        obj = get_object_or_404(
            getattr(character, self.related_name), id=kwargs[self.lookup_kwarg]
        )
        obj.condition = min(max(obj.condition + step, 0), 100)
        obj.save(update_fields=["condition"])
        return JsonResponse(OK)


class XhrWeaponConditionView(ConditionView):
    related_name = "characterweapon_set"
    lookup_kwarg = "weapon_pk"


class XhrRiotGearConditionView(ConditionView):
    related_name = "characterriotgear_set"
    lookup_kwarg = "riot_gear_pk"


class XhrToggleRiotGearEquippedView(CharacterEditView):
    forbidden_response = FORBIDDEN

    def edit(self, request, character, **kwargs):
        character_riot_gear = get_object_or_404(
            character.characterriotgear_set, id=kwargs["riot_gear_pk"]
        )
        character_riot_gear.is_equipped = not character_riot_gear.is_equipped
        character_riot_gear.save()
        # Only equipped riot gear brings its modifiers.
        character.clear_aspect_modifiers_cache()
        return JsonResponse(OK)


class XhrUpdateItemSortOrderView(CharacterEditView):
    forbidden_response = FORBIDDEN

    def edit(self, request, character, **kwargs):
        for pk, order in request.POST.items():
            character.characteritem_set.filter(id=pk).update(ordering=order)
        return JsonResponse(OK)


class XhrModifyItemView(CharacterEditView):
    def edit(self, request, character, **kwargs):
        item = get_object_or_404(character.characteritem_set, id=kwargs["item_pk"])

        if kwargs["mode"] == "remove":
            item.delete()
            return HttpResponseRedirect(character.get_absolute_url())

        if kwargs["mode"] == "increase_quantity":
            item.quantity += 1
        if kwargs["mode"] == "decrease_quantity":
            if item.quantity > 0:
                item.quantity -= 1
        if kwargs["mode"] == "add_charge":
            item.charges_used -= 1
        if kwargs["mode"] == "remove_charge":
            item.charges_used += 1

        item.save()
        if item.quantity <= 0:
            item.delete()
        return HttpResponseRedirect(character.get_absolute_url())


class XhrPutIntoView(CharacterEditView):
    def edit(self, request, character, **kwargs):
        item = get_object_or_404(character.characteritem_set, id=kwargs["item_pk"])

        container = None
        if kwargs.get("container_pk", None) is not None:
            container = get_object_or_404(
                character.characteritem_set, id=kwargs["container_pk"]
            )

        if not item.item.is_container:
            item.in_container = container
            item.save()
        return HttpResponseRedirect(character.get_absolute_url())


class XhrModifyBodyModificationView(CharacterEditView):
    forbidden_response = FORBIDDEN

    def edit(self, request, character, **kwargs):
        modification = get_object_or_404(
            character.characterbodymodification_set, id=kwargs["body_modification_pk"]
        )

        if kwargs["mode"] == "add_charge":
            modification.charges_used -= 1
        if kwargs["mode"] == "remove_charge":
            modification.charges_used += 1
        if kwargs["mode"] == "switch_active":
            if not modification.is_switchable:
                # The rulebook: passive modifications can't be switched off.
                return JsonResponse(
                    {"error": _("A passive body modification is always on.")},
                    status=409,
                )
            modification.is_active = not modification.is_active
        if kwargs["mode"] in modification.POWER_PRIORITY_MODES:
            modification.power_priority = modification.POWER_PRIORITY_MODES[
                kwargs["mode"]
            ]
        modification.save()
        character.clear_aspect_modifiers_cache()
        # A data jack switched off or out of power jacks its wire pilot out.
        jack_out_if_unplugged(character)

        return JsonResponse(OK)


@dataclass
class ModificationOption:
    """A modification the weapon can take: ``installed`` on it already, or
    ``replaces`` the installed ones of its type (a type with ``unique_equip``)."""

    modification: object
    installed: bool = False
    replaces: list = field(default_factory=list)

    @property
    def keywords(self):
        return list(self.modification.weaponmodificationkeyword_set.all())


@dataclass
class ModificationGroup:
    type: object
    options: list


def weapon_modification_groups(character, character_weapon):
    """The modifications of the character's extensions that fit the weapon's
    type, by modification type (types without one left out), each with its
    state on this weapon."""
    installed = list(character_weapon.modifications.all())
    modifications = (
        WeaponModification.objects.for_extensions(character.extensions)
        .filter(available_for_weapon_types=character_weapon.weapon.type_id)
        .select_related("type")
        .prefetch_related("weaponmodificationkeyword_set__keyword")
        .distinct()
    )
    groups = {}
    for modification in sorted(
        modifications, key=lambda m: (str(m.type).casefold(), str(m).casefold())
    ):
        option = ModificationOption(modification)
        option.installed = any(m.pk == modification.pk for m in installed)
        if modification.type.unique_equip and not option.installed:
            option.replaces = [
                m for m in installed if m.type_id == modification.type_id
            ]
        groups.setdefault(
            modification.type_id, ModificationGroup(modification.type, [])
        ).options.append(option)
    return list(groups.values())


def weapon_modification_modal_url(character, character_weapon, **params):
    """The modifications modal of ``character_weapon``; ``changed`` (a
    modification id) and ``done`` (added, replaced, removed) say what the
    last action did."""
    url = reverse("characters:xhr_add_weapon_modification", kwargs={"pk": character.pk})
    return f"{url}?{urlencode({'character_weapon_id': character_weapon.pk, **params})}"


def modifications_by_ids(value):
    """The modifications of a comma separated id list (``?changed=``,
    ``?replaced=``); what is no id is ignored."""
    ids = [part for part in (value or "").split(",") if part.isdigit()]
    return list(WeaponModification.objects.filter(pk__in=ids)) if ids else []


#: What the modal says after an action (``?done=``).
DONE_MESSAGES = {
    "added": _("%(modification)s installed."),
    "replaced": _("%(modification)s installed, replacing %(replaced)s."),
    "removed": _("%(modification)s removed."),
}


class XhrAddWeaponModificationView(CharacterEditView, TemplateView):
    """The weapon's "Modifications" modal (GET) and adding one (POST): the
    weapon with what is installed, then every modification that fits it, by
    type. Adding is free; the price is shown for the group to settle.

    Adding, replacing and removing (``XhrRemoveWeaponModificationView``) lead
    back here (WM2): the modal's fetch forms follow the redirect, so it stays
    open with the new state, the last change named and focused, and the sheet
    behind it reloads (``data-fetch-form-event-after``)."""

    template_name = "characters/modals/add_weapon_modification.html"

    def get_context_data(self, **kwargs):
        character = get_object_or_404(Character, id=kwargs["pk"])
        # As the POST (CharacterEditView): only who may edit the character.
        if not character.may_edit(self.request.user):
            raise PermissionDenied()
        character_weapon = get_object_or_404(
            character.characterweapon_set.select_related("weapon__type"),
            id=id_or_404(self.request.GET.get("character_weapon_id")),
        )
        context = super().get_context_data(**kwargs)
        context.update(self.modal_context(character, character_weapon))
        done = self.request.GET.get("done")
        changed = modifications_by_ids(self.request.GET.get("changed"))
        if changed and done in DONE_MESSAGES:
            replaced = modifications_by_ids(self.request.GET.get("replaced"))
            context["changed"] = changed[0]
            context["done"] = done
            context["done_message"] = DONE_MESSAGES[done] % {
                "modification": changed[0],
                "replaced": ", ".join(str(m) for m in replaced),
            }
        return context

    def modal_context(self, character, character_weapon):
        context = {"character": character}
        context["character_weapon"] = character_weapon
        context["installed"] = list(
            character_weapon.modifications.select_related("type").order_by(
                "type__id", "pk"
            )
        )
        context["groups"] = weapon_modification_groups(character, character_weapon)
        units = (
            character.currency_map.currencymapunit_set
            if character.currency_map_id
            else None
        )
        context["currency_unit"] = (
            (units.filter(is_common=True).first() or units.first()) if units else None
        )
        user = self.request.user
        context["show_admin_links"] = user.is_staff and user.has_perm(
            "armory.change_weaponmodification"
        )
        context["may_edit"] = character.may_edit(user)
        return context

    def edit(self, request, character, **kwargs):
        weapon_modification = get_object_or_404(
            WeaponModification, id=id_or_404(request.POST.get("weapon_modification_pk"))
        )
        character_weapon = get_object_or_404(
            character.characterweapon_set.select_related("weapon__type"),
            id=id_or_404(request.POST.get("character_weapon_pk")),
        )

        if (
            character_weapon.weapon.type
            not in weapon_modification.available_for_weapon_types.all()
        ):
            # Shown in the modal, which stays open (the fetch form's error path).
            context = self.modal_context(character, character_weapon)
            context["error_message"] = _(
                "%(modification)s does not fit %(weapon)s."
            ) % {"modification": weapon_modification, "weapon": character_weapon.weapon}
            return self.render_to_response(context, status=400)

        replaced = []
        with transaction.atomic():
            if weapon_modification.type.unique_equip:
                replaced = list(
                    character_weapon.modifications.filter(
                        type=weapon_modification.type
                    ).exclude(pk=weapon_modification.pk)
                )
                character_weapon.modifications.remove(*replaced)
            # add() is idempotent: a second click adds nothing.
            character_weapon.modifications.add(weapon_modification)
        params = {"changed": weapon_modification.pk, "done": "added"}
        if replaced:
            params.update(
                done="replaced", replaced=",".join(str(m.pk) for m in replaced)
            )
        return HttpResponseRedirect(
            weapon_modification_modal_url(character, character_weapon, **params)
        )


class XhrCharacterObjectsView(CardListMixin, TemplateView):
    template_name = "characters/modals/character_objects.html"
    card_list_add_button = True

    def __init__(self):
        super().__init__()
        self.character = None
        self.campaign = None
        self.character_object = None
        self.error_message = None

    def dispatch(self, request, *args, **kwargs):
        try:
            self.character = get_object_or_404(Character, id=kwargs["pk"])
        except KeyError:
            self.character = None

        # A character's campaign is always its own: another campaign's
        # ``campaign_pk`` would offer that campaign's homebrew and create
        # homebrew in it. Only the campaign homebrew page (no character)
        # names a campaign.
        if self.character is not None:
            self.campaign = self.character.pc_or_npc_campaign
        elif self.request.GET.get("campaign_pk", "") != "":
            self.campaign = get_object_or_404(
                Campaign, id=id_or_404(self.request.GET.get("campaign_pk"))
            )
        else:
            raise Http404()

        if self.character:
            if not self.character.may_edit(request.user):
                raise PermissionDenied()
        else:
            if not self.campaign.may_edit(request.user):
                raise PermissionDenied()

        character_object_class = get_character_object_class(self.kwargs["object_type"])
        self.character_object = character_object_class(
            self.request,
            self.character,
            campaign=self.campaign,
            omit_category_qs=request.GET.get("omit_category_list", "false") == "true",
        )
        # Body modifications only with the extension bodymod: no picker, no add.
        if not self.character_object.enabled:
            raise Http404("Not available for this character.")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["error_message"] = self.error_message
        return context

    def post(self, request, *args, **kwargs):
        if request.POST.get("action", "") == "create_homebrew":
            return self.create_homebrew()

        if self.character is None:
            raise Http404()
        object_id = request.POST.get("object_id")
        action = request.POST.get("action", "add")

        if self.character_object.is_owned(object_id):
            self.error_message = _("Already added.")
            return self.render_to_response(self.get_context_data(), status=400)

        if action == "buy" and self.character is not None:
            try:
                price = self.character_object.get_price(object_id)
            except Exception:
                price = 0
            try:
                # Refund the price when adding the object fails.
                with transaction.atomic():
                    if price and not self.character.subtract_currency(price):
                        raise ValueError(_("Not enough money."))
                    self.character_object.add(object_id)
            except ValueError as e:
                self.error_message = e.args[0] if e.args else _("Not possible.")
                return self.render_to_response(self.get_context_data(), status=400)
            return HttpResponseRedirect(self.character.get_absolute_url())

        try:
            with transaction.atomic():
                self.character_object.add(object_id)
        except ValueError:
            self.error_message = _("Not possible.")
            return self.render_to_response(self.get_context_data(), status=400)
        return HttpResponseRedirect(self.character.get_absolute_url())

    def delete(self, request, *args, **kwargs):
        self.character_object.remove(request.GET.get("object_id"))
        return JsonResponse({"status": "ok"})

    def create_homebrew(self):
        form = self.character_object.homebrew_form_class(
            self.request.POST,
            self.request.FILES,
            character=self.character,
            campaign=self.campaign,
            request=self.request,
        )
        if not form.is_valid():
            # Shown again with its errors, a formset's too; nothing is saved.
            self.character_object.homebrew_form = form
            return self.render_to_response(self.get_context_data(), status=400)
        with transaction.atomic():
            form.save()
        if self.character:
            return HttpResponseRedirect(self.character.get_absolute_url())
        return HttpResponseRedirect(self.campaign.get_absolute_url())


class XhrCharacterVehicleView(CharacterEditView):
    """Change a character's vehicle in play (the sheet's vehicle tab): its
    structure, current tempo, fuel gauge, the damage table's results, shields
    and protection pool (its name: ``XhrVehicleNameView``). ``mode`` names the change;
    ``value`` (POST, or the query string of an action trigger) carries the fuel
    level or the protection type. Every limit comes from the vehicle's
    effective values (``CharacterVehicle.values()``)."""

    forbidden_response = FORBIDDEN
    MAX_HITS = 6

    def edit(self, request, character, **kwargs):
        row = get_object_or_404(
            character.charactervehicle_set.select_related("vehicle"),
            id=kwargs["vehicle_pk"],
        )
        values = row.values()
        mode = kwargs["mode"]
        # A form's field, or the action trigger's query string (it posts no body).
        value = request.POST.get("value", request.GET.get("value", ""))
        # Each change writes only its own field, so it never overwrites another
        # one changed meanwhile (the tempo's steps are atomic UPDATEs).
        if mode in ("accelerate", "brake"):
            row.change_tempo(1 if mode == "accelerate" else -1)
            return JsonResponse(OK)
        if mode == "damage":
            row.structure_damage = min(row.structure_damage + 1, values.structure_max)
            changed = "structure_damage"
        elif mode == "repair":
            row.structure_damage = max(row.structure_damage - 1, 0)
            changed = "structure_damage"
        elif mode == "fuel":
            # Only a vehicle with an engine keeps a fuel gauge.
            if not uses_fuel(row.vehicle):
                raise Http404("No fuel gauge.")
            level = id_or_404(value)
            if level not in dict(row.FUEL_CHOICES):
                raise Http404("No such fuel level.")
            row.fuel = level
            changed = "fuel"
        elif mode in ("engine_hit", "steering_hit"):
            field = mode.replace("_hit", "_hits")
            setattr(row, field, min(getattr(row, field) + 1, self.MAX_HITS))
            changed = field
        elif mode in ("engine_repair", "steering_repair"):
            field = mode.replace("_repair", "_hits")
            setattr(row, field, max(getattr(row, field) - 1, 0))
            changed = field
        elif mode == "burning":
            row.is_burning = not row.is_burning
            changed = "is_burning"
        elif mode == "jacked_in":
            # Kabelpilot: jack in (and out of any other vehicle), or out again.
            # Jacking in needs a working data jack (apps.characters.wire_pilot).
            if is_jacked_in(row):
                row.jacked_in = False
                changed = "jacked_in"
            elif can_wire_pilot(character):
                jack_in(row)
                return JsonResponse(OK)
            else:
                raise Http404("No working data jack.")
        elif mode == "spend_shield":
            row.shields_used = min(row.shields_used + 1, values.shields_max)
            changed = "shields_used"
        elif mode == "restore_shield":
            row.shields_used = max(row.shields_used - 1, 0)
            changed = "shields_used"
        elif mode in ("spend_protection", "restore_protection"):
            pool = {ptype.pk: total for ptype, total in values.protection.items()}
            protection_type = id_or_404(value)
            if protection_type not in pool:
                raise Http404("The vehicle has no protection of this type.")
            spent, _created = row.charactervehicleprotectionused_set.get_or_create(
                protection_type_id=protection_type
            )
            step = 1 if mode == "spend_protection" else -1
            spent.value = min(max(spent.value + step, 0), pool[protection_type])
            spent.save()
            return JsonResponse(OK)
        elif mode == "recover":
            row.recover_after_fight()
            return JsonResponse(OK)
        else:
            raise Http404("No such change.")
        row.save(update_fields=[changed])
        return JsonResponse(OK)


class XhrVehicleNameView(CharacterEditView):
    """A character's own name for a vehicle, edited where it is shown: the
    vehicle's name on its plate is an inline editor
    (``modals_sidebars/js/inline_edit.js``), which posts ``field=name`` and
    ``value``. An empty value goes back to the catalog name. Others than
    editors get a 403."""

    def edit(self, request, character, **kwargs):
        row = get_object_or_404(
            character.charactervehicle_set.select_related("vehicle"),
            id=kwargs["vehicle_pk"],
        )
        field = request.POST.get("field", "")
        if field != "name":
            return JsonResponse(
                {"error": str(_("Unknown field: %(field)s") % {"field": field})},
                status=400,
            )
        row.name = request.POST.get("value", "").strip()[:100]
        row.save(update_fields=["name"])
        return JsonResponse({"value": row.name, "html": escape(row.display_name)})


class XhrVehicleSlotView(TemplateView):
    """A mount of a character's vehicle (the vehicle tab's slot): GET shows what
    is installed and the machinery that fits (characters/modals/vehicle_slot.html);
    POST ``action`` installs ``machinery`` (``buy`` pays its price like gear),
    removes it, or toggles ``operational`` (the damage table's "a mount fails").
    Only editors; installing and removing need the extension vehicles, as adding
    a vehicle does."""

    template_name = "characters/modals/vehicle_slot.html"

    def dispatch(self, request, *args, **kwargs):
        self.character = get_object_or_404(Character, id=kwargs["pk"])
        if not self.character.may_edit(request.user):
            raise PermissionDenied()
        self.row = get_object_or_404(
            self.character.charactervehicle_set.select_related("vehicle"),
            id=kwargs["vehicle_pk"],
        )
        self.mount = get_object_or_404(
            self.row.vehicle.vehiclemount_set, id=kwargs["mount_pk"]
        )
        self.installed = (
            self.row.charactervehiclemachinery_set.select_related("machinery__weapon")
            .filter(mount=self.mount)
            .first()
        )
        self.may_change = bool(self.character.extension_enabled.get("vehicles"))
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from apps.characters.vehicle_sheet import fitting_machinery

        context = super().get_context_data(**kwargs)
        context.update(
            {
                "object": self.character,
                "row": self.row,
                "mount": self.mount,
                "installed": self.installed,
                "may_change": self.may_change,
                # What is installed already is listed above, not again.
                "choices": fitting_machinery(
                    self.character, self.request.user, self.mount
                ).exclude(pk=getattr(self.installed, "machinery_id", None))
                if self.may_change
                else [],
                "currency_unit": self.currency_unit(),
            }
        )
        return context

    def currency_unit(self):
        from apps.armory.models import CurrencyMapUnit

        try:
            return self.character.common_currency_unit
        except CurrencyMapUnit.DoesNotExist:
            return None

    def post(self, request, *args, **kwargs):
        from apps.characters.vehicle_sheet import fitting_machinery

        action = request.GET.get("action", request.POST.get("action", ""))
        if action == "operational":
            if self.installed is None:
                raise Http404("Nothing is installed here.")
            self.installed.is_operational = not self.installed.is_operational
            self.installed.save(update_fields=["is_operational"])
            return JsonResponse(OK)
        if not self.may_change:
            raise Http404("Not available for this character.")
        if action == "remove":
            if self.installed is not None:
                self.installed.delete()
            return JsonResponse(OK)
        if action != "install":
            raise Http404("No such action.")
        value = request.GET.get("machinery", request.POST.get("machinery", ""))
        machinery = get_object_or_404(
            fitting_machinery(self.character, request.user, self.mount),
            pk=id_or_404(value),
        )
        buy = request.GET.get("buy", request.POST.get("buy", "")) == "1"
        with transaction.atomic():
            if (
                buy
                and machinery.price
                and not self.character.subtract_currency(machinery.price)
            ):
                return JsonResponse(
                    {"status": "error", "message": str(_("Not enough money."))},
                    status=400,
                )
            self.row.install(self.mount, machinery)
        return JsonResponse(OK)
