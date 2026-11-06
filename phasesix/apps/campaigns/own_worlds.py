"""The world a new campaign is set in.

A core world comes with its world extension. Every other campaign has a world
of its own (``Campaign.world``): for the generic world extension (the default
world's, "Phase Six") one of the game master's worlds or a new one named after
the campaign; for a game master's world that brings its own rules
(Froeleikrfold) that world.

A community master world (``World.is_master_world``) is shared: every game
master who may use it (anyone for a public one, its creator and members for a
private one) sets their campaign in it, whether they start from the wizard or
from one of its master plots. Others may not start a campaign there; the
adopt links of its masters say so instead (``unusable_master_extension_ids``).
Core worlds, master worlds too, keep their campaigns without a world of their
own.
"""

from django.db.models import Q

from apps.rules.models import Extension
from apps.worlds import resolve
from apps.worlds.models import World


def generic_world_extension():
    """The world extension of campaigns in a world of their own, or None."""
    world = World.objects.filter(is_default=True).exclude(extension=None).first()
    return world.extension if world else None


def master_worlds(user):
    """The community master worlds a new campaign of ``user`` may be set in:
    the public ones and the user's own or shared ones."""
    usable = Q(visibility=World.Visibility.PUBLIC)
    if user.is_authenticated:
        usable |= Q(pk__in=World.objects.of_user(user).values("pk"))
    return World.objects.master().filter(usable, is_core=False, is_default=False)


def world_extensions(user):
    """The world extensions a new campaign of ``user`` may be set in: the core
    worlds', the generic one, those of the master worlds the user may use and
    those of the user's own worlds."""
    worlds = World.objects.filter(
        Q(is_core=True, is_active=True)
        | Q(is_default=True)
        | Q(created_by=user, is_core=False)
        | Q(pk__in=master_worlds(user).values("pk"))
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


def your_world_extension_ids(user):
    """The extensions of the worlds ``user`` made or was invited to."""
    return set(
        World.objects.of_user(user)
        .exclude(extension=None)
        .values_list("extension", flat=True)
    )


def own_rule_worlds(user):
    """The worlds of ``user`` that bring their own rules (an extension)."""
    return World.objects.filter(
        created_by=user, is_core=False, is_default=False, extension__isnull=False
    )


def fixed_own_world(extension, user):
    """The world that brings ``extension`` as its rules and a new campaign of
    ``user`` is set in: a master world the user may use or one of their own
    worlds; None."""
    return (
        (master_worlds(user) | own_rule_worlds(user))
        .filter(extension=extension)
        .order_by("pk")
        .first()
    )


def community_master_worlds():
    """Every community master world, whether active and public or not."""
    return World.objects.filter(is_master_world=True, is_core=False, is_default=False)


def unusable_master_extension_ids(user):
    """The world extensions of the master worlds ``user`` may not set a new
    campaign in: other users' private or inactive ones."""
    worlds = (
        community_master_worlds()
        .exclude(extension=None)
        .exclude(pk__in=master_worlds(user).values("pk"))
    )
    if user.is_authenticated:
        worlds = worlds.exclude(created_by=user)
    return set(worlds.values_list("extension", flat=True))


def may_start_campaign_in(extension, user):
    """Whether ``user`` may set a new campaign on ``extension``: not in another
    user's private or inactive master world."""
    return extension.pk not in unusable_master_extension_ids(user)


def own_worlds(user):
    """The worlds ``user`` made or was invited to, to set a new campaign in."""
    return (
        World.objects.of_user(user)
        .filter(is_default=False, extension=None)
        .order_by("name_de", "pk")
    )


def standalone_worlds(user):
    """The worlds of ``user`` (own or shared) that were not made for a
    campaign, offered as tiles on the wizard's world step."""
    return own_worlds(user).filter(created_for_campaign=False)


def create_own_world(name, user):
    """A new world of ``user`` for a new campaign, named ``name``, without an
    extension."""
    return World.objects.create_own(name, user, for_campaign=True)
