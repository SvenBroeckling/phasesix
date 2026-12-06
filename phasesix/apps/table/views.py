import json
import logging
import math
import posixpath
import uuid
from dataclasses import dataclass
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Prefetch, Q, prefetch_related_objects
from django.http import Http404, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, resolve_url
from django.urls import NoReverseMatch, reverse
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, pgettext
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.generic import TemplateView, View

from apps.campaigns.models import Campaign
from apps.campaigns.ws_rooms import room_url
from apps.characters.models import Character, CharacterFoe
from apps.characters.views import CharacterDetailView
from apps.plots.models import Plot, PlotElementFoe
from apps.rules import protection
from apps.rules.models import FoeAction, FoeProtection
from apps.table import (
    combat,
    dice,
    operations,
    plot_items,
    preferences,
    props,
    protocol,
    sources,
    table_settings,
    world_items,
)
from apps.table.brand import table_brand
from apps.table.defaults import seed_default_table
from apps.table.forms import TableForm
from apps.table.labels import table_labels
from apps.table.models import Table, TableObject, plot_item_shape
from apps.table.sources import (
    showcase_image_url,
    token_image_url,
    token_portrait_url,
    token_sources,
    world_foe_listing,
)
from apps.table.uploads import (
    UploadError,
    prepare_image,
    remove_files_on_error,
    save_file,
)
from phasesix.utils import websocket_url

logger = logging.getLogger(__name__)


def get_campaign(slug):
    campaign = Campaign.objects.filter(slug=slug).order_by("pk").first()
    if campaign is None:
        raise Http404
    return campaign


def newest_table(campaign):
    """The campaign's most recently modified table, or None."""
    return campaign.table_set.newest()


class TableListView(TemplateView):
    template_name = "table/table_list.html"

    def dispatch(self, request, *args, **kwargs):
        self.campaign = get_campaign(kwargs["campaign_slug"])
        user = request.user
        self.is_gm = user.is_authenticated and self.campaign.may_edit(user)
        # Viewers of a world viewable campaign see its tables too.
        if not self.campaign.may_view(user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["campaign"] = self.campaign
        context["tables"] = self.campaign.table_set.all()
        context["is_gm"] = self.is_gm
        if self.is_gm:
            context.setdefault("form", TableForm())
        return context


class TableCreateView(TableListView):
    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        if not self.is_gm:
            raise PermissionDenied
        form = TableForm(request.POST)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form), status=400)
        table = operations.create_campaign_table(
            self.campaign, request.user, form.cleaned_data["name"]
        )
        return redirect(table)


class TableOpenView(View):
    """Open the campaign's newest table, creating the first one if there is none.

    The "Open campaign table" button posts here, for the GM and the players.
    Viewers of a world viewable campaign open its newest table but never create
    one; without a table they land on the (empty) table list.
    """

    http_method_names = ["post"]

    def post(self, request, campaign_slug):
        campaign = get_campaign(campaign_slug)
        user = request.user
        if not campaign.is_participant(user):
            if not campaign.may_view(user):
                raise PermissionDenied
            table = newest_table(campaign)
            if table is None:
                return redirect("table:list", campaign_slug=campaign.slug)
            return redirect(table)
        with remove_files_on_error(), transaction.atomic():
            # Locking the campaign row serializes concurrent clicks, so only the
            # first one creates a table and the others open it.
            Campaign.objects.select_for_update().filter(pk=campaign.pk).first()
            table = newest_table(campaign)
            if table is None:
                name_length = Table._meta.get_field("name").max_length
                table = Table.objects.create(
                    campaign=campaign, name=campaign.name[:name_length]
                )
                seed_default_table(table, user)
        return redirect(table)


def master_plot_url(plot):
    """The master plot's editor on the curators desk, else the desk itself."""
    try:
        return reverse("curators_desk:master_plot", kwargs={"pk": plot.pk})
    except NoReverseMatch:
        return reverse("curators_desk:dashboard")


def master_denied_labels():
    """What the access dialog says on a master plot's table one may neither
    edit nor preview (a draft, a plot of a private world): nothing about the
    plot, and the plot library as the way out."""
    closed = pgettext(
        "table",
        "This table belongs to a plot that is not published or not open to you.",
    )
    return {
        "access.member": closed,
        "access.anonymous": f"{closed} {pgettext('table', 'Log in if it is yours.')}",
        "access.back": pgettext("table", "To the plots"),
    }


def master_table_url(table):
    """Where staff edit a master plot's table: its page on the curators desk
    (``curators_desk:master_table``), so the URL says where they are."""
    return reverse(
        "curators_desk:master_table",
        kwargs={"pk": table.plot_id, "table_pk": table.pk},
    )


class MasterTableCreateView(View):
    """Staff: open the master plot's table, creating an empty one if it has none.

    The master table is edited like a campaign table, without players; a
    campaign that adopts the plot gets a copy (``clone_plot_table``).
    """

    http_method_names = ["post"]

    def post(self, request, pk):
        plot = get_object_or_404(Plot.objects.templates(), pk=pk)
        if not request.user.is_authenticated or not plot.may_edit(request.user):
            raise PermissionDenied
        with transaction.atomic():
            # Locking the plot row serializes concurrent clicks, like TableOpenView.
            Plot.objects.select_for_update().filter(pk=plot.pk).first()
            table = plot.tables.newest()
            if table is None:
                name_length = Table._meta.get_field("name").max_length
                table = operations.create_master_table(plot, plot.name[:name_length])
        return redirect(master_table_url(table))


