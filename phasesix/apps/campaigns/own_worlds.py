"""The world a new campaign is set in.

A core world comes with its world extension. Every other campaign has a world
of its own (``Campaign.world``): for the generic world extension (the default
world's, "Phase Six") one of the game master's worlds or a new one named after
the campaign; for a game master's world that brings its own rules
(Froeleikrfold) that world.
"""

from django.db.models import Q

from apps.rules.models import Extension
from apps.worlds import resolve
from apps.worlds.models import World
from apps.worlds.unique_slugify import unique_slugify


def generic_world_extension():
    """The world extension of campaigns in a world of their own, or None."""
    world = World.objects.filter(is_default=True).exclude(extension=None).first()
    return world.extension if world else None


def world_extensions(user):
    """The world extensions a new campaign of ``user`` may be set in: the core
    worlds', the generic one and those of the user's own worlds."""
    worlds = World.objects.filter(
        Q(is_core=True, is_active=True)
        | Q(is_default=True)
        | Q(created_by=user, is_core=False)
    )
    return (
        Extension.objects.selectable(Extension.TYPE_WORLD)
        .filter(world__in=worlds)
        .distinct()
        .order_by("ordering", "pk")
    )


def is_own_world_extension(extension):
    """Whether a campaign of ``extension`` gets a world of its own."""
    world = resolve.extension_world(extension.pk)
    return world is None or not world.is_core


def own_rule_worlds(user):
    """The worlds of ``user`` that bring their own rules (an extension)."""
    return World.objects.filter(
        created_by=user, is_core=False, is_default=False, extension__isnull=False
    )


def fixed_own_world(extension, user):
    """The game master's world that brings ``extension`` as its rules, or None."""
    return own_rule_worlds(user).filter(extension=extension).order_by("pk").first()


def own_worlds(user):
    """The worlds ``user`` made for their campaigns, to set a new one in."""
    return World.objects.filter(
        created_by=user, is_core=False, is_default=False, extension=None
    ).order_by("name_de", "pk")


def create_own_world(name, user):
    """A new world of ``user``, named ``name``, without an extension."""
    world = World(
        name_de=name,
        name_en=name,
        brand_name_de=name[:80],
        brand_name_en=name[:80],
        created_by=user,
    )
    unique_slugify(world, name)
    world.save()
    return world
