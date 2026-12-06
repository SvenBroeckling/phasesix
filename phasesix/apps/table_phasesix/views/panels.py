"""The sheets the table frames (page config ``host.sheets``): a character's compact sheet,
a foe token's GM panel, a pet's and a vehicle's panel, and what their buttons post.

The table opens them in its fly-in (Taflor SPEC §7.14). The character sheet is keyed by the
character, the others by their token: a foe token keeps its own health and spent protection
(``data.health``, ``data.protection_used``), which the GM's panel writes as the server
through ``api.update_object`` (the data-key policies of ``providers.tokens``). A pet's
health and protection are its ``CharacterFoe``'s; its tokens follow through the token sync
(``signals``). The rolls go through the campaign's dice (``campaigns.consumers.send_roll``,
then ``rolls.broadcast_roll``): the roll buttons over the campaign socket, a pet's rolls from
the server. No panel picks a dice skin: the roller's own preferences show on the tray.

Every page answers ``X-Frame-Options: SAMEORIGIN``: the table frames it from its own origin
(``host.sheets.origins`` is empty).
"""

import math
from dataclasses import dataclass

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Prefetch, Q, prefetch_related_objects
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.generic import TemplateView, View
from taflor_server import api
from taflor_server.host import ROLE_GM

from apps.campaigns.consumers import send_roll
from apps.campaigns.ws_rooms import room_url
from apps.characters.models import Character, CharacterFoe
from apps.characters.views import CharacterDetailView
from apps.rules import protection
from apps.rules.models import FoeAction, FoeProtection
from apps.table_phasesix import bridge
from apps.table_phasesix.host import scope_role
from apps.table_phasesix.providers import tokens as sources

# -- who opens what ----------------------------------------------------------------------


def is_gm(user, scope):
    return scope_role(scope, user) == ROLE_GM


def may_open_character_panel(user, character):
    """The character's editors (``Character.may_edit``): its player, the GM of its campaign
    (a player character's or an NPC's) and a master plot's staff for the plot's NPCs. Never
    an anonymous visitor, though the sheet of a character without owner is everyone's."""
    return user.is_authenticated and character.may_edit(user)


@dataclass(frozen=True)
class SheetToken:
    """A token the table opened a panel for, with its table's scope and its record."""

    token: object
    scope: bridge.Scope
    record: object

    @property
    def campaign(self):
        return self.scope.campaign


def sheet_token(pk, kind, lock=False):
    """The token ``pk`` of a PhaseSix record of ``kind`` (``foe``, ``pet``, ``vehicle``)
    with its record, or 404: an unknown token, another kind, a record that is gone. A pet
    counts only while its character plays in the table's campaign (``sources.pets``).
    ``lock`` takes the table's lock and the token's row (in a transaction): the order
    ``api.update_object`` takes them in."""
    TableObject = bridge.object_model()
    tokens = bridge.tokens_of_kind(kind).filter(kind=api.KIND_TOKEN)
    if lock:
        table_id = tokens.filter(pk=pk).values_list("table_id", flat=True).first()
        if table_id is None:
            raise Http404
        api.table_lock(bridge.table_model()(pk=table_id))
        tokens = tokens.select_for_update(of=("self",))
    token = tokens.select_related("table").filter(pk=pk).first()
    if token is None:
        raise Http404
    scope = bridge.scope_of(token.table)
    ref = api.source_of(token)
    if kind == sources.REF_PET:
        record = (
            sources.pets(scope)
            .select_related("character", "foe__type")
            .filter(pk=sources.number(ref.id))
            .first()
        )
    elif kind == sources.REF_VEHICLE:
        record = (
            sources.vehicles(scope)
            .select_related("character", "vehicle__type")
            .filter(pk=sources.number(ref.id))
            .first()
        )
    else:
        record = bridge.record_of(ref)
    if record is None or not isinstance(token, TableObject):
        raise Http404
    return SheetToken(token, scope, record)


def foe_token_for_gm(user, pk, lock=False):
    """The foe token ``pk`` if ``user`` is its table's GM: 404 without such a token,
    403 for anyone else."""
    found = sheet_token(pk, sources.REF_FOE, lock=lock)
    if not is_gm(user, found.scope):
        raise PermissionDenied
    return found


