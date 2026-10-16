import json
import logging
import posixpath
import uuid

from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Max
from django.http import Http404, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.generic import TemplateView, View

from apps.campaigns.models import Campaign, CampaignFoe
from apps.characters.models import Character
from apps.characters.views import CharacterDetailView
from apps.table import dice, plot_scenes, protocol
from apps.table.defaults import seed_default_table
from apps.table.forms import TableForm
from apps.table.labels import table_labels
from apps.table.models import Table, TableObject
from apps.table.sources import token_sources
from apps.table.uploads import (
    MEDIA_EXTENSIONS,
    UploadError,
    media_matches_type,
    prepare_image,
    remove_files_on_error,
    save_file,
)

logger = logging.getLogger(__name__)

MAX_IMAGE_SIDE = 1024
DEFAULT_SIZES = {
    TableObject.KIND_VIDEO: (480, 270),
    TableObject.KIND_AUDIO: (320, 112),
}


def get_campaign(slug):
    campaign = Campaign.objects.filter(slug=slug).order_by("pk").first()
    if campaign is None:
        raise Http404
    return campaign


def newest_table(campaign):
    """The campaign's most recently modified table, or None."""
    return campaign.table_set.order_by("-modified_at", "-pk").first()


class TableListView(TemplateView):
    template_name = "table/table_list.html"

    def dispatch(self, request, *args, **kwargs):
        self.campaign = get_campaign(kwargs["campaign_slug"])
        user = request.user
        self.is_gm = user.is_authenticated and self.campaign.may_edit(user)
        if not self.is_gm and not self.campaign.is_player(user):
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
        form.instance.campaign = self.campaign
        with remove_files_on_error(), transaction.atomic():
            table = form.save()
            seed_default_table(table, request.user)
        return redirect(table)


class TableOpenView(View):
    """Open the campaign's newest table, creating the first one if there is none.

    The "Open campaign table" button posts here, for the GM and the players.
    """

    http_method_names = ["post"]

    def post(self, request, campaign_slug):
        campaign = get_campaign(campaign_slug)
        user = request.user
        if not (
            user.is_authenticated
            and (campaign.may_edit(user) or campaign.is_player(user))
        ):
            raise PermissionDenied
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


