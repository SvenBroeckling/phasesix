"""Master worlds: worlds that master plots can be set in.

Staff promote a user's world in place: it keeps its owner, members and
visibility, gets a world extension of its own, and the campaigns set in it
move onto that extension with their characters and plots.
"""

from django.apps import apps
from django.db import transaction
from django.utils.text import slugify

from apps.worlds.models import World


def may_promote(world):
    """Whether ``world`` can become a master world: an active user's world that
    is none yet (core worlds and the default world are master worlds)."""
    return (
        world.is_active
        and not world.is_core
        and not world.is_default
        and not world.is_master_world
    )


def campaigns_to_move(world):
    """The campaigns set in ``world`` that are not on its world extension yet."""
    campaigns = world.campaigns.all()
    if world.extension_id:
        campaigns = campaigns.exclude(world_extension=world.extension_id)
    return campaigns.order_by("name", "pk")


def _unique_identifier(world):
    Extension = apps.get_model("rules", "Extension")
    max_length = Extension._meta.get_field("identifier").max_length
    base = (slugify(world.slug or world.name) or "world")[:max_length]
    identifier = base
    if Extension.objects.filter(identifier=identifier).exists():
        suffix = f"-{world.pk}"
        identifier = base[: max_length - len(suffix)] + suffix
    return identifier


def _create_world_extension(world):
    """A new, active world extension named and described after ``world``."""
    from apps.campaigns.own_worlds import generic_world_extension
    from apps.plots.models import _copy_field_file

    Extension = apps.get_model("rules", "Extension")
    generic = generic_world_extension()
    extension = Extension(
        type=Extension.TYPE_WORLD,
        is_mandatory=False,
        is_active=True,
        identifier=_unique_identifier(world),
        fa_icon_class="fas fa-globe",
        currency_map=generic.currency_map if generic else None,
    )
    for lang in ("de", "en"):
        setattr(extension, f"name_{lang}", getattr(world, f"name_{lang}") or world.name)
        setattr(
            extension, f"description_{lang}", getattr(world, f"description_1_{lang}")
        )
    if world.image:
        try:
            extension.image = _copy_field_file(world.image)
        except OSError:
            # A missing image file only leaves the extension without one.
            pass
        else:
            extension.image_focal_x = world.image_focal_x
            extension.image_focal_y = world.image_focal_y
    extension.save()
    return extension


def _move_campaign(campaign, extension):
    """Set ``campaign`` on ``extension``, with its characters and its plot.

    The player characters take over the campaign's rules; the NPCs swap only
    their world extension and keep their other extensions.
    """
    Character = apps.get_model("characters", "Character")
    old = campaign.world_extension
    campaign.world_extension = extension
    fields = ["world_extension"]
    if extension.fixed_epoch_id:
        campaign.epoch_extension = extension.fixed_epoch
        fields.append("epoch_extension")
    campaign.save(update_fields=fields)
    if extension.fixed_extensions.exists():
        campaign.extensions.set(extension.fixed_extensions.all())
    campaign.apply_settings_to_characters(rules=True, currency=False)
    for npc in Character.objects.plot_characters_of(campaign):
        npc.extensions.remove(old)
        npc.extensions.add(extension)
    campaign.sync_plot_scope()


def promote_to_master_world(world):
    """Make ``world`` a master world, in place; returns the moved campaigns.

    A world without an extension gets a new one; an inactive extension is
    activated, as master plots and campaigns are set on it. The world is no
    longer one made for a campaign.
    """
    with transaction.atomic():
        world = World.objects.select_for_update().get(pk=world.pk)
        extension = world.extension
        if extension is None:
            extension = _create_world_extension(world)
        elif not extension.is_active:
            extension.is_active = True
            extension.save(update_fields=["is_active"])
        world.extension = extension
        world.is_master_world = True
        world.created_for_campaign = False
        world.save(
            update_fields=["extension", "is_master_world", "created_for_campaign"]
        )
        campaigns = list(campaigns_to_move(world))
        for campaign in campaigns:
            _move_campaign(campaign, extension)
        return campaigns


def world_dependents(world):
    """The master plots set in ``world`` and the campaigns of other game
    masters (neither its creator nor a member) set in it."""
    Plot = apps.get_model("plots", "Plot")
    masters = Plot.objects.none()
    if world.extension_id:
        masters = Plot.objects.templates().filter(world_extension=world.extension_id)
    authors = world.members.values("pk")
    campaigns = world.campaigns.exclude(created_by__in=authors)
    if world.created_by_id:
        campaigns = campaigns.exclude(created_by=world.created_by_id)
    return {
        "master_plots": list(masters.order_by("name", "pk")),
        "campaigns": list(campaigns.select_related("created_by").order_by("name")),
    }
