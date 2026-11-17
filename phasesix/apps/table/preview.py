"""The preview of a master plot's table: a read-only snapshot for whoever may
read the plot's chronicle (``Table.may_preview``).

The page gets the whole table at once, like the sandbox its demo scene: the
config holds every object, hidden and fogged ones and GM info included (the
chronicle's spoilers are for every visitor, see ``chronicle.may_see_spoilers``),
and nothing that changes anything on the server: no socket, no CSRF token and
no endpoint but the one that reads a token's portrait. What a visitor does
stays on the page.
"""

import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from django.views.generic import TemplateView, View

from apps.plots.chronicle import world_chronicles
from apps.table import preferences, props, saved_views
from apps.table.brand import table_brand
from apps.table.labels import table_labels
from apps.table.models import Table, TableObject
from apps.table.sources import token_portrait_url
from apps.table.views import master_table_url
from apps.worlds import resolve

ROLE_PREVIEW = "preview"


def previewable_table(user, pk):
    """The master plot's table ``pk`` if ``user`` may preview it, else 404: like
    the chronicle pages, a plot the user may not read does not exist."""
    table = get_object_or_404(Table.objects.openable().select_related("plot"), pk=pk)
    if not table.may_preview(user):
        raise Http404
    return table


def gm_user_ids(objects):
    """The staff who placed markers on a master plot's table: its game masters,
    as far as the page shows them. (On the table itself each of them sees
    their own markers as the game master's.)"""
    creators = {
        obj.created_by_id
        for obj in objects
        if obj.kind == TableObject.KIND_MARKER and obj.created_by_id
    }
    staff = get_user_model().objects.filter(pk__in=creators, is_staff=True)
    return sorted(staff.values_list("pk", flat=True))


def preview_config(request, table):
    """The table as its game master would receive it (``TableConsumer.send_state``),
    for a client that only shows it."""
    objects = list(table.tableobject_set.for_state())
    return {
        "table": table.as_dict(),
        # Nobody at the table: the visitor changes nothing, whoever they are.
        "me": {"user_id": None, "is_gm": False, "role": ROLE_PREVIEW},
        "objects": [obj.as_dict() for obj in objects],
        # Read when a portrait opens, like the table page's ``portrait_url``.
        "portrait_url": reverse(
            "table:preview_portrait",
            kwargs={"pk": table.pk, "object_id": uuid.UUID(int=0)},
        ).replace("/00000000-0000-0000-0000-000000000000/", "/{id}/"),
        "props": list(props.state_props(table).values()),
        # Nobody acts here, so the staff (the table's other GMs) are left out.
        "looks": preferences.table_looks(table, staff=False),
        "saved_views": saved_views.saved_views(table, request.user),
        # Whose markers the saved views popup lists as the game master's.
        "gm_user_ids": gm_user_ids(objects),
        "labels": {**table_labels(), "status.offline": pgettext("table", "Preview")},
        "debug": settings.DEBUG,
    }


def chronicle_url(plot, user):
    """Where ``user`` reads the plot's chronicle: its world's chronicle page if
    the plot is one of a world they may view, else the library page."""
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


class TablePreviewView(TemplateView):
    """Look at a master plot's table without taking part or changing anything."""

    template_name = "table/preview.html"

    def dispatch(self, request, *args, **kwargs):
        self.table = previewable_table(request.user, kwargs["pk"])
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plot = self.table.plot
        context["table"] = self.table
        context["plot"] = plot
        context["table_brand"] = table_brand(self.request)
        context["config"] = preview_config(self.request, self.table)
        # The chronicle page the visitor came from passes its own address.
        context["back_url"] = local_path(self.request.GET.get("back")) or chronicle_url(
            plot, self.request.user
        )
        if plot.may_edit(self.request.user):
            context["master_table_url"] = master_table_url(self.table)
        return context


class TablePreviewPortraitView(View):
    """The whole image of a token of a previewed table, hidden tokens too.

    GET returns {image_url: url|null}, like ``TablePortraitView``, which
    answers the members of a table only and stays as it is. Whoever may
    preview the table sees all of it, so every token of this table has its
    portrait here. It is read when a portrait opens: the snapshot would have
    to render the image of every token before the page shows.
    """

    http_method_names = ["get"]

    def get(self, request, pk, object_id):
        table = previewable_table(request.user, pk)
        token = (
            table.tableobject_set.filter(kind=TableObject.KIND_TOKEN, pk=object_id)
            .select_related("character", "foe", "character_foe__foe")
            .first()
        )
        if token is None:
            return JsonResponse({"error": _("Token not found.")}, status=404)
        return JsonResponse({"image_url": token_portrait_url(token)})