def owned_token(user, pk, kind):
    """A pet's or vehicle's token for its table's GM, or for its character's player while
    the token is not hidden from the players."""
    found = sheet_token(pk, kind)
    if not user.is_authenticated:
        raise PermissionDenied
    owner = found.record.character.created_by_id
    if is_gm(user, found.scope) or (
        owner == user.pk and not found.token.hidden_from_players
    ):
        return found
    raise PermissionDenied


def pet_token_or_refusal(request, pk):
    """``(found, None)`` for a pet POST, or ``(None, response)``: a JSON refusal the table
    shows as a notice (``panel_embed.js``), for instance once the pet's token was hidden
    while its panel stayed open."""
    try:
        return owned_token(request.user, pk, sources.REF_PET), None
    except PermissionDenied:
        status = 403
    except Http404:
        status = 404
    message = _("This companion can't be used here any more.")
    return None, JsonResponse({"error": message}, status=status)


# -- what the health card shows ----------------------------------------------------------


def token_health(token, foe):
    """The foe token's ``data.health`` as ``(value, max)``; the foe's health where unset
    or junk."""
    data = token.data if isinstance(token.data, dict) else {}
    health = data.get("health")
    health = health if isinstance(health, dict) else {}
    maximum = health.get("max")
    if not isinstance(maximum, int) or isinstance(maximum, bool):
        maximum = foe.health
    value = health.get("value")
    if not isinstance(value, int) or isinstance(value, bool):
        value = maximum
    return value, maximum


def token_protection_used(token):
    data = token.data if isinstance(token.data, dict) else {}
    return data.get("protection_used")


def prefetch_panel_foe(foe):
    """Load what a panel shows of ``foe`` beyond its own row in one query each: its
    features (``rules/_foe_features.html``) and its protection with the kinds
    (``rules_extras.foe_protection``), so the templates query neither again."""
    prefetch_related_objects(
        [foe],
        "foefeature_set",
        Prefetch(
            "foeprotection_set",
            FoeProtection.objects.select_related("protection_type"),
        ),
    )


def panel_protection_rows(foe, used):
    """The ``protection_rows`` of a panel (``rules/_foe_protection.html``): ``foe``'s
    prefetched protection (``prefetch_panel_foe``) with the points ``used`` spent, junk
    counting as nothing spent."""
    return protection.states(foe.foeprotection_set.all(), used)


#: Up to this maximum the panels' health gauge has one notch per point.
GAUGE_NOTCHES_PER_POINT_UP_TO = 30
#: Above it, this many notches share the maximum.
GAUGE_NOTCHES = 25


def health_gauge(value, maximum):
    """How hurt a foe or pet is, for the health card of the panels.

    ``level`` is the colour step of a token's health bar (above half ``high``, above a
    quarter ``mid``, else ``low``) plus ``out`` at 0; ``state`` says it in words;
    ``notches`` is one bool per notch of the gauge, true while filled: one notch per point
    up to 30, else 25 notches that each stand for a share and fill as soon as any of it is
    left.
    """
    ratio = value / maximum if maximum > 0 else 0
    if value <= 0:
        level, state = "out", _("Down")
    elif value >= maximum:
        level, state = "high", _("Unhurt")
    elif ratio > 0.5:
        level, state = "high", _("Wounded")
    elif ratio > 0.25:
        level, state = "mid", _("Badly wounded")
    else:
        level, state = "low", _("Nearly dead")
    count = (
        max(maximum, 0) if maximum <= GAUGE_NOTCHES_PER_POINT_UP_TO else GAUGE_NOTCHES
    )
    filled = min(math.ceil(ratio * count), count) if value > 0 else 0
    return {
        "level": level,
        "state": state,
        "notches": [index < filled for index in range(count)],
    }


# -- the pages -----------------------------------------------------------------------------


@method_decorator(xframe_options_sameorigin, name="dispatch")
class CharacterPanelView(CharacterDetailView):
    """A compact character sheet the table frames (``host.sheets.character``).

    It reuses the sheet's fragments, roll buttons and edit controls; rolls go through the
    character's campaign socket like on the normal sheet.
    """

    template_name = "table_phasesix/panels/character_panel.html"
    queryset = Character.objects.select_related("campaign", "plot__campaign")

    def get_object(self, queryset=None):
        character = super().get_object(queryset)
        if not may_open_character_panel(self.request.user, character):
            raise PermissionDenied
        return character

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["room_url"] = room_url(self.request, self.object.ws_room_name)
        # The table and the campaign page show the rolls themselves; a host without a
        # campaign socket (the curators desk) asks the panel to.
        context["show_roll_toasts"] = self.request.GET.get("toasts") == "1"
        return context


