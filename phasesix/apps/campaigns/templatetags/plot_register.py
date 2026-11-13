"""The plot register's groups (``campaigns/plot/_register.html``).

The register renders ``content.groups`` (``PlotContent.groups``): an ordered
list of dicts ``{kind, title, items, unassigned, count, create_url,
create_in, hint}``. ``items`` are the entries used in scenes, ``unassigned``
the plot's entries no scene uses (game master only). Entries in
``unassigned`` and lore items carry ``delete_url`` (a modal, or None); lore
items carry ``edit_url`` (a modal). ``create_url`` is None when the viewer may
not create; ``create_in`` says whether it opens in the right sidebar or a
modal.

TEMPORARY: until ``PlotContent`` provides ``groups``, ``register_groups``
builds them from its older keys (``_legacy_groups``). Delete this module and
the ``{% register_groups %}`` line in ``_register.html`` once it does.
"""

from django import template
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

register = template.Library()


@register.simple_tag(takes_context=True)
def register_groups(context):
    content = context.get("content")
    if content is None:
        return []
    groups = getattr(content, "groups", None)
    if groups is not None:
        return groups
    return _legacy_groups(
        content,
        context.get("plot"),
        context.get("campaign"),
        bool(context.get("can_edit")),
    )


def _group(
    kind, title, items, unassigned=(), create_url=None, create_in="sidebar", hint=""
):
    items, unassigned = list(items), list(unassigned)
    return {
        "kind": kind,
        "title": title,
        "items": items,
        "unassigned": unassigned,
        "count": len(items) + len(unassigned),
        "create_url": create_url,
        "create_in": create_in,
        "hint": hint,
    }


def _legacy_groups(content, plot, campaign, can_edit):
    from apps.plots.models import HOLDING_ELEMENT_NAME

    if plot is None:
        return []
    target = content.add_target if can_edit else None
    holding_id = (
        target.id
        if target is not None
        and target.parent_id is None
        and target.name == HOLDING_ELEMENT_NAME
        else None
    )

    def split(kind, items):
        """Entries only the hidden holding element links count as unassigned."""
        if holding_id is None:
            return items, []
        linked, unassigned = [], []
        for item in items:
            if set(item.element_ids) <= {holding_id}:
                item.delete_url = reverse(
                    "plots:remove_plot_element_link_modal",
                    kwargs={"pk": holding_id, "kind": kind, "object_pk": item.id},
                )
                unassigned.append(item)
            else:
                linked.append(item)
        return linked, unassigned

    def add_url(view_name, **kwargs):
        return reverse(view_name, kwargs=kwargs) if can_edit else None

    def target_url(view_name, key="pk"):
        return reverse(view_name, kwargs={key: target.id}) if target else None

    groups = []
    if (can_edit and not campaign) or content.pregens:
        groups.append(
            _group(
                "pregen",
                _("Predefined characters"),
                content.pregens,
                create_url=add_url("plots:create_pregen", plot_pk=plot.id),
                hint=_(
                    "Players choose one of these when they join a campaign with this plot."
                ),
            )
        )

    npcs, unassigned_npcs = split("npc", content.npcs)
    for npc in content.unassigned_npcs:
        npc.delete_url = reverse(
            "plots:delete_unassigned_npc_modal",
            kwargs={"plot_pk": plot.id, "pk": npc.id},
        )
    groups.append(
        _group(
            "npc",
            _("NPCs"),
            npcs,
            [*unassigned_npcs, *content.unassigned_npcs],
            create_url=target_url("plots:select_plot_npc"),
        )
    )
    for kind, title, items, view_name, key in (
        ("foe", _("Foes"), content.foes, "plots:select_plot_foe", "pk"),
        (
            "location",
            _("Locations"),
            content.locations,
            "plots:create_location",
            "plot_element_pk",
        ),
        (
            "handout",
            _("Handouts"),
            content.handouts,
            "plots:create_handout",
            "plot_element_pk",
        ),
    ):
        linked, unassigned = split(kind, items)
        groups.append(
            _group(
                kind, title, linked, unassigned, create_url=target_url(view_name, key)
            )
        )

    if can_edit and not campaign:
        groups.append(_lore_items_group(plot))
    return groups


def _lore_items_group(master):
    from apps.curators_desk.lore import lore_type

    model = lore_type("item")[0]
    items = sorted(
        master.lore().get(model, model.objects.none()),
        key=lambda item: str(item).casefold(),
    )
    for item in items:
        kwargs = {"pk": master.id, "object_type": "item", "lore_pk": item.pk}
        item.edit_url = reverse("curators_desk:update_master_plot_lore", kwargs=kwargs)
        item.delete_url = reverse(
            "curators_desk:delete_master_plot_lore", kwargs=kwargs
        )
        item.element_ids = []
        item.is_visible = True
    return _group(
        "item",
        _("Items"),
        items,
        create_url=reverse(
            "curators_desk:create_master_plot_lore",
            kwargs={"pk": master.id, "object_type": "item"},
        ),
        create_in="modal",
    )