class TableDetailView(TemplateView):
    """The table page of a campaign.

    A master plot's table is not shown at this URL: staff edit it on the
    curators desk (``curators_desk.views.MasterTableView``, this view with
    another URL) and everyone else looks at its preview
    (``preview.TablePreviewView``), so ``/table/<pk>/`` only leads there.
    """

    template_name = "table/table_detail.html"

    def dispatch(self, request, *args, **kwargs):
        self.table = self.get_table()
        self.role = self.table.role_for(request.user)
        elsewhere = self.elsewhere()
        if elsewhere:
            return redirect(elsewhere)
        return super().dispatch(request, *args, **kwargs)

    def get_table(self):
        return get_object_or_404(
            Table.objects.openable().select_related("campaign", "plot"),
            pk=self.kwargs["pk"],
        )

    def elsewhere(self):
        """Where a master plot's table is shown to this user, None for a
        campaign's table and for who may see neither (they are denied here)."""
        if not self.table.is_master:
            return None
        if self.role == Table.ROLE_GM:
            return master_table_url(self.table)
        if self.table.may_preview(self.request.user):
            return reverse("table:preview", kwargs={"pk": self.table.pk})
        return None

    def render_to_response(self, context, **response_kwargs):
        # Denied users get the page with a 403 status: the client shows why.
        if self.role == Table.ROLE_DENIED:
            response_kwargs.setdefault("status", 403)
        return super().render_to_response(context, **response_kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["table"] = self.table
        context["role"] = self.role
        context["table_brand"] = table_brand(self.request)
        context["back_url"] = self.back_url()
        context["back_label"] = self.back_label()
        if self.table.is_master and self.role == Table.ROLE_GM:
            context["master_plot"] = self.table.plot
            context["preview_url"] = self.preview_url()
        if self.role == Table.ROLE_DENIED:
            context["config"] = self.denied_config()
            return context
        participant = self.role in (Table.ROLE_GM, Table.ROLE_PLAYER)
        context["config"] = {
            "table_id": self.table.pk,
            "me": self.me(),
            "ws_url": websocket_url(self.request, f"/ws/table/{self.table.pk}/"),
            "upload_url": reverse("table:upload", kwargs={"pk": self.table.pk}),
            "plot_add_url": reverse("table:plot_add", kwargs={"pk": self.table.pk}),
            "plot_foe_add_url": reverse(
                "table:plot_foe_add", kwargs={"pk": self.table.pk}
            ),
            "keep_as_url": reverse(
                "table:keep_as",
                kwargs={"pk": self.table.pk, "object_id": uuid.UUID(int=0)},
            ).replace("/00000000-0000-0000-0000-000000000000/", "/{id}/"),
            "plot_url": reverse("table:plot", kwargs={"pk": self.table.pk}),
            "world_url": reverse("table:world", kwargs={"pk": self.table.pk}),
            "world_add_url": reverse("table:world_add", kwargs={"pk": self.table.pk}),
            "world_foes_url": reverse("table:world_foes", kwargs={"pk": self.table.pk}),
            "cloth_url": reverse("table:cloth", kwargs={"pk": self.table.pk}),
            "sources_url": reverse("table:sources", kwargs={"pk": self.table.pk}),
            "props_url": reverse("table:props", kwargs={"pk": self.table.pk}),
            "character_panel_url": reverse(
                "table:character_panel", kwargs={"pk": 0}
            ).replace("/0/", "/{id}/"),
            "foe_panel_url": reverse(
                "table:foe_panel", kwargs={"pk": uuid.UUID(int=0)}
            ).replace("/00000000-0000-0000-0000-000000000000/", "/{id}/"),
            "pet_panel_url": reverse(
                "table:pet_panel", kwargs={"pk": uuid.UUID(int=0)}
            ).replace("/00000000-0000-0000-0000-000000000000/", "/{id}/"),
            "vehicle_panel_url": reverse(
                "table:vehicle_panel", kwargs={"pk": uuid.UUID(int=0)}
            ).replace("/00000000-0000-0000-0000-000000000000/", "/{id}/"),
            "portrait_url": reverse(
                "table:portrait",
                kwargs={"pk": self.table.pk, "object_id": uuid.UUID(int=0)},
            ).replace("/00000000-0000-0000-0000-000000000000/", "/{id}/"),
            "my_characters": self.my_characters() if participant else [],
            "dice_prefs_url": reverse("table:dice_prefs"),
            "dice_prefs": dice.dice_preferences(self.request.user),
            "prefs_url": reverse("table:prefs"),
            "prefs": preferences.preferences(self.request.user),
            "csrf_token": get_token(self.request),
            "max_upload_mb": settings.TABLE_MAX_UPLOAD_MB,
            "labels": table_labels(),
            "players": self.players() if participant else [],
            # Whose markers the saved views popup lists as the GM's.
            "gm_user_ids": self.table.gm_user_ids() if participant else [],
            "debug": settings.DEBUG,
        }
        # Everyone at the table reads the dice log, viewers too
        # (``Table.may_view_rolls``); a master plot's table has none.
        if self.table.campaign_id:
            context["config"]["dice_log_url"] = reverse(
                "table:dice_log", kwargs={"pk": self.table.pk}
            )
        return context

    def preview_url(self):
        """The master table's preview. Its back link leads to the chronicle, as
        for every visitor; "Open master table" there is the way back here."""
        if not self.table.may_preview(self.request.user):
            return None
        return reverse("table:preview", kwargs={"pk": self.table.pk})

    def back_url(self):
        """The campaign page; for staff the master plot's editor.

        Someone denied a master plot's table learns nothing about the plot:
        their way out is the plot library.
        """
        if self.table.campaign_id:
            return self.table.campaign.get_absolute_url()
        if self.role == Table.ROLE_DENIED:
            return reverse("plots:library")
        return master_plot_url(self.table.plot)

    def back_label(self):
        """What the back link is called: the campaign or the master plot, but
        not for someone denied a master plot's table."""
        if self.role == Table.ROLE_DENIED and not self.table.campaign_id:
            return _("Plots")
        return str(self.table.scope)

    def me(self):
        """The user's role at this table, and where an anonymous viewer logs in.

        A master plot's table opens locked for its GM: the client holds the
        lock from the page load on, before the socket's state arrives.
        """
        me = {"role": self.role}
        if self.table.is_master and self.role == Table.ROLE_GM:
            me["locked"] = True
        if not self.request.user.is_authenticated:
            me["login_url"] = (
                f"{resolve_url(settings.LOGIN_URL)}?{urlencode({'next': self.request.get_full_path()})}"
            )
        return me

    def denied_config(self):
        """No table details, only what the client needs to say so.

        A master plot's table has no campaign and no players, so the dialog
        gets its own words there (the labels the access dialog reads).
        """
        labels = table_labels()
        if not self.table.campaign_id:
            labels.update(master_denied_labels())
        return {
            "table_id": self.table.pk,
            "me": self.me(),
            "labels": labels,
            "debug": settings.DEBUG,
        }

    def my_characters(self):
        """The user's own player characters here, for the "my character" badge
        (with token and whole portrait URLs for the private viewer)."""
        if not self.table.campaign_id:
            return []
        user = self.request.user
        characters = self.table.campaign.character_set.filter(created_by=user)
        return [
            {
                "id": character.id,
                "name": character.name,
                "image_url": token_image_url(character),
                "full_image_url": showcase_image_url(character),
            }
            for character in characters.order_by("name")
        ]

    def players(self):
        """Owners of the campaign's player characters, for ``controlled_by``.

        A master plot's table has no players."""
        if not self.table.campaign_id:
            return []
        campaign = self.table.campaign
        characters = (
            campaign.character_set.exclude(created_by=None)
            .exclude(created_by_id=campaign.created_by_id)
            .select_related("created_by")
            .order_by("created_by__username", "name")
        )
        players = {}
        for character in characters:
            user = character.created_by
            player = players.setdefault(user.pk, {"user": user, "characters": []})
            player["characters"].append(character.name)
        return [
            {
                "user_id": user_id,
                "name": f"{player['user'].username} ({', '.join(player['characters'])})",
            }
            for user_id, player in players.items()
        ]


def may_open_character_panel(user, character):
    """The character's editors, among them the GM of its campaign and so of the
    campaign's tables, or the GM of a table of a campaign the character belongs
    to, or of the table of the master plot whose NPC it is."""
    if not user.is_authenticated:
        return False
    if character.may_edit(user):
        return True
    campaign_ids = {character.campaign_id, character.npc_campaign_id} - {None}
    scope = Q(campaign_id__in=campaign_ids)
    if character.campaign_id is None and character.plot_id is not None:
        scope |= Q(plot_id=character.plot_id)
    tables = Table.objects.filter(scope).select_related("campaign", "plot")
    return any(table.is_gm(user) for table in tables)


@method_decorator(xframe_options_sameorigin, name="dispatch")
class CharacterPanelView(CharacterDetailView):
    """A compact character sheet that the table embeds in its fly-in.

    It reuses the sheet's fragments, roll buttons and edit controls; rolls go
    through the character's campaign socket like on the normal sheet.
    """

    template_name = "table/character_panel.html"
    queryset = Character.objects.select_related("campaign", "plot__campaign")

    def get_object(self, queryset=None):
        character = super().get_object(queryset)
        if not may_open_character_panel(self.request.user, character):
            raise PermissionDenied
        return character

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["room_url"] = room_url(self.request, self.object.ws_room_name)
        # The table and the campaign page show the rolls themselves; a host
        # without a campaign socket (the curators desk) asks the panel to.
        context["show_roll_toasts"] = self.request.GET.get("toasts") == "1"
        return context


def foe_token_for_gm(user, pk, lock=False):
    """The foe token ``pk`` if ``user`` is the GM of its table, else 404/403."""
    tokens = TableObject.objects.filter(kind=TableObject.KIND_TOKEN, foe__isnull=False)
    if lock:
        tokens = tokens.select_for_update(of=("self",))
    token = get_object_or_404(
        tokens.select_related("table__campaign", "table__plot", "foe"), pk=pk
    )
    if not token.table.is_gm(user):
        raise PermissionDenied
    return token


def token_health(token):
    """The token's ``data.health`` as ``(value, max)``; the foe's health if unset."""
    health = token.data.get("health") if isinstance(token.data, dict) else None
    health = health if isinstance(health, dict) else {}
    maximum = health.get("max")
    if not isinstance(maximum, int) or isinstance(maximum, bool):
        maximum = token.foe.health
    value = health.get("value")
    if not isinstance(value, int) or isinstance(value, bool):
        value = maximum
    return value, maximum


def prefetch_panel_foe(foe):
    """Load what a panel shows of ``foe`` beyond its own row in one query
    each: its features (``rules/_foe_features.html``) and its protection with
    the kinds (``rules_extras.foe_protection``), so the templates query
    neither again."""
    prefetch_related_objects(
        [foe],
        "foefeature_set",
        Prefetch(
            "foeprotection_set",
            FoeProtection.objects.select_related("protection_type"),
        ),
    )


def panel_protection_rows(foe, used):
    """The ``protection_rows`` of a panel (``rules/_foe_protection.html``):
    ``foe``'s prefetched protection (``prefetch_panel_foe``) with the points
    ``used`` spent, junk counting as nothing spent."""
    return protection.states(foe.foeprotection_set.all(), used)


def foe_protections(foe):
    return list(foe.foeprotection_set.select_related("protection_type"))


#: Up to this maximum the panels' health gauge has one notch per point.
GAUGE_NOTCHES_PER_POINT_UP_TO = 30
#: Above it, this many notches share the maximum.
GAUGE_NOTCHES = 25


def health_gauge(value, maximum):
    """How hurt a foe or pet is, for the health card of the table's panels.

    ``level`` is the token bar's colour step (TokenObject.js: above half
    ``high``, above a quarter ``mid``, else ``low``) plus ``out`` at 0; ``state``
    says it in words; ``notches`` is one bool per notch of the gauge, true while
    filled: one notch per point up to 30, else 25 notches that each stand for a
    share and fill as soon as any of it is left.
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


@method_decorator(xframe_options_sameorigin, name="dispatch")
class FoePanelView(TemplateView):
    """The GM's compact panel for a foe token, embedded in the table's fly-in:
    its health with damage and heal, attribute, initiative and action rolls
    anchored to the token, and its rules."""

    template_name = "table/foe_panel.html"

    def dispatch(self, request, *args, **kwargs):
        self.token = foe_token_for_gm(request.user, kwargs["pk"])
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        foe = self.token.foe
        context["token"] = self.token
        context["foe"] = foe
        context["health"], context["max_health"] = token_health(self.token)
        context["gauge"] = health_gauge(context["health"], context["max_health"])
        context["actions"] = foe.foeaction_set.all()
        prefetch_panel_foe(foe)
        data = self.token.data if isinstance(self.token.data, dict) else {}
        context["protection_rows"] = panel_protection_rows(
            foe, data.get("protection_used")
        )
        context["resistances"] = list(foe.resistances.all())
        context["weaknesses"] = list(foe.weaknesses.all())
        # A master plot's table has no campaign to roll through.
        campaign = self.token.table.campaign
        context["room_url"] = (
            room_url(self.request, campaign.ws_room_name) if campaign else None
        )
        return context


def pet_token_for_user(user, pk):
    """A campaign pet token on its owner's or the table GM's accessible table."""
    token = get_object_or_404(
        TableObject.objects.filter(
            sources.PET_PLAYS_HERE, pk=pk, kind=TableObject.KIND_TOKEN
        ).select_related(
            "table__campaign", "character_foe__character", "character_foe__foe"
        )
    )
    if not user.is_authenticated or not (
        token.table.is_gm(user)
        or (
            token.character_foe.character.created_by_id == user.pk
            and not token.hidden_from_players
        )
    ):
        raise PermissionDenied
    return token


def pet_token_or_refusal(request, pk):
    """``(token, None)`` for a pet POST, or ``(None, response)``: a JSON refusal
    the table shows as a toast (``panel_embed.js``), for instance once the
    pet's token was hidden while its panel stayed open."""
    try:
        return pet_token_for_user(request.user, pk), None
    except PermissionDenied:
        status = 403
    except Http404:
        status = 404
    message = _("This companion can't be used here any more.")
    return None, JsonResponse({"error": message}, status=status)


@method_decorator(xframe_options_sameorigin, name="dispatch")
class PetPanelView(TemplateView):
    """The pet's own panel, scoped to the table token and its owner or GM."""

    template_name = "table/pet_panel.html"

    def dispatch(self, request, *args, **kwargs):
        self.token = pet_token_for_user(request.user, kwargs["pk"])
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        pet = self.token.character_foe
        prefetch_panel_foe(pet.foe)
        context.update(
            token=self.token,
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


def vehicle_token_for_user(user, pk):
    """A vehicle token for the table's GM, or for its character's player while
    the token is not hidden from players (as a pet token)."""
    token = get_object_or_404(
        TableObject.objects.filter(
            pk=pk, kind=TableObject.KIND_TOKEN, character_vehicle__isnull=False
        ).select_related(
            "table__campaign",
            "table__plot",
            "character_vehicle__character",
            "character_vehicle__vehicle__type",
        )
    )
    if not user.is_authenticated or not (
        token.table.is_gm(user)
        or (
            token.character_vehicle.character.created_by_id == user.pk
            and not token.hidden_from_players
        )
    ):
        raise PermissionDenied
    return token


@dataclass(frozen=True)
class Driver:
    """A character who may drive a vehicle token's Fahren roll: their Driving
    plus the vehicle's handling."""

    character: object
    dice: int


def vehicle_drivers(token, user, handling, owner_bonus=0):
    """The characters at the token's table the user may roll for (the GM all,
    a player their own) who roll in the vehicle character's room: the
    campaign's player characters and the characters with a token on the
    table, the vehicle's owner first, each with Driving + ``handling`` dice
    (at least 1). The owner adds ``owner_bonus``: one die as the vehicle's
    wire pilot, jacked in (``apps.characters.wire_pilot``)."""
    from apps.characters.models import CharacterSkill

    owner = token.character_vehicle.character
    at_table = Character.objects.filter(
        Q(pk__in=sources.player_characters(token.table.scope).values("pk"))
        | Q(pk__in=token.table.tableobject_set.values("character_id"))
        | Q(pk=owner.pk)
    ).select_related("campaign", "plot__campaign", "created_by")
    # A roll goes out on the vehicle character's socket room, which takes
    # only characters of the same room (the campaign's; on a master plot's
    # table each NPC has its own): others would be dropped there.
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
    ``characters/fragments/_vehicle_panel.html``) of the token's
    ``CharacterVehicle``, with its controls for the vehicle's editors (the
    character's player and the GM) and its rolls into the table's dice log
    (the character's campaign socket). Fahren names its driver: one of the
    table's characters the user may roll for, or a free number of dice.
    ``?fragment=1`` answers the panel alone, which the page reloads after a
    change (``refresh-character-vehicles``)."""

    def get_template_names(self):
        if self.request.GET.get("fragment") == "1":
            return ["table/_vehicle_panel_body.html"]
        return ["table/vehicle_panel.html"]

    def dispatch(self, request, *args, **kwargs):
        self.token = vehicle_token_for_user(request.user, kwargs["pk"])
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from apps.characters.vehicle_sheet import vehicle_panels

        context = super().get_context_data(**kwargs)
        vehicle = self.token.character_vehicle
        character = vehicle.character
        panel = next(
            panel for panel in vehicle_panels(character) if panel.row.pk == vehicle.pk
        )
        # Fahren comes with its driver (``vehicle_drivers``) instead of the
        # owner's own Driving.
        drive = next((roll for roll in panel.rolls if roll.key == "drive"), None)
        panel.rolls = [roll for roll in panel.rolls if roll.key != "drive"]
        drivers = vehicle_drivers(
            self.token,
            self.request.user,
            panel.values.handling,
            owner_bonus=1 if panel.jacked_in else 0,
        )
        context.update(
            token=self.token,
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


#: A pet's attributes it can test from its panel, by ``PetRollView`` mode.
PET_ATTRIBUTES = {
    "strength": gettext_lazy("Strength"),
    "dexterity": gettext_lazy("Dexterity"),
    "mind": gettext_lazy("Mind"),
}


class PetRollView(View):
    """Roll a pet's foe action, attribute or initiative; client dice fields are
    ignored.

    An initiative roll is stored for a combatant who has none yet, like
    ``combat.roll``; the roll itself is shown and saved either way. An
    attribute test (``mode`` strength, dexterity or mind) is only a roll.
    """

    http_method_names = ["post"]

    def post(self, request, pk, mode, action_pk=None):
        token, refusal = pet_token_or_refusal(request, pk)
        if refusal:
            return refusal
        pet = token.character_foe
        action = attribute = None
        if mode == "action" and action_pk is not None:
            action = get_object_or_404(FoeAction, pk=action_pk, foe_id=pet.foe_id)
            roll_string = f"{max(action.skill, 1)}d6"
        elif mode in PET_ATTRIBUTES and action_pk is None:
            attribute = str(PET_ATTRIBUTES[mode])
            roll_string = f"{max(getattr(pet.foe, mode), 1)}d6"
        elif mode == "initiative" and action_pk is None:
            roll_string = f"{max(combat.initiative_dice(token), 1)}d6"
        else:
            raise Http404
        # No transaction around it: the roll is broadcast and sent to Discord
        # at once, so it must stay saved even if storing the initiative fails.
        roll = dice.roll_for_token(
            token, request.user, roll_string, action=action, attribute=attribute
        )
        if mode == "initiative" and roll and combat.is_combatant(token):
            try:
                combat.store_initiative(
                    token.table, token.pk, roll.get_sum(), keep_rolled=True
                )
            except protocol.ProtocolError as error:
                message = _(
                    "The roll counts, but its initiative was not stored: %(reason)s"
                ) % {"reason": error}
                return JsonResponse(
                    {"status": "error", "error": message, "roll_id": roll.pk},
                    status=409,
                )
        return JsonResponse(
            {"status": "ok" if roll else "manual", "roll_id": roll.pk if roll else None}
        )


class PetHealthView(View):
    """Change the CharacterFoe's health so every linked table token stays in sync."""

    http_method_names = ["post"]

    def post(self, request, pk, mode):
        if mode not in ("wound", "heal"):
            raise Http404
        token, refusal = pet_token_or_refusal(request, pk)
        if refusal:
            return refusal
        with transaction.atomic():
            pet = get_object_or_404(
                CharacterFoe.objects.select_for_update(), pk=token.character_foe_id
            )
            pet.modify_health(mode)
        return JsonResponse(
            {"status": "ok", "health": pet.health, "max": pet.max_health}
        )


class TokenHealthView(View):
    """The GM wounds or heals a foe token by one point, between 0 and its maximum.

    The token's ``data.health`` is the foe token's only health; the change is
    broadcast to the table like any other token update.
    """

    http_method_names = ["post"]
    MODES = {"wound": -1, "heal": 1}

    def post(self, request, *args, **kwargs):
        step = self.MODES.get(kwargs["mode"])
        if step is None:
            raise Http404
        with transaction.atomic():
            token = foe_token_for_gm(request.user, kwargs["pk"], lock=True)
            value, maximum = token_health(token)
            health = min(max(value + step, 0), max(maximum, value))
            data = token.data if isinstance(token.data, dict) else {}
            if data.get("health") != {"value": health, "max": maximum}:
                token.data = {**data, "health": {"value": health, "max": maximum}}
                token.save(update_fields=["data", "modified_at"])
                transaction.on_commit(
                    lambda: protocol.broadcast_upserted(
                        token, was_hidden=token.hidden_from_players
                    ),
                    robust=True,
                )
        return JsonResponse({"status": "ok", "health": health, "max": maximum})


def protection_refusal():
    return JsonResponse(protection.refusal(), status=400)


class TokenProtectionView(View):
    """The GM spends one point of a foe token's protection, restores one, or
    restores all (``action`` from the URL: spend, restore, restore-all).

    The token's ``data.protection_used`` is the token's only spent
    protection (``rules.protection``); the foe's ``FoeProtection`` rows bound
    it, so spending more than the foe has or restoring more than was spent
    keeps the bound, and junk in the stored mapping counts as nothing
    spent. The token row is locked while the mapping is rewritten; a change
    is sent to the GM alone (``protocol.broadcast_gm_upserted``): players get
    the token without ``protection_used`` (``TableObject.player_data``), so
    for them nothing changed.
    200 ``{"status", "protection": [{"protection_type", "value", "used",
    "available"}]}``; 400 ``{"error"}`` for a kind the foe lacks.
    """

    http_method_names = ["post"]

    def post(self, request, pk, action, protection_type_pk=None):
        if action not in protection.ACTIONS:
            raise Http404
        with transaction.atomic():
            token = foe_token_for_gm(request.user, pk, lock=True)
            protections = foe_protections(token.foe)
            data = token.data if isinstance(token.data, dict) else {}
            try:
                used = protection.change(
                    action, protections, data.get("protection_used"), protection_type_pk
                )
            except ValueError:
                return protection_refusal()
            if data.get("protection_used", {}) != used:
                token.data = {**data, "protection_used": used}
                token.save(update_fields=["data", "modified_at"])
                # Players get the token without its spent protection, so
                # their view of it is unchanged: the GM alone hears of it.
                transaction.on_commit(
                    lambda: protocol.broadcast_gm_upserted(token), robust=True
                )
        return JsonResponse(protection.answer(protection.states(protections, used)))


class PetProtectionView(View):
    """Spend, restore or restore all of a pet's protection from its token
    (``action`` as for ``TokenProtectionView``), for its owner or the GM.

    A pet's spent protection is its companion's (``CharacterFoe
    .protection_used``), not the token's: the companion row is locked and
    changed, and every linked table token follows it (``signals``). Answers
    like ``TokenProtectionView``, or with the JSON refusal of
    ``pet_token_or_refusal`` once the token is hidden from its owner.
    """

    http_method_names = ["post"]

    def post(self, request, pk, action, protection_type_pk=None):
        if action not in protection.ACTIONS:
            raise Http404
        token, refusal = pet_token_or_refusal(request, pk)
        if refusal:
            return refusal
        with transaction.atomic():
            pet = get_object_or_404(
                CharacterFoe.objects.select_for_update(), pk=token.character_foe_id
            )
            try:
                rows = protection.change_companion(pet, action, protection_type_pk)
            except ValueError:
                return protection_refusal()
        return JsonResponse(protection.answer(rows))


class TableDiceLogView(View):
    """Read-only dice history for a campaign table, for whoever may open it
    (``Table.may_view_rolls``).

    GET ?before=<roll_id> returns ``dice.roll_history``: a newest-first page
    of ``dice.roll_entry`` dicts and the cursor of the next page, or null.
    """

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_object_or_404(
            Table.objects.in_campaigns().select_related("campaign"), pk=pk
        )
        if not table.may_view_rolls(request.user):
            raise PermissionDenied
        before = request.GET.get("before")
        if before is not None:
            if (
                not before.isdecimal()
                or len(before) > 19
                or not 0 < int(before) < 2**63
            ):
                return JsonResponse({"error": _("Invalid roll cursor.")}, status=400)
            before = int(before)
        return JsonResponse(dice.roll_history(table.campaign, before=before))


class TablePortraitView(View):
    """The whole image of a character, foe or pet token, for the private viewer.

    GET returns {image_url: url|null}. It is fetched when the viewer opens,
    not sent with every token (``TableObject.as_dict``). Whoever may see the
    token may see the portrait: the GM every token, players and viewers only
    tokens that are neither hidden nor fogged, as in the table state.
    """

    http_method_names = ["get"]

    def get(self, request, pk, object_id):
        table = get_object_or_404(
            Table.objects.openable().select_related("campaign", "plot"), pk=pk
        )
        role = table.role_for(request.user)
        if role == Table.ROLE_DENIED:
            raise PermissionDenied
        tokens = table.tableobject_set.filter(
            Q(character__isnull=False)
            | Q(foe__isnull=False)
            | Q(character_foe__isnull=False),
            kind=TableObject.KIND_TOKEN,
        )
        if role != Table.ROLE_GM:
            tokens = tokens.visible_to_players()
        token = (
            tokens.select_related("character", "foe", "character_foe__foe")
            .filter(pk=object_id)
            .first()
        )
        if token is None:
            return JsonResponse({"error": _("Token not found.")}, status=404)
        return JsonResponse({"image_url": token_portrait_url(token)})


class TableSourcesView(View):
    """Token candidates of the table's campaign for the GM's token picker."""

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_object_or_404(
            Table.objects.openable().select_related("campaign", "plot"), pk=pk
        )
        if not table.is_gm(request.user):
            raise PermissionDenied
        return JsonResponse({"sources": token_sources(table.scope)})


class TablePropsView(View):
    """The props of the table's campaign for the GM's prop picker, in library order."""

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_object_or_404(
            Table.objects.openable().select_related("campaign", "plot"), pk=pk
        )
        if not table.is_gm(request.user):
            raise PermissionDenied
        return JsonResponse({"props": props.library(table.scope)})


class DicePreferencesView(LoginRequiredMixin, View):
    """The current user's dice skin and effects as JSON.

    GET returns them (defaults when nothing is stored). POST takes a JSON
    object with ``skin`` and/or ``effects`` (``{event: effect}``, only the
    events to change) and returns the result. The CSRF middleware checks
    the POST (the table sends ``X-CSRFToken``).
    """

    http_method_names = ["get", "post"]
    raise_exception = True

    def dispatch(self, request, *args, **kwargs):
        # Pass 1 of the Taflor switch (SW1): the preferences moved to ``table.UserPrefs``, which Taflor reads after the switch.
        raise Http404

    def get(self, request):
        return JsonResponse(dice.dice_preferences(request.user))

    def post(self, request):
        try:
            data = json.loads(request.body)
        except (ValueError, RecursionError):
            # RecursionError: deeply nested JSON.
            return JsonResponse({"error": _("Invalid JSON.")}, status=400)
        try:
            prefs = dice.save_preferences(request.user, data)
        except dice.PreferencesError as error:
            return JsonResponse({"error": str(error)}, status=400)
        return JsonResponse(prefs)


class TablePreferencesView(LoginRequiredMixin, View):
    """The current user's table preferences (token frame, ping style) as JSON.

    GET returns them (defaults when nothing is stored). POST takes a JSON
    object with the fields to change and returns the result; a new token
    frame reaches the open tables of the user's campaigns.
    """

    http_method_names = ["get", "post"]
    raise_exception = True

    def dispatch(self, request, *args, **kwargs):
        # Pass 1 of the Taflor switch (SW1): the preferences moved to ``table.UserPrefs``, which Taflor reads after the switch.
        raise Http404

    def get(self, request):
        return JsonResponse(preferences.preferences(request.user))

    def post(self, request):
        try:
            data = json.loads(request.body)
        except (ValueError, RecursionError):
            # RecursionError: deeply nested JSON.
            return JsonResponse({"error": _("Invalid JSON.")}, status=400)
        try:
            prefs = preferences.save_preferences(request.user, data)
        except preferences.PreferencesError as error:
            return JsonResponse({"error": str(error)}, status=400)
        return JsonResponse(prefs)


# Room for the multipart boundaries and the x/y fields next to the file.
MULTIPART_OVERHEAD_BYTES = 64 * 1024


@method_decorator(csrf_exempt, name="dispatch")
class TableUploadView(View):
    """GM upload of an image, video or audio file as a new table object.

    The CSRF middleware would parse the whole body (and spool the file to
    disk) before the view runs, so the view is exempt from it: permission
    and the declared Content-Length are checked first, then the CSRF check
    runs through ``csrf_protect`` before the body is read.
    """

    http_method_names = ["post"]

    def post(self, request, pk):
        table = get_object_or_404(
            Table.objects.openable().select_related("campaign", "plot"), pk=pk
        )
        if not table.is_gm(request.user):
            raise PermissionDenied
        try:
            content_length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            content_length = 0
        if content_length > self.max_bytes() + MULTIPART_OVERHEAD_BYTES:
            return self.too_large()
        return csrf_protect(self.upload)(request, table)

    @staticmethod
    def max_bytes():
        return operations.max_upload_bytes()

    def too_large(self):
        return self.error(
            _("The file is larger than %(size)s MB.")
            % {"size": settings.TABLE_MAX_UPLOAD_MB},
            status=413,
        )

    def upload(self, request, table):
        """One file: ``file``, ``x``/``y`` and optionally ``name`` (the
        object's name, else the file name without its extension) and
        ``keep_as`` (``handout`` or ``location``: also keep an image as that
        item of the table's plot, named ``name``; ``none`` or nothing keeps
        none). Answers 201 with the GM's shape of the object, plus ``notice``
        when ``keep_as`` was ignored for audio or video; 400 with ``error``
        and ``code`` when the plot item can't be made, and then the object
        isn't made either."""
        upload = request.FILES.get("file")
        if upload is None:
            return self.error(_("No file uploaded."))
        if upload.size > self.max_bytes():
            return self.too_large()
        try:
            x = float(request.POST.get("x", 0))
            y = float(request.POST.get("y", 0))
            protocol.clean_patch(table, {"x": x, "y": y}, protocol.TRANSFORM_FIELDS)
        except (ValueError, protocol.ProtocolError):
            return self.error(_("Invalid position."))
        name = request.POST.get("name")
        try:
            keep_as = plot_items.clean_keep_as(request.POST.get("keep_as"))
            if keep_as is not None or (name and name.strip()):
                name = plot_items.clean_plot_item_name(name)
            else:
                name = posixpath.splitext(upload.name)[0]
        except plot_items.PlotItemError as error:
            return plot_item_error(error)
        notice = None
        content_type = (upload.content_type or "").lower()
        if keep_as is not None and not content_type.startswith("image/"):
            keep_as = None
            notice = _(
                "Only images are kept as a handout or location; this file is on "
                "the table without one."
            )
        try:
            obj = operations.create_file_object(
                table,
                request.user,
                upload,
                upload.content_type,
                x,
                y,
                name=name,
                keep_as=keep_as,
            )
        except UploadError as error:
            return self.error(str(error))
        except plot_items.PlotItemError as error:
            return plot_item_error(error)
        shape = obj.as_dict(for_gm=True)
        if notice:
            shape["notice"] = notice
        return JsonResponse(shape, status=201)

    @staticmethod
    def error(message, status=400):
        return JsonResponse({"error": message}, status=status)


def plot_item_error(error):
    """The JSON answer to a ``PlotItemError``: 400 with ``error`` (the message)
    and ``code``; 409 for ``AlreadyPlotItem``, with the existing item as
    ``plot_item`` so the client can link to it."""
    answer = {"error": str(error), "code": error.code}
    if isinstance(error, plot_items.AlreadyPlotItem):
        answer["plot_item"] = plot_item_shape(error.item)
        return JsonResponse(answer, status=409)
    return JsonResponse(answer, status=400)


class TableKeepAsView(View):
    """GM: keep an image already on the table as a handout or location.

    POST ``keep_as`` (``handout`` or ``location``) and ``name`` (required, up
    to ``plot_items.MAX_PLOT_ITEM_NAME`` characters) for the object
    ``object_id`` of the table; ``plot_items.create_plot_item`` makes the
    item. Answers 201 with the GM's shape of the object, which the table's
    GMs get as ``object.upserted`` (players' view does not change); the
    refusals as ``plot_item_error`` does, 404 for an object not on the table.
    """

    http_method_names = ["post"]

    def post(self, request, pk, object_id):
        table = get_object_or_404(
            Table.objects.openable().select_related("campaign", "plot"), pk=pk
        )
        if not table.is_gm(request.user):
            raise PermissionDenied
        obj = get_object_or_404(TableObject, table=table, pk=object_id)
        try:
            kind = plot_items.clean_keep_as(request.POST.get("keep_as"))
            if kind is None:
                raise plot_items.UnknownPlotItemKind(
                    _("Choose a handout or a location.")
                )
            plot_items.create_plot_item(obj, kind, request.POST.get("name"))
        except plot_items.PlotItemError as error:
            return plot_item_error(error)
        obj = operations.get_object(table, obj.pk)
        transaction.on_commit(lambda: protocol.broadcast_gm_upserted(obj))
        return JsonResponse(obj.as_dict(for_gm=True), status=201)


class TableClothView(TableUploadView):
    """GM: set the table cloth's image (multipart ``file``) or remove it (``clear=1``).

    The image runs through the same checks as image uploads and becomes the
    table's own file; the old one is deleted. Answers with the table dict,
    which everyone gets as ``table.updated``.
    """

    def upload(self, request, table):
        content = extension = None
        if not request.POST.get("clear"):
            upload = request.FILES.get("file")
            if upload is None:
                return self.error(_("No file uploaded."))
            if upload.size > self.max_bytes():
                return self.too_large()
            content_type = (upload.content_type or "").split(";")[0].strip().lower()
            if not content_type.startswith("image/"):
                return self.error(_("Only images can be a table cloth."))
            try:
                extension, _width, _height, content = prepare_image(upload)
            except UploadError as error:
                return self.error(str(error))
        with remove_files_on_error(), transaction.atomic():
            # Locked, so a concurrent table.update can't save the old file name back.
            table = Table.objects.select_for_update().get(pk=table.pk)
            old_file = table.cloth_image.name
            if content is None:
                table.cloth_image = ""
                table.save(update_fields=["cloth_image", "modified_at"])
            else:
                save_file(
                    table.cloth_image,
                    f"cloth-{uuid.uuid4().hex}.{extension}",
                    content,
                )
        if old_file:
            table.cloth_image.storage.delete(old_file)
        table_settings.broadcast_table(table)
        return JsonResponse(table.as_dict())


class TablePlotView(View):
    """The campaign plot's elements, images and texts for the GM's adventure picker."""

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_object_or_404(
            Table.objects.openable().select_related("campaign", "plot"), pk=pk
        )
        if not table.is_gm(request.user):
            raise PermissionDenied
        return JsonResponse({"plot": plot_items.plot_listing(table.scope)})


class TablePlotAddView(TableUploadView):
    """GM: add an image or a text of the campaign plot to the table.

    POST ``element`` of the campaign plot, ``what`` (``location`` or
    ``handout`` with ``id`` for its image, ``location_text`` or
    ``handout_text`` with ``id`` for its description as a note,
    ``gm_notes`` for GM info, ``player_summary`` for the element's summary),
    ``x``/``y``, the table point to centre on, and ``hidden=1`` to add it
    hidden from the players; GM info is always hidden. The nearest spot
    where it covers nothing is taken. Images go through the upload checks.
    Answers 201 with the object, which is broadcast like any new object.
    """

    def upload(self, request, table):
        try:
            x = float(request.POST.get("x", 0))
            y = float(request.POST.get("y", 0))
            protocol.clean_patch(table, {"x": x, "y": y}, protocol.TRANSFORM_FIELDS)
        except (ValueError, protocol.ProtocolError):
            return self.error(_("Invalid position."))
        hidden = request.POST.get("hidden") == "1"
        what = request.POST.get("what")
        if what not in plot_items.WHATS:
            return self.error(_("Unknown kind of addition."))
        try:
            addition = plot_items.get_plot_addition(
                table.scope,
                request.POST.get("element"),
                what,
                request.POST.get("id"),
            )
        except LookupError:
            return self.error(_("Not found in the adventure."), status=404)
        if addition[0] == "image":
            item = addition[1]
            try:
                image = plot_items.item_image(item)
            except (OSError, UploadError):
                logger.warning(
                    "Table %s: image of %s %s not usable", table.pk, what, item.pk
                )
                return self.error(_("The image can't be used on the table."))
            with remove_files_on_error(), transaction.atomic():
                obj = plot_items.create_image(
                    table, request.user, item.name, x, y, image, hidden=hidden
                )
        elif addition[0] == "gminfo":
            _kind, name, text, _hidden = addition
            with transaction.atomic():
                obj = plot_items.create_gminfo(table, request.user, name, text, x, y)
        else:
            _kind, name, text, always_hidden = addition
            with transaction.atomic():
                obj = plot_items.create_note(
                    table,
                    request.user,
                    name,
                    text,
                    x,
                    y,
                    hidden=hidden or always_hidden,
                )
        protocol.broadcast_upserted(obj, was_hidden=True)
        return JsonResponse(obj.as_dict(for_gm=True), status=201)


class TablePlotFoeAddView(TableUploadView):
    """GM: place a scene's foe as tokens, as many as the scene has.

    POST ``element`` (an element of the table's plot, or
    ``plot_items.UNASSIGNED_ELEMENT_ID`` for the pool foes in no scene),
    ``foe`` (a foe that element links), ``x``/``y`` (the table point to
    place them around), optionally ``count`` (1 to
    ``PlotElementFoe.MAX_COUNT``; default the scene's count) and ``hidden=1``
    to place them hidden from the players. Each token keeps its own health
    (``plot_items.place_scene_foe``); tokens already on the table stay as
    they are. Answers 201 ``{"objects": [...]}`` with the GM's shape of
    each new token, which is broadcast like any new object.
    """

    def upload(self, request, table):
        try:
            x = float(request.POST.get("x", 0))
            y = float(request.POST.get("y", 0))
            protocol.clean_patch(table, {"x": x, "y": y}, protocol.TRANSFORM_FIELDS)
        except (ValueError, protocol.ProtocolError):
            return self.error(_("Invalid position."))
        try:
            foe, count = plot_items.scene_foe(
                table.scope, request.POST.get("element"), request.POST.get("foe")
            )
        except LookupError:
            return self.error(_("Not found in the adventure."), status=404)
        if request.POST.get("count") not in (None, ""):
            try:
                count = int(request.POST["count"])
            except ValueError:
                count = 0
            if not 1 <= count <= PlotElementFoe.MAX_COUNT:
                return self.error(
                    _("Place between 1 and %(max)d tokens.")
                    % {"max": PlotElementFoe.MAX_COUNT}
                )
        try:
            tokens = plot_items.place_scene_foe(
                table,
                request.user,
                foe,
                count,
                x,
                y,
                hidden=request.POST.get("hidden") == "1",
            )
        except protocol.ProtocolError as error:
            return self.error(str(error))
        return JsonResponse(
            {"objects": [token.as_dict(for_gm=True) for token in tokens]}, status=201
        )


class TableWorldView(View):
    """The campaign world's wiki pages for the GM's world picker, searched by ``q``."""

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_object_or_404(
            Table.objects.openable().select_related("campaign", "plot"), pk=pk
        )
        if not table.is_gm(request.user):
            raise PermissionDenied
        return JsonResponse(
            world_items.wiki_listing(table.scope, request.GET.get("q", ""))
        )


class TableWorldAddView(TableUploadView):
    """GM: add a wiki page of the campaign world to the table.

    POST ``page`` (a wiki page of the world), ``what`` (``image`` for its
    image, ``text`` for its text as a note), ``x``/``y`` and ``hidden``, placed
    and hidden like ``TablePlotAddView``. Answers 201 with the object.
    """

    def upload(self, request, table):
        try:
            x = float(request.POST.get("x", 0))
            y = float(request.POST.get("y", 0))
            protocol.clean_patch(table, {"x": x, "y": y}, protocol.TRANSFORM_FIELDS)
        except (ValueError, protocol.ProtocolError):
            return self.error(_("Invalid position."))
        hidden = request.POST.get("hidden") == "1"
        what = request.POST.get("what")
        if what not in world_items.WIKI_WHATS:
            return self.error(_("Unknown kind of addition."))
        try:
            addition = world_items.get_wiki_addition(
                table.scope, request.POST.get("page"), what
            )
        except LookupError:
            return self.error(_("Not found in the world."), status=404)
        if addition[0] == "image":
            page = addition[1]
            try:
                image = plot_items.item_image(page)
            except (OSError, UploadError):
                logger.warning(
                    "Table %s: image of wiki page %s not usable", table.pk, page.pk
                )
                return self.error(_("The image can't be used on the table."))
            with remove_files_on_error(), transaction.atomic():
                obj = plot_items.create_image(
                    table, request.user, page.name, x, y, image, hidden=hidden
                )
        else:
            _kind, name, text = addition
            with transaction.atomic():
                obj = plot_items.create_note(
                    table, request.user, name, text, x, y, hidden=hidden
                )
        protocol.broadcast_upserted(obj, was_hidden=True)
        return JsonResponse(obj.as_dict(for_gm=True), status=201)


class TableWorldFoesView(View):
    """GM: search the foes in the campaign's scope that are not plot foes.

    ``?q=`` matches the name in any language; ``?role=`` (a ``Foe.Role``
    value) and ``?tier=`` (1 to 4) narrow the list, unknown values are
    ignored. Answers ``{"foes": [{id, name, image_url, health, type, role,
    role_display, tier}], "truncated": bool}``; a foe is placed as a token
    through ``object.create`` with ``foe_id``.
    """

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_object_or_404(
            Table.objects.openable().select_related("campaign", "plot"), pk=pk
        )
        if not table.is_gm(request.user):
            raise PermissionDenied
        return JsonResponse(
            world_foe_listing(
                table.scope,
                request.GET.get("q", ""),
                role=request.GET.get("role"),
                tier=request.GET.get("tier"),
            )
        )