@method_decorator(xframe_options_sameorigin, name="dispatch")
class FoePanelView(TemplateView):
    """The GM's panel of a foe token: its health with Damage and Heal, its protection,
    attribute, initiative and action rolls that land on the token, and its rules."""

    template_name = "table_phasesix/panels/foe_panel.html"

    def dispatch(self, request, *args, **kwargs):
        self.found = foe_token_for_gm(request.user, kwargs["pk"])
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        token, foe, campaign = self.found.token, self.found.record, self.found.campaign
        prefetch_panel_foe(foe)
        health, max_health = token_health(token, foe)
        context.update(
            token=token,
            foe=foe,
            campaign=campaign,
            health=health,
            max_health=max_health,
            gauge=health_gauge(health, max_health),
            actions=foe.foeaction_set.all(),
            protection_rows=panel_protection_rows(foe, token_protection_used(token)),
            resistances=list(foe.resistances.all()),
            weaknesses=list(foe.weaknesses.all()),
            # A master plot's table has no campaign to roll through.
            room_url=room_url(self.request, campaign.ws_room_name)
            if campaign
            else None,
        )
        return context


@method_decorator(xframe_options_sameorigin, name="dispatch")
class PetPanelView(TemplateView):
    """A pet's panel, for its owner and the GM: its health and protection are the pet's
    own (``CharacterFoe``), its rolls are made by the server (``PetRollView``)."""

    template_name = "table_phasesix/panels/pet_panel.html"

    def dispatch(self, request, *args, **kwargs):
        self.found = owned_token(request.user, kwargs["pk"], sources.REF_PET)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        pet = self.found.record
        prefetch_panel_foe(pet.foe)
        context.update(
            token=self.found.token,
            pet=pet,
            foe=pet.foe,
            gauge=health_gauge(pet.health, pet.max_health),
            actions=pet.foe.foeaction_set.all(),
            protection_rows=panel_protection_rows(pet.foe, pet.protection_used),
            resistances=list(pet.foe.resistances.all()),
            weaknesses=list(pet.foe.weaknesses.all()),
            room_url=room_url(self.request, pet.character.ws_room_name),
        )
        return context


@dataclass(frozen=True)
class Driver:
    """A character who may drive a vehicle token's Fahren roll: their Driving plus the
    vehicle's handling."""

    character: object
    dice: int


def vehicle_drivers(found, user, handling, owner_bonus=0):
    """The characters at the token's table the user may roll for (the GM all, a player
    their own) who roll in the vehicle character's room: the campaign's player characters
    and the characters with a token on the table, the vehicle's owner first, each with
    Driving + ``handling`` dice (at least 1). The owner adds ``owner_bonus``: one die as
    the vehicle's wire pilot, jacked in (``apps.characters.wire_pilot``)."""
    from apps.characters.models import CharacterSkill

    owner = found.record.character
    on_table = bridge.sourced_pks(sources.REF_CHARACTER, tables=[found.token.table_id])
    at_table = Character.objects.filter(
        Q(pk__in=sources.player_characters(found.scope).values("pk"))
        | Q(pk__in=on_table)
        | Q(pk=owner.pk)
    ).select_related("campaign", "plot__campaign", "created_by")
    # A roll goes out on the vehicle character's socket room, which takes only
    # characters of the same room (the campaign's; on a master plot's table each NPC has
    # its own): others would be dropped there.
    room = owner.ws_room_name
    characters = sorted(
        (
            character
            for character in at_table
            if character.may_edit(user) and character.ws_room_name == room
        ),
        key=lambda character: (character.pk != owner.pk, character.name.casefold()),
    )
    driving = {
        row.character_id: row.value
        for row in CharacterSkill.objects.with_skill().filter(
            character__in=[character.pk for character in characters],
            skill__name_en="Driving",
        )
    }
    # At least one die: "0d6" is no roll.
    return [
        Driver(
            character,
            max(driving.get(character.pk, 0) + handling, 1)
            + (owner_bonus if character.pk == owner.pk else 0),
        )
        for character in characters
    ]