class TableDetailView(TemplateView):
    template_name = "table/table_detail.html"

    def dispatch(self, request, *args, **kwargs):
        self.table = get_object_or_404(
            Table.objects.select_related("campaign"), pk=kwargs["pk"]
        )
        if not self.table.may_view(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        scheme = "wss" if self.request.is_secure() else "ws"
        context["table"] = self.table
        context["config"] = {
            "table_id": self.table.pk,
            "ws_url": f"{scheme}://{self.request.get_host()}/ws/table/{self.table.pk}/",
            "upload_url": reverse("table:upload", kwargs={"pk": self.table.pk}),
            "scene_image_url": reverse(
                "table:scene_image", kwargs={"pk": self.table.pk}
            ),
            "scene_create_url": reverse(
                "table:scene_create", kwargs={"pk": self.table.pk}
            ),
            "plot_url": reverse("table:plot", kwargs={"pk": self.table.pk}),
            "sources_url": reverse("table:sources", kwargs={"pk": self.table.pk}),
            "character_panel_url": reverse(
                "table:character_panel", kwargs={"pk": 0}
            ).replace("/0/", "/{id}/"),
            "foe_panel_url": reverse("table:foe_panel", kwargs={"pk": 0}).replace(
                "/0/", "/{id}/"
            ),
            "my_characters": self.my_characters(),
            "dice_prefs_url": reverse("table:dice_prefs"),
            "dice_prefs": dice.dice_preferences(self.request.user),
            "csrf_token": get_token(self.request),
            "max_upload_mb": settings.TABLE_MAX_UPLOAD_MB,
            "labels": table_labels(),
            "players": self.players(),
            "debug": settings.DEBUG,
        }
        return context

    def my_characters(self):
        """The user's own player characters here, for the "my character" button."""
        user = self.request.user
        characters = self.table.campaign.character_set.filter(created_by=user)
        return [
            {"id": character.id, "name": character.name}
            for character in characters.order_by("name")
        ]

    def players(self):
        """Owners of the campaign's player characters, for ``controlled_by``."""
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


def room_url(request, room_name):
    """The campaign socket of a room on the host the page came from, as the table's
    own socket (the ``ws_room_url`` tag hard-codes one host)."""
    scheme = "wss" if request.is_secure() else "ws"
    return f"{scheme}://{request.get_host()}/ws/campaign/{room_name}/"


def may_open_character_panel(user, character):
    """The character's editors, among them the GM of its campaign and so of the
    campaign's tables, or the GM of a table of a campaign the character belongs to."""
    if not user.is_authenticated:
        return False
    if character.may_edit(user):
        return True
    campaign_ids = {character.campaign_id, character.npc_campaign_id} - {None}
    tables = Table.objects.filter(campaign_id__in=campaign_ids).select_related(
        "campaign"
    )
    return any(table.is_gm(user) for table in tables)


@method_decorator(xframe_options_sameorigin, name="dispatch")
class CharacterPanelView(CharacterDetailView):
    """A compact character sheet that the table embeds in its fly-in.

    It reuses the sheet's fragments, roll buttons and edit controls; rolls go
    through the character's campaign socket like on the normal sheet.
    """

    template_name = "table/character_panel.html"
    queryset = Character.objects.select_related("campaign", "npc_campaign")

    def get_object(self, queryset=None):
        character = super().get_object(queryset)
        if not may_open_character_panel(self.request.user, character):
            raise PermissionDenied
        return character

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["room_url"] = room_url(self.request, self.object.ws_room_name)
        return context


@method_decorator(xframe_options_sameorigin, name="dispatch")
class FoePanelView(TemplateView):
    """The GM's compact panel for a foe of the campaign, embedded in the table's fly-in:
    initiative and action rolls anchored to the foe's tokens, and health ±."""

    template_name = "table/foe_panel.html"

    def dispatch(self, request, *args, **kwargs):
        self.campaign_foe = get_object_or_404(
            CampaignFoe.objects.select_related("campaign", "foe"), pk=kwargs["pk"]
        )
        user = request.user
        if not (user.is_authenticated and self.campaign_foe.campaign.may_edit(user)):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["object"] = self.campaign_foe
        context["foe"] = self.campaign_foe.foe
        context["actions"] = self.campaign_foe.foe.foeaction_set.all()
        context["room_url"] = room_url(
            self.request, self.campaign_foe.campaign.ws_room_name
        )
        return context


class TableSourcesView(View):
    """Token candidates of the table's campaign for the GM's token picker."""

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_object_or_404(Table.objects.select_related("campaign"), pk=pk)
        if not table.is_gm(request.user):
            raise PermissionDenied
        return JsonResponse({"sources": token_sources(table.campaign)})


class DicePreferencesView(LoginRequiredMixin, View):
    """The current user's dice skin and effects as JSON.

    GET returns them (defaults when nothing is stored). POST takes a JSON
    object with ``skin`` and/or ``effects`` (``{event: effect}``, only the
    events to change) and returns the result. The CSRF middleware checks
    the POST (the table sends ``X-CSRFToken``).
    """

    http_method_names = ["get", "post"]
    raise_exception = True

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
        table = get_object_or_404(Table.objects.select_related("campaign"), pk=pk)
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
        return settings.TABLE_MAX_UPLOAD_MB * 1024 * 1024

    def too_large(self):
        return self.error(
            _("The file is larger than %(size)s MB.")
            % {"size": settings.TABLE_MAX_UPLOAD_MB},
            status=413,
        )

    def upload(self, request, table):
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

        content_type = (upload.content_type or "").split(";")[0].strip().lower()
        content = upload
        if content_type.startswith("image/"):
            kind = TableObject.KIND_IMAGE
            try:
                extension, width, height, content = prepare_image(upload)
            except UploadError as error:
                return self.error(str(error))
            scale = min(1, MAX_IMAGE_SIDE / max(width, height, 1))
            width, height = width * scale, height * scale
        elif content_type in MEDIA_EXTENSIONS:
            if not media_matches_type(upload, content_type):
                return self.error(_("The file content does not match its type."))
            kind = content_type.split("/")[0]
            extension = MEDIA_EXTENSIONS[content_type]
            width, height = DEFAULT_SIZES[kind]
        else:
            return self.error(_("Only images, videos and audio files are allowed."))

        top = table.tableobject_set.aggregate(top=Max("z"))["top"]
        obj = TableObject(
            table=table,
            kind=kind,
            name=posixpath.splitext(upload.name)[0][:120],
            # The client sends the drop point, so the object is centred on it.
            x=x - width / 2,
            y=y - height / 2,
            width=width,
            height=height,
            z=0 if top is None else top + 1,
            created_by=request.user,
        )
        if kind in DEFAULT_SIZES:
            obj.data = {"playback": protocol.default_playback()}
        # The stored name never comes from the client, so the file is always
        # served with the type that was checked here.
        with remove_files_on_error(), transaction.atomic():
            save_file(obj.file, f"{uuid.uuid4().hex}.{extension}", content)
        protocol.broadcast_upserted(obj, was_hidden=True)
        return JsonResponse(obj.as_dict(), status=201)

    @staticmethod
    def error(message, status=400):
        return JsonResponse({"error": message}, status=status)


class TableSceneImageView(TableUploadView):
    """GM upload of a scene's background image, or its removal.

    The image becomes the scene's own file (its ``url``), so it goes
    through the same checks as any upload and is deleted with the scene.
    POST ``scene`` (the scene's id) with ``file``, or with ``clear=1``.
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
                return self.error(_("Only images can be a scene background."))
            try:
                extension, _width, _height, content = prepare_image(upload)
            except UploadError as error:
                return self.error(str(error))
        with remove_files_on_error(), transaction.atomic():
            # Locked, so a concurrent websocket update can't save the old
            # file name back.
            scene = (
                TableObject.objects.select_for_update(of=("self",))
                .filter(
                    table=table, pk=self.scene_id(request), kind=TableObject.KIND_SCENE
                )
                .select_related("table")
                .first()
            )
            if scene is None:
                return self.error(_("Unknown scene."), status=404)
            old_file = scene.file.name
            if content is None:
                scene.file = ""
                scene.save()
            else:
                save_file(scene.file, f"{uuid.uuid4().hex}.{extension}", content)
        if old_file:
            scene.file.storage.delete(old_file)
        protocol.broadcast_upserted(scene, was_hidden=scene.hidden)
        return JsonResponse(scene.as_dict())

    @staticmethod
    def scene_id(request):
        try:
            return uuid.UUID(request.POST.get("scene", ""))
        except ValueError:
            return None


class TablePlotView(View):
    """The campaign plot's elements and locations for the GM's scene picker."""

    http_method_names = ["get"]

    def get(self, request, pk):
        table = get_object_or_404(Table.objects.select_related("campaign"), pk=pk)
        if not table.is_gm(request.user):
            raise PermissionDenied
        return JsonResponse({"plot": plot_scenes.plot_listing(table.campaign)})


class TableSceneCreateView(TableUploadView):
    """GM: add a scene centred on ``x``/``y``, or the nearest free spot.

    POST ``element`` and ``location`` of the campaign plot (the location's
    image becomes the background, the element's NPCs and foes hidden tokens
    inside), or an image ``file``, or neither for an empty scene. Answers
    201 with the scene; everything is broadcast.
    """

    def upload(self, request, table):
        try:
            x = float(request.POST.get("x", 0))
            y = float(request.POST.get("y", 0))
            protocol.clean_patch(table, {"x": x, "y": y}, protocol.TRANSFORM_FIELDS)
        except (ValueError, protocol.ProtocolError):
            return self.error(_("Invalid position."))
        image = None
        token_sources = []
        if request.POST.get("location"):
            try:
                element, location = plot_scenes.get_plot_location(
                    table.campaign,
                    request.POST.get("element"),
                    request.POST.get("location"),
                )
            except LookupError:
                return self.error(_("Unknown plot location."), status=404)
            name = location.name or element.name
            image = self.location_image(table, location)
        elif "file" in request.FILES:
            upload = request.FILES["file"]
            if upload.size > self.max_bytes():
                return self.too_large()
            content_type = (upload.content_type or "").split(";")[0].strip().lower()
            if not content_type.startswith("image/"):
                return self.error(_("Only images can be a scene background."))
            try:
                image = prepare_image(upload)
            except UploadError as error:
                return self.error(str(error))
            name = posixpath.splitext(upload.name)[0]
        else:
            name = _("Scene")
        with remove_files_on_error(), transaction.atomic():
            if request.POST.get("location"):
                # Inside the transaction: a CampaignFoe created for a foe of
                # the element is rolled back with the scene.
                token_sources = plot_scenes.element_sources(element, table.campaign)
            scene, tokens = plot_scenes.create_scene(
                table, request.user, name, x, y, image, token_sources
            )
        protocol.broadcast_upserted(scene, was_hidden=True)
        for token in tokens:
            protocol.broadcast_upserted(token, was_hidden=True)
        return JsonResponse(scene.as_dict(), status=201)

    @staticmethod
    def location_image(table, location):
        """The location's image through the upload pipeline, or None.

        A missing or unusable image doesn't stop the scene; it just has none.
        """
        if not location.image:
            return None
        try:
            with location.image.open("rb") as source:
                extension, width, height, content = prepare_image(source)
                # The content may be the source itself, which closes here.
                content.seek(0)
                return extension, width, height, ContentFile(content.read())
        except (OSError, UploadError):
            logger.warning(
                "Table %s: image of location %s not usable", table.pk, location.pk
            )
            return None
