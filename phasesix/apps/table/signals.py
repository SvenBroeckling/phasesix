"""Token health follows the linked character or pet.

A token stores its health in ``data.health`` (``{value, max}``, see
``sources.token_defaults``). When the health of a ``Character`` or a pet
(``CharacterFoe``) changes, the linked tokens get the new value and are
broadcast after the commit. The characters app knows nothing about this.
A foe token has no source with a health of its own: its ``data.health`` is
the only one (see ``views.TokenHealthView``).

A pet token also mirrors its companion's spent protection in
``data.protection_used`` (``sources.pet_protection_used``): a spend or
restore on the companion, from the character sheet or the pet panel, writes
it into every linked token and broadcasts them like a health change. A foe
token's ``data.protection_used`` is its own (``views.TokenProtectionView``).

Edits on the table: a pet token's health is its companion's. A change of it
on the table (an object update with a health in ``data``, the pet panel's
buttons, the MCP) is written to the companion
(``operations.write_pet_health``, ``views.PetHealthView``), and this mirror
brings the pet's other tokens to it. A new token or a copy of a pet takes
the companion's health. A character's token may still be set by hand on
the table; that value stays until the character's health changes again.

A Sternlos character's tokens (world extension project2070) mirror its civic
score in ``data.civic`` (``sources.character_civic``): a change of the part
gained in play (the sheet's stepper, the MCP) writes it into every linked
token and broadcasts them like a health change. The civic score is no one's
to set on a table, so it also reaches the tokens on master plot tables, whose
health stays their own (``MASTER_TABLE_KEYS``).

A template or quirk added to or removed from a character may change its
maximum health and civic score (their modifiers): its tokens are synced
again, once per character and transaction (``template_changed``). Other
modifier sources (riot gear put on, body modifications switched) and changed
modifiers of a template are not tracked: their tokens follow with the next
sync, or ``manage.py sync_character_tokens``.

A sync writes only what changed at the source (``TOKEN_KEYS``): a spent
point of a pet's protection never rewrites a token's health, and a health
change never rewrites its protection. A key a token lacks altogether (a pet
token placed before tokens carried protection) is filled in by any sync. A
pet token whose health differs from its companion's (set by hand before
edits were written through) is brought to it by the companion's next health
change, from wherever it comes. Saves that change neither (a new
description, boost, ...) never touch the tokens.

A character that joins or leaves a campaign, or turns from a player character
into an NPC or back, changes whose token frame its tokens show: the tables of
the campaigns involved get fresh ``looks`` (``preferences.table_looks``).
A character that changes hands (``Character.change_player``) also has its
tokens and its pets' tokens sent again, with their new controllers.

Deleted tables and objects also delete their stored files, whichever way they
are deleted (with their campaign or master plot, in the admin, ...).

An image kept as a handout or location (``plot_items.create_plot_item``)
shows the item's name to the GM. When the item is saved (renamed) or
deleted in the plot, the GMs of the tables with such images get them again
(``protocol.broadcast_gm_upserted``); players never hear of it.
"""

import copy

from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_delete, post_init, post_save, pre_delete
from django.dispatch import receiver

from apps.characters.models import (
    Character,
    CharacterFoe,
    CharacterQuirk,
    CharacterStatusEffect,
    CharacterTemplate,
)
from apps.plots.models import Handout, Location
from apps.table.models import PLOT_ITEM_RELATED, Table, TableObject
from apps.table.preferences import broadcast_campaign_looks
from apps.table.protocol import broadcast_gm_upserted, broadcast_upserted
from apps.table.sources import (
    character_civic,
    character_health,
    character_status_effects,
    pet_health,
    pet_protection_used,
    table_shows_civic,
)