@method_decorator(xframe_options_sameorigin, name="dispatch")
class VehiclePanelView(TemplateView):
    """A vehicle token's panel: the sheet's vehicle panel (VH3a,
    ``characters/fragments/_vehicle_panel.html``) of the token's ``CharacterVehicle``, with
    its controls for the vehicle's editors (the character's player and the GM) and its
    rolls into the tables' dice log (the character's campaign socket). Fahren names its
    driver: one of the table's characters the user may roll for, or a free number of dice.
    ``?fragment=1`` answers the panel alone, which the page reloads after a change
    (``refresh-character-vehicles``)."""

    def get_template_names(self):
        if self.request.GET.get("fragment") == "1":
            return ["table_phasesix/panels/_vehicle_panel_body.html"]
        return ["table_phasesix/panels/vehicle_panel.html"]

    def dispatch(self, request, *args, **kwargs):
        self.found = owned_token(request.user, kwargs["pk"], sources.REF_VEHICLE)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from apps.characters.vehicle_sheet import vehicle_panels

        context = super().get_context_data(**kwargs)
        vehicle = self.found.record
        character = vehicle.character
        panel = next(
            panel for panel in vehicle_panels(character) if panel.row.pk == vehicle.pk
        )
        # Fahren comes with its driver (``vehicle_drivers``) instead of the owner's own
        # Driving.
        drive = next((roll for roll in panel.rolls if roll.key == "drive"), None)
        panel.rolls = [roll for roll in panel.rolls if roll.key != "drive"]
        drivers = vehicle_drivers(
            self.found,
            self.request.user,
            panel.values.handling,
            owner_bonus=1 if panel.jacked_in else 0,
        )
        context.update(
            token=self.found.token,
            object=character,
            panel=panel,
            drive=drive,
            drivers=drivers,
            free_dice=drivers[0].dice if drivers else max(panel.values.handling, 1),
            may_edit=character.may_edit(self.request.user),
            # Adding and removing vehicles stays on the sheet.
            vehicles_addable=False,
            room_url=room_url(self.request, character.ws_room_name),
        )
        return context


# -- what the buttons post ---------------------------------------------------------------

#: A pet's attributes it can test from its panel, by ``PetRollView`` mode.
PET_ATTRIBUTES = {
    "strength": gettext_lazy("Strength"),
    "dexterity": gettext_lazy("Dexterity"),
    "mind": gettext_lazy("Mind"),
}


def store_pet_initiative(token, total):
    """Store a pet's initiative roll in its table's combat if the token whose panel
    rolled is a combatant there, as the old table did. Outside a combat, and for a token
    the combat doesn't hold, the roll stays a roll (``api.set_initiative`` refuses with
    ``combat.inactive`` or ``payload.invalid``). Returns whether it was stored."""
    try:
        # TODO(SW-host) G28-keep: a second roll overwrites the stored initiative, so a
        # player could roll again for a better one. The old table kept the first.
        # With Taflor 0.7.1, pass keep_existing=True here (it returns whether it set).
        stored = api.set_initiative(token.table, token.pk, total)
    except api.ProtocolError:
        return False
    return stored is not False


class PetRollView(View):
    """Roll a pet's foe action, attribute or initiative from its panel; the server picks
    the dice, the client sends none.

    The roll is its owner's character's, for the pet (``send_roll`` with
    ``character_foe_id``): it shows on every table of the campaign and lands on the token
    whose panel rolled. An initiative roll also goes into the combat if that token is a
    combatant (``store_pet_initiative``).
    ``{"status": "ok"|"manual", "roll_id"}``; ``manual`` when the campaign rolls real dice.
    """

    http_method_names = ["post"]

    def post(self, request, pk, mode, action_pk=None):
        found, refusal = pet_token_or_refusal(request, pk)
        if refusal:
            return refusal
        pet = found.record
        if mode == "action" and action_pk is not None:
            action = get_object_or_404(FoeAction, pk=action_pk, foe_id=pet.foe_id)
            dice = action.skill
            header, description = f"{pet}: {action.name}", action.effect
        elif mode in PET_ATTRIBUTES and action_pk is None:
            attribute = str(PET_ATTRIBUTES[mode])
            dice = getattr(pet.foe, mode)
            header = f"{pet}: {attribute}"
            description = _("Attribute test (*%(attribute)s*d6)") % {
                "attribute": attribute
            }
        elif mode == "initiative" and action_pk is None:
            dice = pet.foe.dexterity
            header = f"{pet}: {_('Initiative')}"
            description = _("Initiative (*Dexterity*d6)")
        else:
            raise Http404
        roll = send_roll(
            pet.character_id,
            f"{max(dice, 1)}d6",
            header,
            description,
            user=request.user,
            character_foe_id=pet.pk,
            # The dice land on the token whose panel rolled.
            token_id=str(found.token.pk),
        )
        if mode == "initiative" and roll is not None:
            store_pet_initiative(found.token, roll.get_sum())
        return JsonResponse(
            {"status": "ok" if roll else "manual", "roll_id": roll.pk if roll else None}
        )


