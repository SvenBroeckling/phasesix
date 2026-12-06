"""Tokens follow their characters, pets and foes (``providers.tokens``).

A token keeps what it mirrors of its source in ``data`` (``health``, ``status_effects``,
``civic``, a pet's ``protection_used``). When that changes at the source, the tokens get the
new values through ``api.sync_source`` after the commit, and Taflor sends them to the tables.
The characters app knows nothing about this.

- A character's or pet's save that changes its health (or what the maximum comes from), a
  pet's spent protection or a character's civic score gained in play syncs those keys. Saves
  that change none of them cost nothing, and a source without tokens costs one query.
- A template or quirk added to or removed from a character may change its maximum health
  and civic score, a status effect added, changed or removed its status effects: the
  character's tokens are synced once per character and transaction (``queue_character_sync``).
  Other modifier sources are not tracked: ``manage.py sync_character_tokens`` brings them in.
- Each table takes what ``providers.tokens.values_for_table`` gives it: a master plot's table
  keeps its own health (and has no pets), the civic score shows only where Sternlos is played.
- A sync writes only the keys that changed at the source, so a controller's hand-set health
  on a character token stays until the character's health changes. A key a token lacks is
  filled in by any sync.
- What the tables show of a source besides ``data`` (its picture, its owners and token frame,
  a foe's role and tier) is cached by Taflor: a change of it sends the tokens again
  (``api.object_changed``), and so does a character joining or leaving a campaign or
  changing hands.
- A deleted character, pet, vehicle or foe unlinks its tokens (``api.source_removed``); they
  keep their last data.
"""

import copy

from django.db import transaction
from django.db.models.signals import post_delete, post_init, post_save, pre_delete
from django.dispatch import receiver
from taflor_server import api

from apps.characters.models import (
    Character,
    CharacterFoe,
    CharacterQuirk,
    CharacterStatusEffect,
    CharacterTemplate,
    CharacterVehicle,
)
from apps.rules.models import Foe
from apps.table_phasesix import bridge
from apps.table_phasesix.providers import tokens as sources

# -- mirrored data ----------------------------------------------------------------------

#: The fields each source's mirrored data depends on.
STATE_FIELDS = {
    Character: ("health", "lineage_id", "civic_score_gained"),
    CharacterFoe: ("health", "max_health", "protection_used"),
}
#: Which key of a token's ``data`` each of those fields feeds.
TOKEN_KEYS = {
    "health": "health",
    "lineage_id": "health",
    "max_health": "health",
    "protection_used": "protection_used",
    "civic_score_gained": "civic",
}
#: ``update_fields`` that may change a token's data; other saves leave it.
STATE_UPDATE_FIELDS = {
    "health",
    "lineage",
    "max_health",
    "protection_used",
    "civic_score_gained",
}
STATE_SNAPSHOT = "_table_state_snapshot"


def _snapshot(instance, fields):
    # Deferred fields are missing from __dict__; reading them would query. A copy, so a
    # mapping changed in place still differs from its snapshot.
    return tuple(copy.deepcopy(instance.__dict__.get(field)) for field in fields)


@receiver(post_init, sender=Character)
@receiver(post_init, sender=CharacterFoe)
def remember_state(sender, instance, **kwargs):
    setattr(instance, STATE_SNAPSHOT, _snapshot(instance, STATE_FIELDS[sender]))


@receiver(post_save, sender=Character)
@receiver(post_save, sender=CharacterFoe)
def state_saved(sender, instance, created, update_fields=None, raw=False, **kwargs):
    if update_fields is not None and not STATE_UPDATE_FIELDS & set(update_fields):
        return
    fields = STATE_FIELDS[sender]
    before = getattr(instance, STATE_SNAPSHOT, None)
    after = _snapshot(instance, fields)
    setattr(instance, STATE_SNAPSHOT, after)
    # A new source has no tokens yet; an unchanged state costs no query.
    if created or raw or before == after:
        return
    keys = {
        TOKEN_KEYS[field]
        for index, field in enumerate(fields)
        if before is None or before[index] != after[index]
    }
    pk = instance.pk
    # robust: a failing broadcast is logged instead of failing the committed request.
    transaction.on_commit(
        lambda: sync_tokens(sender, pk, keys), using=kwargs["using"], robust=True
    )


#: Per connection: the character ids with a queued sync in the current transaction, and
#: the keys each one syncs.
CHARACTER_SYNCS = "_table_character_syncs"


def queue_character_sync(character_id, keys, using):
    """Sync the ``keys`` of the character's tokens after the commit, once per character
    and transaction: a second change in the same transaction only adds its keys."""
    connection = transaction.get_connection(using)
    pending = {}
    if connection.in_atomic_block:
        queued = getattr(connection, CHARACTER_SYNCS, None)
        # A new transaction (or a rolled back savepoint) starts another on-commit list.
        if queued is None or queued[0] is not connection.run_on_commit:
            queued = (connection.run_on_commit, {})
            setattr(connection, CHARACTER_SYNCS, queued)
        pending = queued[1]
        if character_id in pending:
            pending[character_id] |= set(keys)
            return
    pending[character_id] = set(keys)

    def sync():
        sync_tokens(Character, character_id, pending.pop(character_id, keys))

    transaction.on_commit(sync, using=using, robust=True)


