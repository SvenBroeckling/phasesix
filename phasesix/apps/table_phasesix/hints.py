"""What the GM's empty pickers say (``PhaseSixHost.empty_hints``, Taflor 1.1.0).

The token picker, the libraries and the prop picker are the GM's alone (Taflor refuses
them to everyone else), so only the GM gets hints. They name where the picker's things
come from and link the page where the GM adds them: the campaign page, the master plot
on the curators desk, the world for whoever may edit it, and the props' admin for staff.
"""

from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext as _
from taflor_server.host import ROLE_GM

from apps.table_phasesix import bridge
from apps.table_phasesix.providers.adventure import table_plot
from apps.table_phasesix.providers.tokens import KIND_CHARACTER
from apps.table_phasesix.providers.world import table_world


def hint(text, *links):
    """A hint as Taflor takes it: a text and the links that are there."""
    found = [{"url": url, "label": label} for url, label in links if url]
    return {"text": text, "links": found} if found else {"text": text}


def _master_plot_url(plot):
    from apps.table_phasesix.host import master_plot_url

    return master_plot_url(plot)


def token_hints(scope):
    """``tokens`` and ``tokenKinds``: where the tokens come from."""
    if scope.campaign is not None:
        campaign = (scope.campaign.get_absolute_url(), _("Campaign"))
        return {
            "tokens": hint(
                _(
                    "Tokens come from this campaign: its player characters with their "
                    "pets and vehicles, and the NPCs and foes of its plot."
                ),
                campaign,
            ),
            "tokenKinds": {
                KIND_CHARACTER: hint(
                    _(
                        "Player characters show up here once players join the "
                        "campaign with a character."
                    ),
                    campaign,
                )
            },
        }
    master = (_master_plot_url(scope.plot), _("Master plot"))
    return {
        "tokens": hint(
            _(
                "Tokens come from this master plot: its predefined characters, its NPCs "
                "with their vehicles, and its foes."
            ),
            master,
        ),
        "tokenKinds": {
            KIND_CHARACTER: hint(
                _("The predefined characters of the master plot show up here."),
                master,
            )
        },
    }


def adventure_hint(scope):
    """The adventure library's hint: the plot, or the campaign that has none yet."""
    plot = table_plot(scope)
    if plot is None:
        return hint(
            _("This campaign has no plot yet."),
            (scope.campaign.get_absolute_url(), _("Campaign")),
        )
    label = _("Master plot") if scope.is_master else _("Plot")
    return hint(
        _("The plot has no scenes, locations, handouts or foes yet."),
        (plot.get_editor_url(), label),
    )


def world_hint(table, user):
    """The world library's hint: its wiki, linked for whoever may edit the world."""
    world = table_world(table)
    if world is None:
        return hint(_("There is no world wiki for this table."))
    return hint(
        _("The wiki of %(world)s has no pages with a picture or a text yet.")
        % {"world": world.name},
        (world.get_absolute_url() if world.may_edit(user) else None, world.name),
    )


def props_hint(user):
    """The prop picker's hint: the props' admin, where staff set their extensions."""
    url = None
    if user.is_staff:
        try:
            url = reverse("admin:table_tableprop_changelist")
        except NoReverseMatch:
            url = None
    return hint(
        _("No 3D objects fit the world and epoch of this table yet."),
        (url, _("3D objects")),
    )


def empty_hints(request, table, role):
    """The hints of a table's empty pickers for ``role``: the GM's, else none."""
    scope = bridge.scope_of(table)
    if role != ROLE_GM or not (scope.campaign or scope.is_master):
        return {}
    return {
        **token_hints(scope),
        "libraries": {
            "adventure": adventure_hint(scope),
            "world": world_hint(table, request.user),
        },
        "props": props_hint(request.user),
    }