# The fields each token state depends on: the current health and what
# ``max`` is derived from (the lineage for characters; a pet stores its own
# maximum), a pet's spent protection and a character's civic score gained in
# play. Aspect modifiers of a character's max health and civic score are not
# tracked here.
HEALTH_FIELDS = {
    Character: ("health", "lineage_id", "civic_score_gained"),
    CharacterFoe: ("health", "max_health", "protection_used"),
}
# Which key of a token's ``data`` each of those fields feeds.
TOKEN_KEYS = {
    "health": "health",
    "lineage_id": "health",
    "max_health": "health",
    "protection_used": "protection_used",
    "civic_score_gained": "civic",
}
# ``update_fields`` that may change a token's state; other saves leave it.
STATE_UPDATE_FIELDS = {
    "health",
    "lineage",
    "max_health",
    "protection_used",
    "civic_score_gained",
}
SNAPSHOT = "_table_health_snapshot"
# The keys a sync writes into tokens on master plot tables: the civic score
# and the status effects, which no one sets by hand. Their health is the plot
# author's.
MASTER_TABLE_KEYS = {"civic", "status_effects"}
# Keys a token loses when the source has none (a character without status
# effects, a token on a table where Sternlos isn't played).
REMOVED_WHEN_NONE = {"civic", "status_effects"}


def _snapshot(instance):
    fields = HEALTH_FIELDS[type(instance)]
    # Deferred fields are missing from __dict__; reading them would query.
    # A copy, so a mapping changed in place still differs from its snapshot.
    return tuple(copy.deepcopy(instance.__dict__.get(field)) for field in fields)


@receiver(post_init, sender=Character)
@receiver(post_init, sender=CharacterFoe)
def remember_health(sender, instance, **kwargs):
    setattr(instance, SNAPSHOT, _snapshot(instance))


@receiver(post_save, sender=Character)
@receiver(post_save, sender=CharacterFoe)
def health_saved(sender, instance, created, update_fields=None, **kwargs):
    if update_fields is not None and not STATE_UPDATE_FIELDS & set(update_fields):
        # Nothing health related was written, so the snapshot still matches
        # the database.
        return
    before = getattr(instance, SNAPSHOT, None)
    after = _snapshot(instance)
    setattr(instance, SNAPSHOT, after)
    # A new source has no tokens yet; an unchanged health costs no query.
    if created or kwargs.get("raw") or before == after:
        return
    fields = HEALTH_FIELDS[type(instance)]
    keys = {
        TOKEN_KEYS[field]
        for index, field in enumerate(fields)
        if before is None or before[index] != after[index]
    }
    # robust: a failing broadcast (channel layer down) is logged instead of
    # failing the request that has already committed the new health.
    transaction.on_commit(
        lambda: sync_token_health(instance, keys), using=kwargs["using"], robust=True
    )


# Per database alias and transaction (the on-commit list they wait in): the
# character ids with a queued sync, and the ``data`` keys each one syncs.
CHARACTER_SYNCS = "_table_character_syncs"


def queue_character_sync(character_id, keys, using):
    """Sync the ``keys`` of the character's tokens after the commit, once per
    character and transaction: a second change in the same transaction only
    adds its keys to the queued sync (character creation, a template's
    removal with its shadows, a deleted character)."""
    connection = transaction.get_connection(using)
    pending = {}
    if connection.in_atomic_block:
        queued = getattr(connection, CHARACTER_SYNCS, None)
        # A new transaction (or a rolled back savepoint) starts another
        # on-commit list.
        if queued is None or queued[0] is not connection.run_on_commit:
            queued = (connection.run_on_commit, {})
            setattr(connection, CHARACTER_SYNCS, queued)
        pending = queued[1]
        if character_id in pending:
            pending[character_id] |= set(keys)
            return
    pending[character_id] = set(keys)

    def sync():
        sync_keys = pending.pop(character_id, keys)
        sync_token_health(Character(pk=character_id), sync_keys)

    transaction.on_commit(sync, using=using, robust=True)


@receiver(post_save, sender=CharacterTemplate)
@receiver(post_save, sender=CharacterQuirk)
@receiver(post_delete, sender=CharacterTemplate)
@receiver(post_delete, sender=CharacterQuirk)
def template_changed(sender, instance, created=True, **kwargs):
    """Sync the tokens of the row's character (health and civic score) after
    the commit; an edited row (``created`` False) changes neither."""
    if not created or kwargs.get("raw"):
        return
    queue_character_sync(instance.character_id, {"health", "civic"}, kwargs["using"])


