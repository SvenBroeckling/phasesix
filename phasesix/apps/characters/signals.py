"""Keep the fixed extensions of a world on everything set in it (BM3,
``apps.characters.world_extensions``).

Characters get their extensions on many paths (creation, campaign settings,
plot NPCs, copies, the MCP, the curators' desk, a world change); rather than
each path adding the world's fixed extensions, these receivers complete the
set after every change:

- a character's, campaign's or plot's extensions change (also from the
  extension's side): the owners get back what they lack;
- a campaign or plot is saved with its world: it gets the new world's;
- a world gets a fixed extension: everything in that world gets it.

A fixed extension removed from a world stays on what already has it.
"""

from django.db.models.signals import m2m_changed, post_save

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.characters.world_extensions import (
    complete_world_extensions,
    complete_world_extensions_of,
)
from apps.plots.models import Plot
from apps.rules.models import Extension

OWNERS = (Character, Campaign, Plot)
CHANGES = ("post_add", "post_remove", "post_clear")


def owner_extensions_changed(sender, instance, action, reverse, model, pk_set, **kw):
    if action not in CHANGES:
        return
    if not reverse:
        complete_world_extensions_of(instance)
    elif pk_set:
        # ``extension.character_set.add(...)``: ``model`` is the owner model.
        complete_world_extensions(model, pk_set)


def world_saved(sender, instance, created, update_fields=None, raw=False, **kwargs):
    if raw or (update_fields is not None and "world_extension" not in update_fields):
        return
    complete_world_extensions_of(instance)


def fixed_extensions_changed(sender, instance, action, pk_set, **kwargs):
    if action != "post_add" or not pk_set:
        return
    # Symmetrical: sent once from each side; complete the worlds among both.
    worlds = set(
        Extension.objects.filter(pk__in={instance.pk, *pk_set}, type="w").values_list(
            "pk", flat=True
        )
    )
    if not worlds:
        return
    owned = {
        Character: Character.objects.filter(extensions__in=worlds),
        Campaign: Campaign.objects.filter(world_extension__in=worlds),
        Plot: Plot.objects.filter(world_extension__in=worlds),
    }
    for model, owners in owned.items():
        complete_world_extensions(model, owners.values("pk"))


def connect():
    for model in OWNERS:
        m2m_changed.connect(
            owner_extensions_changed,
            sender=model.extensions.through,
            dispatch_uid=f"world-extensions-{model._meta.label}",
        )
    for model in (Campaign, Plot):
        post_save.connect(
            world_saved,
            sender=model,
            dispatch_uid=f"world-extensions-saved-{model._meta.label}",
        )
    m2m_changed.connect(
        fixed_extensions_changed,
        sender=Extension.fixed_extensions.through,
        dispatch_uid="world-extensions-fixed",
    )
