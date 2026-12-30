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
  changing hands. A character or foe without an image shows its wiki page's
  (``apps.worlds.shown``), and so do a foe's pets: a change of the page's image, or of who
  may open the page, sends their tokens again. A campaign that changes its world opens
  other pages to its players: the tokens on its tables are sent again.
- A renamed character, pet, vehicle or foe renames its tokens (``api.rename_source``), and
  so does a change of what their name is made of: a pet without a name of its own is called
  after its foe, a vehicle without one after the catalogue's vehicle and its character
  (``providers.tokens.vehicle_name``). A token numbered after the old name keeps its number.
  Foe and vehicle names are translated, and a token has the name in the language it was
  placed in: the rename takes the language whose old name the tokens carry. Tokens that
  carry different old names of several languages keep their names.
- A deleted character, pet, vehicle or foe unlinks its tokens (``api.source_removed``); they
  keep their last data.
"""

import copy
import re

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_delete, post_init, post_save, pre_delete
from django.dispatch import receiver
from django.utils.translation import get_language
from taflor_server import api
from transmeta import get_real_fieldname, get_real_fieldname_in_each_language

from apps.campaigns.models import Campaign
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
from apps.vehicles.models import Vehicle
from apps.worlds.models import WikiPage, World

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
        "wiki_page_id",
    ),
    CharacterFoe: ("image", "character_id"),
    Foe: ("image", "role", "tier", "wiki_page_id"),
    # Characters, foes and their pets without an image show the page's, while its world
    # is open.
    WikiPage: ("image", "is_active", "world_id"),
    World: ("is_active", "is_core", "visibility"),
    # The players of a campaign may open the pages of its world.
    Campaign: ("world_id",),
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
@receiver(post_init, sender=WikiPage)
@receiver(post_init, sender=World)
@receiver(post_init, sender=Campaign)
def remember_shown(sender, instance, **kwargs):
    setattr(instance, SHOWN_SNAPSHOT, _shown(instance, sender))


@receiver(post_save, sender=Character)
@receiver(post_save, sender=CharacterFoe)
@receiver(post_save, sender=Foe)
@receiver(post_save, sender=WikiPage)
@receiver(post_save, sender=World)
@receiver(post_save, sender=Campaign)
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


def shown_with_page_images(record):
    """The characters and foes without an image of their own whose wiki page is ``record``
    or one of the world ``record``, and the pets of these foes that have none either."""
    no_image = Q(image="") | Q(image=None)
    path = "wiki_page" if isinstance(record, WikiPage) else "wiki_page__world"
    foes = list(Foe.objects.filter(no_image, **{path: record}))
    return [
        *Character.objects.filter(no_image, **{path: record}),
        *foes,
        *CharacterFoe.objects.filter(no_image, foe__in=foes),
    ]


def tokens_shown_with(record):
    """The tokens that show something of ``record``: its own, and for a character those of
    its pets and vehicles too (their owners and frames are the character's player's). A
    wiki page's or world's are those of the characters, foes and pets that show its pages'
    images, a campaign's those of every character, foe and pet on its tables."""
    if isinstance(record, Campaign):
        tables = bridge.tables_of(record)
        return [
            token
            for kind in (sources.REF_CHARACTER, sources.REF_FOE, sources.REF_PET)
            for token in bridge.tokens_of_kind(kind, tables=tables)
        ]
    if isinstance(record, (WikiPage, World)):
        records = shown_with_page_images(record)
    else:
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


@receiver(pre_delete, sender=WikiPage)
def shown_page_deleted(sender, instance, **kwargs):
    """The characters and foes lose the image of a deleted page. They are looked up before: the page's
    links are cleared without a save."""
    if not instance.image:
        return
    tokens = tokens_shown_with(instance)
    if tokens:
        transaction.on_commit(
            lambda: [api.object_changed(token) for token in tokens],
            using=kwargs["using"],
            robust=True,
        )


# -- renamed sources ----------------------------------------------------------------------

#: The fields a token's name is made of, by the model that has them (a catalogue vehicle
#: names the tokens of the character vehicles without a name of their own).
NAME_FIELDS = {
    Character: ("name",),
    CharacterFoe: ("name", "foe_id"),
    CharacterVehicle: ("name", "vehicle_id"),
    Foe: tuple(get_real_fieldname_in_each_language("name")),
    Vehicle: tuple(get_real_fieldname_in_each_language("name")),
}
#: The name fields as committed, and whether a save's new ones wait for the commit.
NAME_SNAPSHOT = "_table_name_snapshot"
NAME_PENDING = "_table_name_pending"
#: A field the instance was loaded without (``only``, ``defer``).
UNKNOWN = object()
LANGUAGE_CODES = tuple(code for code, _name in settings.LANGUAGES)