@receiver(post_save, sender=CharacterStatusEffect)
@receiver(post_delete, sender=CharacterStatusEffect)
def status_effect_changed(sender, instance, **kwargs):
    """Sync the status effects of the character's tokens after the commit: a
    status effect added, removed or stacked higher or lower."""
    if kwargs.get("raw"):
        return
    queue_character_sync(instance.character_id, {"status_effects"}, kwargs["using"])


def _tokens_of(instance):
    tokens = TableObject.objects.filter(kind=TableObject.KIND_TOKEN)
    if isinstance(instance, CharacterFoe):
        # A master plot's table is no one's to play on: its tokens keep their
        # health, and a pet has nothing else to sync.
        return tokens.filter(
            character_foe_id=instance.pk, table__campaign__isnull=False
        )
    return tokens.filter(character_id=instance.pk)


def _token_state(instance):
    """What the tokens of ``instance`` carry of it in ``data``, read again
    from the database: ``{"health": ...}``, for a pet also
    ``{"protection_used": ...}``, for a character also ``{"civic": ...,
    "status_effects": ...}`` (None where it has none: the key goes,
    ``REMOVED_WHEN_NONE``); None once the source is gone."""
    if isinstance(instance, CharacterFoe):
        source = CharacterFoe.objects.select_related("foe").filter(pk=instance.pk)
        source = source.first()
        if source is None:
            return None
        return {
            "health": pet_health(source),
            "protection_used": pet_protection_used(source),
        }
    source = Character.objects.filter(pk=instance.pk).first()
    if source is None:
        return None
    return {
        "health": character_health(source),
        "civic": character_civic(source),
        "status_effects": character_status_effects(source),
    }


def sync_token_health(instance, keys=None, dry_run=False):
    """Write the source's health (and a pet's spent protection, a Sternlos
    character's civic score) into its tokens and broadcast the changed ones;
    ``keys`` limits it to those keys of ``data`` (``TOKEN_KEYS``), all of
    them without. A key a token lacks is written whatever ``keys`` says.
    Tokens on master plot tables only take ``MASTER_TABLE_KEYS``. Returns
    the changed tokens; ``dry_run`` only finds them (no lock, no write, no
    broadcast).

    The token lookup is the only query when no token links to ``instance``.
    The health is read again from the database under the token locks, so
    syncs that run in another order than their commits still leave the
    committed value on the tokens.
    """
    token_ids = list(_tokens_of(instance).values_list("pk", flat=True))
    if not token_ids:
        return []

    changed = []
    with transaction.atomic():
        tokens = TableObject.objects.filter(pk__in=token_ids)
        if not dry_run:
            # Locked so that two syncs of the same token do not lose each
            # other's write to ``data``; in pk order, like
            # ``protocol.carry_contents``, so the two can't deadlock.
            tokens = tokens.select_for_update(of=("self",))
        tokens = list(
            tokens.order_by("pk")
            .select_related(
                "table__campaign__world_extension",
                "table__plot__world_extension",
                "character",
                "foe",
                "character_foe__foe",
                "character_foe__character",
                "character_vehicle__vehicle",
                "character_vehicle__character",
            )
            .prefetch_related("controlled_by")
        )
        state = _token_state(instance)
        if state is None:
            return []
        for token in tokens:
            data = token.data if isinstance(token.data, dict) else {}
            on_master_table = token.table.campaign_id is None
            token_state = state
            if "civic" in state and not table_shows_civic(token.table):
                # Civic stars only where Sternlos is played.
                token_state = {**state, "civic": None}
            # A key the token lacks (a pet token placed before tokens carried
            # protection) is no hand-set value, so any sync fills it in.
            wanted = {
                key: value
                for key, value in token_state.items()
                if (keys is None or key in keys or key not in data)
                and (not on_master_table or key in MASTER_TABLE_KEYS)
            }
            if all(data.get(key) == value for key, value in wanted.items()):
                continue
            changed.append(token)
            if dry_run:
                continue
            merged = {**data, **wanted}
            token.data = {
                key: value
                for key, value in merged.items()
                if not (value is None and key in REMOVED_WHEN_NONE)
            }
            token.save(update_fields=["data", "modified_at"])

    if not dry_run:
        for token in changed:
            # Hidden (or fogged) tokens reach the GM only, and players get no
            # object.deleted: the token was hidden from them before and still
            # is.
            broadcast_upserted(token, was_hidden=token.hidden_from_players)
    return changed