@receiver(post_save, sender=CharacterTemplate)
@receiver(post_save, sender=CharacterQuirk)
@receiver(post_delete, sender=CharacterTemplate)
@receiver(post_delete, sender=CharacterQuirk)
def template_changed(sender, instance, created=True, raw=False, **kwargs):
    """A template or quirk added or removed may change the maximum health and the civic
    score; an edited row (``created`` False) changes neither."""
    if not created or raw:
        return
    queue_character_sync(instance.character_id, {"health", "civic"}, kwargs["using"])


@receiver(post_save, sender=CharacterStatusEffect)
@receiver(post_delete, sender=CharacterStatusEffect)
def status_effect_changed(sender, instance, raw=False, **kwargs):
    if raw:
        return
    queue_character_sync(instance.character_id, {"status_effects"}, kwargs["using"])


def _state(model, pk):
    """The source and what its tokens mirror of it, read again; None once it's gone."""
    if model is CharacterFoe:
        pet = (
            CharacterFoe.objects.select_related("foe", "character")
            .filter(pk=pk)
            .first()
        )
        return None if pet is None else (pet, sources.pet_state(sources.shared(pet)))
    character = Character.objects.select_related("lineage").filter(pk=pk).first()
    if character is None:
        return None
    # The instance the broadcasts' resolves reuse, with its modifier ledger.
    character = sources.shared(character)
    return character, sources.character_state(character)


def sync_tokens(model, pk, keys=None, dry_run=False):
    """Write what the tokens of a character or pet (``model`` and ``pk``) mirror of it
    into them (``api.sync_source``): ``keys`` limits it, a key a token lacks is filled in
    anyway. Each table takes ``values_for_table``. Returns the changed tokens; ``dry_run``
    only finds them.

    Without tokens this is one query: the source is read only when it has some."""
    kind = sources.REF_PET if model is CharacterFoe else sources.REF_CHARACTER
    ref = bridge.source_ref(kind, pk)
    if not api.objects_with_source(ref).exists():
        return []
    # sync_source forgets the source's cached record, so each table's broadcast resolves
    # it again: with the states remembered, its initiative is computed once.
    with sources.remembered_states():
        found = _state(model, pk)
        if found is None:
            return []
        _record, values = found
        return api.sync_source(
            ref,
            values,
            keys=keys,
            for_table=lambda table, table_values: sources.values_for_table(
                table, table_values, bridge.scope_of(table)
            ),
            dry_run=dry_run,
        )


# -- what the tables show besides data ----------------------------------------------------

#: The fields of each source that its tokens show besides ``data`` (picture, owners and
#: frame, a foe's role and tier): Taflor caches them, so a change sends the tokens again.
SHOWN_FIELDS = {
    Character: (
        "image",
        "campaign_id",
        "npc_campaign_id",
        "plot_id",
        "created_by_id",
        "is_pregen",
    ),
    CharacterFoe: ("image", "character_id"),
    Foe: ("image", "role", "tier"),
}
SHOWN_SNAPSHOT = "_table_shown_snapshot"


def _shown(instance, sender):
    return tuple(
        str(value) if field == "image" else value
        for field, value in zip(
            SHOWN_FIELDS[sender],
            _snapshot(instance, SHOWN_FIELDS[sender]),
            strict=True,
        )
    )


@receiver(post_init, sender=Character)
@receiver(post_init, sender=CharacterFoe)
@receiver(post_init, sender=Foe)
def remember_shown(sender, instance, **kwargs):
    setattr(instance, SHOWN_SNAPSHOT, _shown(instance, sender))


@receiver(post_save, sender=Character)
@receiver(post_save, sender=CharacterFoe)
@receiver(post_save, sender=Foe)
def shown_saved(sender, instance, created, raw=False, **kwargs):
    before = getattr(instance, SHOWN_SNAPSHOT, None)
    after = _shown(instance, sender)
    setattr(instance, SHOWN_SNAPSHOT, after)
    if created or raw or before == after:
        return
    record = instance
    transaction.on_commit(
        lambda: refresh_tokens(record), using=kwargs["using"], robust=True
    )


def tokens_shown_with(record):
    """The tokens that show something of ``record``: its own, and for a character those of
    its pets and vehicles too (their owners and frames are the character's player's)."""
    records = [record]
    if isinstance(record, Character):
        records += list(CharacterFoe.objects.filter(character=record))
        records += list(CharacterVehicle.objects.filter(character=record))
    tokens = []
    for item in records:
        tokens += list(api.objects_with_source(sources.ref_of(item)))
    return tokens


def refresh_tokens(record):
    """Send the tokens of ``record`` (and of a character's pets and vehicles) again."""
    for token in tokens_shown_with(record):
        api.object_changed(token)


# -- deleted sources ----------------------------------------------------------------------


@receiver(pre_delete, sender=Character)
@receiver(pre_delete, sender=CharacterFoe)
@receiver(pre_delete, sender=CharacterVehicle)
@receiver(pre_delete, sender=Foe)
def source_deleted(sender, instance, **kwargs):
    """The tokens of a deleted source lose the link and keep their last data."""
    api.source_removed(sources.ref_of(instance))