def _names_snapshot(instance, fields):
    return tuple(instance.__dict__.get(field, UNKNOWN) for field in fields)


def _update_field_names(fields):
    return {field.removesuffix("_id") for field in fields}


def in_each_language(record, field="name", values=None):
    """``{language: text}`` of a translated field as transmeta reads it in each language:
    the language's own text, else the default language's. ``values`` (``{real field
    name: text}``) instead of the record's current ones."""
    if values is None:
        values = {
            get_real_fieldname(field, code): getattr(
                record, get_real_fieldname(field, code)
            )
            for code in LANGUAGE_CODES
        }
    default = values.get(get_real_fieldname(field, settings.LANGUAGE_CODE)) or ""
    return {
        code: values.get(get_real_fieldname(field, code)) or default
        for code in LANGUAGE_CODES
    }


def everywhere(name):
    """An untranslated name, the same in each language."""
    return dict.fromkeys(LANGUAGE_CODES, name)


def pet_names(name, foe):
    """A pet token's name in each language (``str(CharacterFoe)``)."""
    return everywhere(name) if name else in_each_language(foe)


def vehicle_names(name, vehicle, character_name):
    """A vehicle token's name in each language (``providers.tokens.vehicle_name``)."""
    if name:
        return everywhere(name)
    return {
        code: f"{catalogue} ({character_name})"
        for code, catalogue in in_each_language(vehicle).items()
    }


@receiver(post_init, sender=Character)
@receiver(post_init, sender=CharacterFoe)
@receiver(post_init, sender=CharacterVehicle)
@receiver(post_init, sender=Foe)
@receiver(post_init, sender=Vehicle)
def remember_name(sender, instance, **kwargs):
    setattr(instance, NAME_SNAPSHOT, _names_snapshot(instance, NAME_FIELDS[sender]))


@receiver(post_save, sender=Character)
@receiver(post_save, sender=CharacterFoe)
@receiver(post_save, sender=CharacterVehicle)
@receiver(post_save, sender=Foe)
@receiver(post_save, sender=Vehicle)
def name_saved(sender, instance, created, update_fields=None, raw=False, **kwargs):
    """A save that changes what a token's name is made of renames the tokens after the
    commit (``queue_rename``). Other saves cost nothing. The instance takes its new names
    as its old ones only with the commit, so after a rollback its next save renames. An
    instance loaded without those fields doesn't know its old name, so its rename is
    left out."""
    fields = NAME_FIELDS[sender]
    if update_fields is not None and not _update_field_names(
        fields
    ) & _update_field_names(update_fields):
        return
    before = getattr(instance, NAME_SNAPSHOT, None)
    after = _names_snapshot(instance, fields)
    # An earlier save of the transaction may wait with other names: this one's win.
    if before == after and not getattr(instance, NAME_PENDING, False):
        return
    using = kwargs["using"]
    setattr(instance, NAME_PENDING, True)

    def committed():
        setattr(instance, NAME_SNAPSHOT, after)
        setattr(instance, NAME_PENDING, False)

    transaction.on_commit(committed, using=using)
    if created or raw or before is None or before == after or UNKNOWN in before:
        return
    queue_rename(sender, instance.pk, dict(zip(fields, before, strict=True)), using)


#: Per connection: the records with a queued rename in the current transaction, and the
#: name fields each one had before it.
RENAMES = "_table_renames"


def queue_rename(model, pk, old, using):
    """Rename the tokens named after ``model`` ``pk`` after the commit, once per record
    and transaction, from the names it had before the first change (``old``)."""
    connection = transaction.get_connection(using)
    pending = {}
    if connection.in_atomic_block:
        queued = getattr(connection, RENAMES, None)
        # A new transaction (or a rolled back savepoint) starts another on-commit list.
        if queued is None or queued[0] is not connection.run_on_commit:
            queued = (connection.run_on_commit, {})
            setattr(connection, RENAMES, queued)
        pending = queued[1]
        if (model, pk) in pending:
            return
    pending[(model, pk)] = old

    def rename():
        rename_tokens_of(model, pk, pending.pop((model, pk), old))

    transaction.on_commit(rename, using=using, robust=True)