class PetHealthView(View):
    """Wound or heal a pet by one point: its ``CharacterFoe``'s health, which its tokens
    follow."""

    http_method_names = ["post"]

    def post(self, request, pk, mode):
        if mode not in ("wound", "heal"):
            raise Http404
        found, refusal = pet_token_or_refusal(request, pk)
        if refusal:
            return refusal
        with transaction.atomic():
            pet = get_object_or_404(
                CharacterFoe.objects.select_for_update(), pk=found.record.pk
            )
            pet.modify_health(mode)
        return JsonResponse(
            {"status": "ok", "health": pet.health, "max": pet.max_health}
        )


class TokenHealthView(View):
    """The GM wounds or heals a foe token by one point, between 0 and its maximum.

    The token's ``data.health`` is the foe token's own health, written through
    ``api.update_object``, which tells the table. Unchanged, nothing is written.
    """

    http_method_names = ["post"]
    MODES = {"wound": -1, "heal": 1}

    def post(self, request, pk, mode):
        step = self.MODES.get(mode)
        if step is None:
            raise Http404
        with transaction.atomic():
            found = foe_token_for_gm(request.user, pk, lock=True)
            token = found.token
            value, maximum = token_health(token, found.record)
            health = min(max(value + step, 0), max(maximum, value))
            new = {"value": health, "max": maximum}
            data = token.data if isinstance(token.data, dict) else {}
            if data.get("health") != new:
                api.update_object(
                    token.table, token.pk, {"data": {"health": new}}, by=request.user.pk
                )
        return JsonResponse({"status": "ok", "health": health, "max": maximum})


def protection_refusal():
    return JsonResponse(protection.refusal(), status=400)


class TokenProtectionView(View):
    """The GM spends one point of a foe token's protection, restores one, or restores all
    (``action`` from the URL: spend, restore, restore-all).

    The token's ``data.protection_used`` is the token's own spent protection
    (``rules.protection``), bounded by the foe's ``FoeProtection`` rows; junk in it counts
    as nothing spent. Only the server writes it (``providers.tokens.POLICIES``), here
    through ``api.update_object``, and only the GM sees it, so the players hear of no
    change. 200 ``{"status", "protection": [{"protection_type", "value", "used",
    "available"}]}``; 400 ``{"error"}`` for a kind the foe lacks.
    """

    http_method_names = ["post"]

    def post(self, request, pk, action, protection_type_pk=None):
        if action not in protection.ACTIONS:
            raise Http404
        with transaction.atomic():
            found = foe_token_for_gm(request.user, pk, lock=True)
            token = found.token
            protections = list(
                found.record.foeprotection_set.select_related("protection_type")
            )
            stored = token_protection_used(token)
            try:
                used = protection.change(
                    action, protections, stored, protection_type_pk
                )
            except ValueError:
                return protection_refusal()
            if (stored if stored is not None else {}) != used:
                # ``data`` merges by its top-level keys: the mapping is replaced whole.
                api.update_object(
                    token.table,
                    token.pk,
                    {"data": {"protection_used": used}},
                    by=request.user.pk,
                )
        return JsonResponse(protection.answer(protection.states(protections, used)))


class PetProtectionView(View):
    """Spend, restore or restore all of a pet's protection from its token (``action`` as
    for ``TokenProtectionView``), for its owner or the GM.

    A pet's spent protection is its ``CharacterFoe``'s, not the token's: the pet's row is
    locked and changed, and its tokens follow (the token sync). Answers like
    ``TokenProtectionView``, or with the refusal of ``pet_token_or_refusal``.
    """

    http_method_names = ["post"]

    def post(self, request, pk, action, protection_type_pk=None):
        if action not in protection.ACTIONS:
            raise Http404
        found, refusal = pet_token_or_refusal(request, pk)
        if refusal:
            return refusal
        with transaction.atomic():
            pet = get_object_or_404(
                CharacterFoe.objects.select_for_update(), pk=found.record.pk
            )
            try:
                rows = protection.change_companion(pet, action, protection_type_pk)
            except ValueError:
                return protection_refusal()
        return JsonResponse(protection.answer(rows))
