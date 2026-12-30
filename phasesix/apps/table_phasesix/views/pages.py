"""PhaseSix's pages around the Taflor table page: a campaign's tables, opening and
creating them, a master plot's table and its read-only preview, and the "Try the table"
sandbox.

Tables are created through ``api.create_table`` in the campaign's or plot's game
(``bridge.game_for``); ``PhaseSixHost.table_created`` lays out what a new table starts with.
The views keep the token sources' states (``remembered_states``) until the new tokens have
been sent after the commit, which resolves each of them again.
The table page itself is Taflor's (``table:detail``, and ``curators_desk:master_table``
for a master plot's staff); ``PhaseSixHost.table_page_redirect`` sends a master plot's table
there or to its preview.
"""

from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from django.views.generic import TemplateView, View
from taflor_server import api

from apps.campaigns.models import Campaign
from apps.plots.models import Plot
from apps.table_phasesix import brand, bridge, sandbox
from apps.table_phasesix.host import (
    master_plot_url,
    master_table_url,
    may_preview,
    showcase_image_url,
)
from apps.table_phasesix.providers import tokens as sources
from apps.table_phasesix.providers.tokens import remembered_states
from phasesix.transactions import atomic_without_cache


def table_url(table):
    """The table page (``/table/<id>/``, unchanged for bookmarks and MCP links)."""
    return reverse("table:detail", kwargs={"pk": table.pk})


def table_name(text):
    """``text`` cut to the length of a table's name, for a table named after its
    campaign or plot."""
    # The core names no constant for it; ``name`` is a stable field to read (api.md).
    return text[: bridge.table_model()._meta.get_field("name").max_length]


class TableForm(forms.Form):
    name = forms.CharField(
        label=pgettext("table", "Name"),
        max_length=bridge.table_model()._meta.get_field("name").max_length,
    )


def get_campaign(slug):
    campaign = Campaign.objects.filter(slug=slug).order_by("pk").first()
    if campaign is None:
        raise Http404
    return campaign