def _renames(model, pk, old):
    """``{(reference kind, pk): (old names, new names)}`` of the sources whose tokens are
    named after the record ``model`` ``pk``, its fields ``old`` before the change."""
    if model is Character:
        character = Character.objects.filter(pk=pk).first()
        if character is None:
            return {}
        renames = {
            (sources.REF_CHARACTER, pk): (
                everywhere(old["name"]),
                everywhere(character.name),
            )
        }
        for vehicle in CharacterVehicle.objects.filter(
            character_id=pk, name=""
        ).select_related("vehicle"):
            renames[(sources.REF_VEHICLE, vehicle.pk)] = (
                vehicle_names("", vehicle.vehicle, old["name"]),
                vehicle_names("", vehicle.vehicle, character.name),
            )
        return renames
    if model is CharacterFoe:
        pet = CharacterFoe.objects.select_related("foe").filter(pk=pk).first()
        if pet is None:
            return {}
        old_foe = pet.foe
        if old["foe_id"] != pet.foe_id:
            old_foe = Foe.objects.filter(pk=old["foe_id"]).first()
            if old_foe is None:
                return {}
        return {
            (sources.REF_PET, pk): (
                pet_names(old["name"], old_foe),
                pet_names(pet.name, pet.foe),
            )
        }
    if model is CharacterVehicle:
        vehicle = (
            CharacterVehicle.objects.select_related("vehicle", "character")
            .filter(pk=pk)
            .first()
        )
        if vehicle is None:
            return {}
        old_vehicle = vehicle.vehicle
        if old["vehicle_id"] != vehicle.vehicle_id:
            old_vehicle = Vehicle.objects.filter(pk=old["vehicle_id"]).first()
            if old_vehicle is None:
                return {}
        return {
            (sources.REF_VEHICLE, pk): (
                vehicle_names(old["name"], old_vehicle, vehicle.character.name),
                vehicle_names(vehicle.name, vehicle.vehicle, vehicle.character.name),
            )
        }
    if model is Foe:
        foe = Foe.objects.filter(pk=pk).first()
        if foe is None:
            return {}
        names = (in_each_language(None, values=old), in_each_language(foe))
        renames = {(sources.REF_FOE, pk): names}
        for pet_pk in CharacterFoe.objects.filter(
            Q(name__isnull=True) | Q(name=""), foe_id=pk
        ).values_list("pk", flat=True):
            renames[(sources.REF_PET, pet_pk)] = names
        return renames
    vehicle = Vehicle.objects.filter(pk=pk).first()
    if vehicle is None:
        return {}
    old_names = in_each_language(None, values=old)
    new_names = in_each_language(vehicle)
    return {
        (sources.REF_VEHICLE, owned.pk): (
            {
                code: f"{name} ({owned.character.name})"
                for code, name in old_names.items()
            },
            {
                code: f"{name} ({owned.character.name})"
                for code, name in new_names.items()
            },
        )
        for owned in CharacterVehicle.objects.filter(
            vehicle_id=pk, name=""
        ).select_related("character")
    }


def _placed_with(token_name, name):
    """Whether a token called ``token_name`` carries ``name``, plain or numbered."""
    return token_name == name or bool(
        re.fullmatch(rf"{re.escape(name)} [0-9]+", token_name)
    )


def placed_language(token_names, old):
    """The language whose old name (``old``, ``{language: name}``) the tokens carry, the
    active language first, and without a match the active language. None when they
    carry different old names of several languages: one name for all of them would
    give some tokens another language and drop their numbers."""
    active = (get_language() or settings.LANGUAGE_CODE)[:2]
    order = [code for code in dict.fromkeys([active, *LANGUAGE_CODES]) if code in old]
    carried = [
        code
        for code in order
        if any(_placed_with(name, old[code]) for name in token_names)
    ]
    if len({old[code] for code in carried}) > 1:
        return None
    return carried[0] if carried else order[0]


def rename_tokens_of(model, pk, old):
    """Rename the tokens named after the record ``model`` ``pk``, whose name fields were
    ``old`` (``NAME_FIELDS``), through ``api.rename_source``. Sources without tokens,
    with tokens in several languages (``placed_language``) and names that didn't change
    in the tokens' language are left out. Returns the renamed tokens."""
    renames = {
        key: names
        for key, names in _renames(model, pk, old).items()
        if names[0] != names[1]
    }
    token_names = {}
    for kind in {kind for kind, _pk in renames}:
        ids = [
            str(source_pk) for source_kind, source_pk in renames if source_kind == kind
        ]
        for token in api.objects_with_sources(sources.PROVIDER_ID, kind, ids).only(
            "name", "source"
        ):
            ref = api.source_of(token)
            token_names.setdefault((ref.kind, sources.number(ref.id)), []).append(
                token.name
            )
    changed = []
    for key, names in token_names.items():
        old_names, new_names = renames[key]
        language = placed_language(names, old_names)
        if language is None or old_names[language] == new_names[language]:
            continue
        changed += api.rename_source(
            bridge.source_ref(*key), new_names[language], old=old_names[language]
        )
    return changed


# -- deleted sources ----------------------------------------------------------------------


@receiver(pre_delete, sender=Character)
@receiver(pre_delete, sender=CharacterFoe)
@receiver(pre_delete, sender=CharacterVehicle)
@receiver(pre_delete, sender=Foe)
def source_deleted(sender, instance, **kwargs):
    """The tokens of a deleted source lose the link and keep their last data."""
    api.source_removed(sources.ref_of(instance))
