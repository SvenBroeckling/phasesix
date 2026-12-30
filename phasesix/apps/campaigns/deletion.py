"""Deleting a campaign with everything that is only the campaign's.

``delete_campaign`` removes, in one transaction:

- the campaign's plot copy with its chapters, scenes, NPCs and the handouts
  and locations only it uses (``Plot.delete_with_content``),
- the campaign's virtual tables with their files (its Taflor game, ``table_links``),
- the campaign's homebrew that nothing outside the campaign uses,
- the dice and game log (``Roll`` cascades) and the campaign itself.

Player characters stay: ``Character.campaign`` is ``SET_NULL``, so they are
only detached. Master plots stay too; a master that came from the campaign
only loses the record of its source (``homebrew_campaign`` is ``SET_NULL``).

Homebrew a character made in the campaign (``homebrew_character`` set) stays
that character's. Campaign homebrew that something outside the campaign still
uses is kept, as deleting it would cascade into that (a homebrew lineage
would delete the player characters of that lineage, gear would vanish from
their sheets): a character that uses it becomes its owner, anything else
(a master plot's foe, another recipe's ingredient) keeps it without an owner.
"""

from django.apps import apps
from django.db import transaction
from django.db.models import Case, IntegerField, Value, When

from apps.homebrew.models import HomebrewModel, has_lore
from apps.plots.lore import CHILD_ROWS, child_models
from apps.table_phasesix import bridge
from phasesix.transactions import atomic_without_cache


def delete_campaign(campaign):
    """Delete ``campaign`` and what only it uses (see the module docstring).

    Returns how many homebrew objects went with it. The campaign row is
    locked first, so a second request for the same campaign waits and then
    finds nothing left to delete.
    """
    from apps.campaigns.models import Campaign
    from apps.plots.models import Plot

    # What uses the homebrew is read after the lock, so not from the cache.
    with atomic_without_cache():
        campaign = Campaign.objects.select_for_update().filter(pk=campaign.pk).first()
        if campaign is None:
            return 0
        plot = Plot.objects.filter(campaign=campaign).first()
        if plot is not None:
            plot.delete_with_content()
        # Before the homebrew: tokens on these tables do not keep a foe.
        # A queryset delete is fine (Taflor G15): files go after the commit.
        bridge.tables_of(campaign).delete()
        deleted = _release_homebrew(campaign)
        campaign.delete()
    return deleted


class _RolledBack(Exception):
    def __init__(self, count):
        self.count = count


def deleted_homebrew_count(campaign):
    """How many homebrew objects ``delete_campaign`` would delete.

    Runs it and rolls it back. Its side effects (files, broadcasts) wait for
    the commit, so nothing of it is left.
    """
    try:
        with transaction.atomic():
            raise _RolledBack(delete_campaign(campaign))
    except _RolledBack as rolled_back:
        return rolled_back.count


def homebrew_models():
    """Concrete models with campaign homebrew, without plots and child rows.

    A ``Plot`` only records its source campaign, and child models (a foe's
    actions) go with their parents.
    """
    from apps.plots.models import Plot

    children = child_models()
    return [
        model
        for model in apps.get_models()
        if issubclass(model, HomebrewModel)
        and model is not Plot
        and model not in children
    ]


def deletable_homebrew(campaign, model):
    """The campaign's own homebrew of ``model``: not a character's, not lore."""
    queryset = model.objects.filter(
        is_homebrew=True, homebrew_campaign=campaign, homebrew_character__isnull=True
    )
    if has_lore(model):
        queryset = queryset.filter(homebrew_plot__isnull=True)
    return queryset


def _child_relations(model):
    """``{child model: parent field}`` of the rows ``CHILD_ROWS`` copies with ``model``."""
    accessors = CHILD_ROWS.get(model._meta.label_lower, ())
    return {
        relation.related_model: relation.field
        for relation in model._meta.related_objects
        if relation.get_accessor_name() in accessors
    }