class TableListView(TemplateView):
    """A campaign's tables, for its GM, its players and the viewers of a world viewable
    campaign. The GM creates more here."""

    template_name = "table_phasesix/table_list.html"

    def dispatch(self, request, *args, **kwargs):
        self.campaign = get_campaign(kwargs["campaign_slug"])
        user = request.user
        self.is_gm = user.is_authenticated and self.campaign.may_edit(user)
        if not self.campaign.may_view(user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        archived = bridge.archived_game(self.campaign)
        context["campaign"] = self.campaign
        # An archived game's tables don't open: they are listed without a link.
        context["tables"] = [
            (table, None if archived else table_url(table))
            for table in bridge.tables_of(self.campaign)
        ]
        context["archived"] = archived is not None
        context["is_gm"] = self.is_gm
        if self.is_gm and archived is not None:
            context["manage_url"] = bridge.game_screen_url(archived)
        elif self.is_gm:
            context.setdefault("form", TableForm())
        return context


class TableCreateView(TableListView):
    """The GM names a new table of the campaign and lands on it."""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        if not self.is_gm:
            raise PermissionDenied
        if bridge.archived_game(self.campaign) is not None:
            # No new table in an archived game: it wouldn't open either.
            return redirect("table:list", campaign_slug=self.campaign.slug)
        form = TableForm(request.POST)
        if form.is_valid():
            try:
                with (
                    remembered_states(),
                    api.remove_files_on_error(),
                    atomic_without_cache(),
                ):
                    # Locking the campaign row serializes a double submit, so the first
                    # one creates the campaign's game and the second one finds it (in
                    # the database: the cache may not know it yet).
                    Campaign.objects.select_for_update().filter(
                        pk=self.campaign.pk
                    ).first()
                    table = api.create_table(
                        bridge.game_for(self.campaign),
                        form.cleaned_data["name"],
                        request.user,
                    )
            except ValidationError as error:
                form.add_error("name", error)
            else:
                return redirect(table_url(table))
        return self.render_to_response(self.get_context_data(form=form), status=400)


class TableOpenView(View):
    """Open the campaign's newest table, creating the first one if there is none.

    The "Open campaign table" button posts here, for the GM and the players.
    Viewers of a world viewable campaign open its newest table but never create
    one; without a table they land on the (empty) table list. While the game is
    archived, everyone lands on the table list.
    """

    http_method_names = ["post"]

    def post(self, request, campaign_slug):
        campaign = get_campaign(campaign_slug)
        user = request.user
        if bridge.archived_game(campaign) is not None:
            # Its tables don't open and it gets no new one: the list says it is archived.
            if not campaign.may_view(user):
                raise PermissionDenied
            return redirect("table:list", campaign_slug=campaign.slug)
        if not campaign.is_participant(user):
            if not campaign.may_view(user):
                raise PermissionDenied
            table = bridge.newest_table(campaign)
            if table is None:
                return redirect("table:list", campaign_slug=campaign.slug)
            return redirect(table_url(table))
        with remembered_states(), api.remove_files_on_error(), atomic_without_cache():
            # Locking the campaign row serializes concurrent clicks, so only the
            # first one creates a game and a table and the others open it (read from
            # the database: the cache may not know them yet).
            Campaign.objects.select_for_update().filter(pk=campaign.pk).first()
            table = bridge.newest_table(campaign)
            if table is None:
                table = api.create_table(
                    bridge.game_for(campaign), table_name(campaign.name), user
                )
        return redirect(table_url(table))


class MasterTableCreateView(View):
    """Staff: open the master plot's table, creating an empty one if it has none.

    The master table is edited like a campaign table, without players; a
    campaign that adopts the plot gets a copy. While the plot's game is archived, staff
    land on the master plot's editor, which says so.
    """

    http_method_names = ["post"]

    def post(self, request, pk):
        plot = get_object_or_404(Plot.objects.templates(), pk=pk)
        if not request.user.is_authenticated or not plot.may_edit(request.user):
            raise PermissionDenied
        if bridge.archived_game(plot) is not None:
            # Its table doesn't open and it gets no new one, as in TableOpenView.
            return redirect(master_plot_url(plot))
        with api.remove_files_on_error(), atomic_without_cache():
            # Locking the plot row serializes concurrent clicks, like TableOpenView.
            Plot.objects.select_for_update().filter(pk=plot.pk).first()
            table = bridge.newest_table(plot)
            if table is None:
                table = api.create_table(
                    bridge.game_for(plot), table_name(plot.name), request.user
                )
        return redirect(master_table_url(plot, table))


# -- the preview of a master plot's table ----------------------------------------------------


def previewable_table(user, pk):
    """The master plot's table ``pk`` if ``user`` may preview it, else 404: like
    the chronicle pages, a plot the user may not read does not exist."""
    table = get_object_or_404(bridge.table_model(), pk=pk)
    scope = bridge.scope_of(table)
    if not may_preview(scope, user):
        raise Http404
    return table, scope.plot


def chronicle_url(plot, user):
    """Where ``user`` reads the plot's chronicle: its world's chronicle page if
    the plot is one of a world they may view, else the library page."""
    from apps.plots.chronicle import world_chronicles
    from apps.worlds import resolve

    world = resolve.plot_world(plot)
    if (
        world is not None
        and world.slug
        and world.may_view(user)
        and world_chronicles(world, user).filter(pk=plot.pk).exists()
    ):
        return reverse(
            "world:chronicle", kwargs={"world_slug": world.slug, "pk": plot.pk}
        )
    return reverse("plots:library_plot", kwargs={"pk": plot.pk})


def local_path(url):
    """``url`` if it is a path on this site, else None."""
    if (
        url
        and url.startswith("/")
        and url_has_allowed_host_and_scheme(url, allowed_hosts=None)
    ):
        return url
    return None


def preview_portrait_template(table):
    """The preview's portrait endpoint with ``{id}`` for the token."""
    sample = "00000000-0000-0000-0000-000000000000"
    return reverse(
        "table:preview_portrait", kwargs={"pk": table.pk, "object_id": sample}
    ).replace(f"/{sample}/", "/{id}/")


class TablePreviewView(TemplateView):
    """Look at a master plot's table without taking part or changing anything.

    The page gets the whole table at once (``api.preview_config``): every object, hidden and
    fogged ones and GM info included, as its game master sees it. So only whoever may read
    the plot's chronicle gets it (``host.may_preview``, ``Plot.objects.available_to``), as
    before the switch: the chronicle's spoilers are for every reader. The spoiler switch
    hides them on screen. The config has no socket, no CSRF token and no endpoint but the
    one that reads a token's portrait, so nothing a visitor does reaches the server.

    While the plot's game is archived its table doesn't open, the preview neither: the
    visitor goes back to the chronicle, which offers no preview then.
    """

    template_name = "table_phasesix/preview.html"

    def dispatch(self, request, *args, **kwargs):
        self.table, self.plot = previewable_table(request.user, kwargs["pk"])
        if bridge.archived_game(self.plot) is not None:
            return redirect(self.back_url())
        return super().dispatch(request, *args, **kwargs)

    def back_url(self):
        """The chronicle page the visitor came from (it passes its own address), else the
        plot's chronicle."""
        return local_path(self.request.GET.get("back")) or chronicle_url(
            self.plot, self.request.user
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        table, plot, user = self.table, self.plot, self.request.user
        context["table"] = table
        context["plot"] = plot
        context["config"] = api.preview_config(
            self.request,
            table,
            portrait_url=preview_portrait_template(table),
            skin=brand.game_skin(self.request, table.game),
            labels={"status.offline": pgettext("table", "Preview")},
        )
        context["back_url"] = self.back_url()
        if plot.may_edit(user):
            context["master_table_url"] = master_table_url(plot, table)
        return context


def portrait_owner(record):
    """Whose whole image a token's portrait shows: the vehicle of a character's vehicle,
    else the record itself."""
    from apps.characters.models import CharacterVehicle

    if isinstance(record, CharacterVehicle):
        return record.vehicle
    return record


class TablePreviewPortraitView(View):
    """The whole image of a token of a previewed table, hidden tokens too.

    GET returns ``{image_url: url|null}``, like the table page's portraits, which answer
    the members of a table only. Whoever may preview the table sees all of it, so every
    token of this table has its portrait here. It is read when a portrait opens: the
    snapshot would have to render the image of every token before the page shows.
    """

    http_method_names = ["get"]

    def get(self, request, pk, object_id):
        table, plot = previewable_table(request.user, pk)
        if bridge.archived_game(plot) is not None:
            raise Http404
        token = (
            bridge.object_model()
            .objects.filter(table=table, kind=api.KIND_TOKEN, pk=object_id)
            .first()
        )
        if token is None:
            return JsonResponse({"error": _("Token not found.")}, status=404)
        ref = api.source_of(token)
        record = bridge.record_of(ref) if ref is not None else None
        image_url = (
            showcase_image_url(
                portrait_owner(record), sources.table_reader(bridge.scope_of(table))
            )
            if record
            else None
        )
        return JsonResponse({"image_url": image_url})


# -- the "Try the table" sandbox --------------------------------------------------------------


class SandboxView(TemplateView):
    """Try the table without an account: Taflor's sea cave demo with PhaseSix characters
    and foes as tokens (``sandbox.scene``), on the brand's skin.

    The table lives in the browser (Taflor's ``SandboxSync``): the config has no endpoint,
    socket or CSRF token, so nothing a visitor does reaches the server, and the view reads
    nothing from the database. The visitor plays the game master, ``?as=player`` a player.
    """

    template_name = "table_phasesix/sandbox.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        as_player = request.GET.get("as") == "player"
        config = api.offline_config(
            request.user,
            skin=brand.table_skin(request),
            labels={"status.offline": pgettext("table", "Sandbox")},
        )
        config.update(sandbox.scene(as_player))
        context["config"] = config
        context["as_player"] = as_player
        if request.user.is_authenticated:
            context["cta_url"] = reverse("campaigns:create")
            context["cta_label"] = _("Start a campaign")
            context["cta_short"] = _("New campaign")
        else:
            context["cta_url"] = reverse("django_registration_register")
            context["cta_label"] = _("Sign up to play for real")
            context["cta_short"] = pgettext("short navigation button", "Sign up")
        return context