# What decides whether a character is a campaign's player character, and whose.
PLAYER_FIELDS = ("campaign_id", "plot_id", "created_by_id")
PLAYER_SNAPSHOT = "_table_player_snapshot"


def _player_snapshot(instance):
    return tuple(instance.__dict__.get(field) for field in PLAYER_FIELDS)


@receiver(post_init, sender=Character)
def remember_player(sender, instance, **kwargs):
    setattr(instance, PLAYER_SNAPSHOT, _player_snapshot(instance))


@receiver(post_save, sender=Character)
def player_saved(sender, instance, created, **kwargs):
    before = getattr(instance, PLAYER_SNAPSHOT, None)
    after = _player_snapshot(instance)
    setattr(instance, PLAYER_SNAPSHOT, after)
    if kwargs.get("raw") or (not created and before == after):
        return
    campaign_ids = {after[0]} | ({before[0]} if before and not created else set())
    campaign_ids.discard(None)
    if campaign_ids:
        transaction.on_commit(
            lambda: broadcast_campaign_looks(campaign_ids),
            using=kwargs["using"],
            robust=True,
        )
    if not created and before and before[2] != after[2]:
        transaction.on_commit(
            lambda: broadcast_controllers(instance.pk),
            using=kwargs["using"],
            robust=True,
        )


def broadcast_controllers(character_id):
    """Send the campaign table tokens of a character, its pets and its vehicles again,
    after it changed hands: their ``controlled_by`` changed with it."""
    tokens = (
        TableObject.objects.filter(
            Q(character_id=character_id)
            | Q(character_foe__character_id=character_id)
            | Q(character_vehicle__character_id=character_id),
            table__campaign__isnull=False,
        )
        .select_related(
            "table",
            "character",
            "foe",
            "character_foe__foe",
            "character_foe__character",
            "character_vehicle__vehicle",
            "character_vehicle__character",
        )
        .prefetch_related("controlled_by")
    )
    for token in tokens:
        broadcast_upserted(token, was_hidden=token.hidden_from_players)


@receiver(post_delete, sender=Character)
def player_deleted(sender, instance, using, **kwargs):
    if instance.campaign_id is None:
        return
    campaign_ids = {instance.campaign_id}
    transaction.on_commit(
        lambda: broadcast_campaign_looks(campaign_ids), using=using, robust=True
    )


@receiver(post_delete, sender=Table)
@receiver(post_delete, sender=TableObject)
def remove_deleted_files(sender, instance, using, **kwargs):
    """Delete the stored file of a deleted table (cloth) or object once committed.

    Objects and tables are also deleted along with their campaign or master
    plot, and every object owns its file (copies get their own).
    """
    field_file = instance.cloth_image if sender is Table else instance.file
    if not field_file:
        return
    storage, name = field_file.storage, field_file.name
    transaction.on_commit(lambda: storage.delete(name), using=using, robust=True)


def _send_to_gms(object_ids, using):
    """Once committed, send the GM's shape of ``object_ids`` to their GMs."""
    if not object_ids:
        return

    def send():
        objects = TableObject.objects.filter(pk__in=object_ids).select_related(
            "table",
            "character",
            "foe",
            "character_foe__foe",
            "character_foe__character",
            "character_vehicle__vehicle",
            "character_vehicle__character",
            *PLOT_ITEM_RELATED,
        )
        for obj in objects.prefetch_related("controlled_by"):
            broadcast_gm_upserted(obj)

    transaction.on_commit(send, using=using, robust=True)


@receiver(post_save, sender=Handout)
@receiver(post_save, sender=Location)
def plot_item_saved(sender, instance, created, raw=False, using=None, **kwargs):
    if created or raw:
        return
    _send_to_gms(list(instance.table_objects.values_list("pk", flat=True)), using)


@receiver(pre_delete, sender=Handout)
@receiver(pre_delete, sender=Location)
def plot_item_deleted(sender, instance, using=None, **kwargs):
    # Before the delete sets their link to null, so they can still be found.
    _send_to_gms(list(instance.table_objects.values_list("pk", flat=True)), using)
