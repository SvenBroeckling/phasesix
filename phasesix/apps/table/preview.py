"""The preview of a master plot's table: a read-only snapshot for whoever may
read the plot's chronicle (``Table.may_preview``).

The page gets the whole table at once, like the sandbox its demo scene: the
config holds every object, hidden and fogged ones and GM info included (the
chronicle's spoilers are for every visitor, see ``chronicle.may_see_spoilers``),
and nothing that reaches the server: no socket, no endpoint URL, no CSRF
token. What a visitor does stays on the page.
"""

from django.conf import settings
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import pgettext
from django.views.generic import TemplateView

from apps.plots.chronicle import world_chronicles
from apps.table import preferences, props, saved_views
from apps.table.brand import table_brand
from apps.table.labels import table_labels
from apps.table.models import Table, TableObject
from apps.table.sources import token_portrait_url
from apps.table.views import master_table_url
from apps.worlds import resolve

ROLE_PREVIEW = "preview"


def portraits(objects):
    """The whole image of every character, foe and pet token by token id, the
    hidden ones too: the preview has no portrait endpoint
    (``TablePortraitView`` answers the table's members only)."""
    urls = {}
    for obj in objects:
        if obj.kind != TableObject.KIND_TOKEN:
            continue
        url = token_portrait_url(obj)
        if url:
            urls[str(obj.pk)] = url
    return urls


def preview_config(request, table):
    """The table as its game master would receive it (``TableConsumer.send_state``),
    for a client that only shows it."""
    objects = list(table.tableobject_set.for_state())
    return {
        "table": table.as_dict(),
        # Nobody at the table: the visitor changes nothing, whoever they are.
        "me": {"user_id": None, "is_gm": False, "role": ROLE_PREVIEW},
        "objects": [obj.as_dict() for obj in objects],
        "portraits": portraits(objects),
        "props": list(props.state_props(table).values()),
        "looks": preferences.table_looks(table),
        "saved_views": saved_views.saved_views(table, request.user),
        "labels": {**table_labels(), "status.offline": pgettext("table", "Preview")},
        "prefs": preferences.preferences(request.user),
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
        self.table = get_object_or_404(
            Table.objects.openable().select_related("plot"), pk=kwargs["pk"]
        )
        # Like the chronicle pages: a plot the user may not read does not exist.
        if not self.table.may_preview(request.user):
            raise Http404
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