def _release_homebrew(campaign):
    """Delete the campaign's unused homebrew, hand used homebrew to its users.

    Returns how many objects were deleted, child rows not counted.
    """
    candidates = {
        model: set(deletable_homebrew(campaign, model).values_list("pk", flat=True))
        for model in homebrew_models()
    }
    children = {}
    for model in candidates:
        for child, parent_field in _child_relations(model).items():
            children[child] = (model, parent_field)

    # What stays in use keeps what it links in use: repeat until stable.
    changed = True
    while changed:
        changed = False
        for model, ids in candidates.items():
            used = _used_from_outside(model, ids, candidates, children, campaign)
            if used:
                ids -= used
                changed = True

    for model, ids in candidates.items():
        own = deletable_homebrew(campaign, model)
        _give_to_users(
            model, set(own.exclude(pk__in=ids).values_list("pk", flat=True)), campaign
        )
        own.filter(pk__in=ids).delete()
    return sum(len(ids) for ids in candidates.values())


def _used_from_outside(model, ids, candidates, children, campaign):
    """The pks among ``ids`` that rows outside the deleted homebrew link."""
    from apps.campaigns.models import Campaign, CampaignRecipe

    if not ids:
        return set()
    own_children = _child_relations(model)
    used = set()
    for relation in model._meta.related_objects:
        if relation.related_model in own_children:
            continue  # Its own child rows go with it.
        if relation.many_to_many:
            if not relation.through._meta.auto_created:
                continue  # The through model has its own foreign key relation.
            source = relation.related_model
            lookup = relation.field.name
        else:
            source = relation.related_model
            lookup = relation.field.name
            if lookup == "copied_from":
                continue  # Copies elsewhere only record their original.
        rows = source._default_manager.filter(**{f"{lookup}__in": ids})
        if source in candidates:
            rows = rows.exclude(pk__in=candidates[source])
        if source in children:
            parent, parent_field = children[source]
            rows = rows.exclude(**{f"{parent_field.name}__in": candidates[parent]})
        if source is Campaign:
            rows = rows.exclude(pk=campaign.pk)
        if source is CampaignRecipe:
            rows = rows.exclude(campaign=campaign)
        used.update(rows.values_list(lookup, flat=True))
    return used & ids


def _give_to_users(model, kept_ids, campaign):
    """Make a character that uses each of ``kept_ids`` its owner.

    The campaign's own characters come first, then the oldest. Homebrew
    child rows (a foe's actions) follow their parent. What no character uses
    loses its campaign with ``homebrew_campaign``'s ``SET_NULL``.
    """
    from apps.characters.models import Character

    if not kept_ids:
        return
    owners = {}
    for pk, character_id in _character_users(model, kept_ids):
        owners.setdefault(pk, set()).add(character_id)
    order = {
        character.pk: (character.campaign_id != campaign.pk, character.pk)
        for character in Character.objects.filter(
            pk__in={c for ids in owners.values() for c in ids}
        ).only("pk", "campaign_id")
    }
    owner_of = {pk: min(ids, key=order.__getitem__) for pk, ids in owners.items()}
    if not owner_of:
        return
    model.objects.filter(pk__in=list(owner_of)).update(
        homebrew_campaign=None,
        homebrew_character_id=Case(
            *(When(pk=pk, then=Value(owner)) for pk, owner in owner_of.items()),
            output_field=IntegerField(),
        ),
    )
    for child, parent_field in _child_relations(model).items():
        if not issubclass(child, HomebrewModel):
            continue
        for pk, owner in owner_of.items():
            child.objects.filter(
                **{parent_field.name: pk},
                is_homebrew=True,
                homebrew_campaign=campaign,
            ).update(homebrew_campaign=None, homebrew_character_id=owner)


def _character_users(model, ids):
    """``(pk, character pk)`` for every character that links one of ``ids``.

    By the relations ``NPC_RELATIONS`` lists: a character's lineage, its
    gear, spells, pets, its contacts' occupations, ...
    """
    from apps.characters.models import Character
    from apps.plots.canon import NPC_RELATIONS

    for path in NPC_RELATIONS:
        target = Character
        for name in path.split("__"):
            target = target._meta.get_field(name).related_model
        if target is model:
            yield from Character.objects.filter(**{f"{path}__in": ids}).values_list(
                path, "pk"
            )
