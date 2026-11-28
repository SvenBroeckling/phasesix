"""A world's fixed extensions count for everything set in it (BM3).

The user's decision (2026-11-28): the fixed extensions of a world (genre and
world extensions such as ``bodymod``, ``magic`` or ``potions``,
``Extension.fixed_extensions``) belong to every character, campaign and plot
of that world. The world's fixed epoch does not: characters and campaigns
keep the epochs they chose.

The stored ``extensions`` stay the one source of truth, so every reader
(``for_extensions(character.extensions)``, ``extension_enabled``, the
pickers, the MCP) works unchanged. ``complete_world_extensions`` adds what is
missing; the receivers in ``apps.characters.signals`` call it whenever a
character's, campaign's or plot's extensions, a campaign's or plot's world,
or a world's fixed extensions change, and migration
``characters.0046_complete_world_extensions`` filled in the old rows.

A character's world is each world extension among its extensions; a
campaign's and a plot's is ``world_extension``.
"""

from collections import defaultdict

from django.apps import apps


def _owners():
    """Per owner model, a function of owner ids (None: all) giving their
    ``(owner id, world extension id)`` pairs."""
    Character = apps.get_model("characters", "Character")
    Campaign = apps.get_model("campaigns", "Campaign")
    Plot = apps.get_model("plots", "Plot")

    def character_worlds(ids):
        rows = Character.extensions.through.objects.filter(extension__type="w")
        if ids is not None:
            rows = rows.filter(character_id__in=ids)
        return rows.values_list("character_id", "extension_id")

    def world_extension(model):
        def worlds(ids):
            rows = model.objects.all()
            if ids is not None:
                rows = rows.filter(pk__in=ids)
            return rows.values_list("pk", "world_extension_id")

        return worlds

    return {
        Character: character_worlds,
        Campaign: world_extension(Campaign),
        Plot: world_extension(Plot),
    }


def fixed_extension_ids(world_ids=None):
    """``{world extension id: {fixed extension id}}``; only genre/world
    extensions (type ``x``) count, not the fixed epoch."""
    Extension = apps.get_model("rules", "Extension")
    # The relation is symmetrical: keep the world -> extension direction.
    rows = Extension.fixed_extensions.through.objects.filter(
        from_extension__type="w", to_extension__type="x"
    )
    if world_ids is not None:
        rows = rows.filter(from_extension_id__in=world_ids)
    fixed = defaultdict(set)
    for world_id, extension_id in rows.values_list(
        "from_extension_id", "to_extension_id"
    ):
        fixed[world_id].add(extension_id)
    return fixed


def missing_world_extensions(model, ids=None):
    """``{owner id: {extension id}}`` of the fixed extensions of their worlds
    that ``model``'s owners (``ids``, or all) lack."""
    pairs = list(_owners()[model](ids))
    fixed = fixed_extension_ids({world_id for _owner, world_id in pairs})
    pairs = [(owner, world) for owner, world in pairs if fixed.get(world)]
    if not pairs:
        return {}
    through = model.extensions.through
    owner_field = f"{model._meta.model_name}_id"
    have = defaultdict(set)
    for owner, extension_id in through.objects.filter(
        **{f"{owner_field}__in": {owner for owner, _world in pairs}}
    ).values_list(owner_field, "extension_id"):
        have[owner].add(extension_id)
    missing = defaultdict(set)
    for owner, world in pairs:
        missing[owner] |= fixed[world] - have[owner]
    return {owner: ids for owner, ids in missing.items() if ids}


def complete_world_extensions(model, ids=None):
    """Add the fixed extensions of their worlds that ``model``'s owners
    (``ids``, or all) lack, in one insert; returns the number added.

    The insert sends no ``m2m_changed``, so it doesn't run the receivers
    again. An owner object held in memory keeps its prefetched extensions;
    ``complete_world_extensions_of`` refreshes one.
    """
    missing = missing_world_extensions(model, ids)
    through = model.extensions.through
    owner_field = f"{model._meta.model_name}_id"
    rows = [
        through(**{owner_field: owner, "extension_id": extension_id})
        for owner, extension_ids in missing.items()
        for extension_id in extension_ids
    ]
    through.objects.bulk_create(rows, ignore_conflicts=True)
    return len(rows)


def complete_world_extensions_of(owner):
    """Add the fixed extensions of its world that ``owner`` (a character,
    campaign or plot) lacks, through its own manager, so its cached
    extensions are fresh; returns the number added."""
    missing = missing_world_extensions(type(owner), [owner.pk]).get(owner.pk)
    if not missing:
        return 0
    owner.extensions.add(*missing)
    owner.__dict__.pop("extension_enabled", None)
    return len(missing)
