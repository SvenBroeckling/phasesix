"""Making the original of a person of the wiki (``Character.is_original``)."""

from typing import NamedTuple

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F

from apps.armory.models import CurrencyMap, CurrencyMapUnit
from apps.campaigns.own_worlds import generic_world_extension
from apps.characters.bare import create_bare_character
from apps.characters.models import Character
from apps.homebrew.models import (
    exclude_foreign_homebrew,
    exclude_homebrew,
    lore_plot_of,
)
from apps.pantheon.models import Entity
from apps.rules.models import Extension, Lineage, filter_for_extensions
from apps.worlds.models import WikiPage


def world_extension(world):
    """The world extension of the characters of ``world``: its own, else the
    generic one its campaigns use."""
    return world.extension or generic_world_extension()


def original_epochs(world):
    """The epochs an original of ``world`` can live in: the world's fixed one,
    or all."""
    extension = world_extension(world)
    if extension is not None and extension.fixed_epoch_id:
        return Extension.objects.filter(pk=extension.fixed_epoch_id)
    return Extension.objects.selectable(Extension.TYPE_EPOCH)


def original_extensions(world, epoch, further=()):
    """The extensions of an original of ``world``: the world's with the ones it
    fixes, ``epoch`` and ``further``."""
    extension = world_extension(world)
    ids = {epoch.pk, *(item.pk for item in further)}
    if extension is not None:
        ids |= {
            extension.pk,
            *extension.fixed_extensions.values_list("pk", flat=True),
        }
    return Extension.objects.filter(pk__in=ids)


def original_lineages(extensions):
    """The canon lineages an original with ``extensions`` may have."""
    return exclude_homebrew(Lineage.objects.for_extensions(extensions)).distinct()


@transaction.atomic
def create_original(page, extensions, lineage, variant, pronoun, name="", **fields):
    """Create the original of the person ``page`` is about and set it as the
    page's ``character``. Without a text and image of its own it shows the
    page's. Refused if the page has one already."""
    page = WikiPage.objects.select_for_update().get(pk=page.pk)
    if page.character_id is not None:
        raise ValidationError("The page has an original already.")
    extension = world_extension(page.world)
    original = create_bare_character(
        extensions,
        (extension and extension.currency_map)
        or CurrencyMap.objects.order_by("id").first(),
        lineage,
        variant,
        name=name or page.name,
        pronoun=pronoun,
        wiki_page=page,
        **fields,
    )
    _set_original(page, original)
    return original


def _set_original(page, original):
    page.character = original
    page.is_person = True
    page.save(update_fields=["character", "is_person", "modified_at"])


# An original made from an existing character

#: The rows a copy keeps, and what each of them stands for. Notes, contacts, status
#: effects and quirks are left out: they come from somebody's game.
COPIED_ROWS = {
    "charactertemplate_set": "template",
    "characterattribute_set": "attribute",
    "characterskill_set": "skill",
    "characterlanguage_set": "language",
    "characterspell_set": "spell",
    "characterrecipe_set": "recipe",
    "characterweapon_set": "weapon",
    "characterriotgear_set": "riot_gear",
    "characteritem_set": "item",
    "characterbodymodification_set": "body_modification",
    "charactervehicle_set": "vehicle",
    "characterfoe_set": "foe",
}
DROPPED_ROWS = (
    "characternote_set",
    "contact_set",
    "characterstatuseffect_set",
    "characterquirk_set",
)
#: What play has changed goes back to the default of its field.
PLAY_FIELDS = (
    "boost",
    "stress",
    "base_stress",
    "bonus_dice_used",
    "destiny_dice_used",
    "rerolls_used",
    "latest_initiative",
    "quirks_gained",
    "quirks_healed",
    "grace",
    "is_favorite",
    "may_appear_on_start_page",
)
PLAY_ROW_FIELDS = {
    "characterweapon_set": ("condition", "capacity_used"),
    "characterriotgear_set": ("condition",),
    "characteritem_set": ("charges_used",),
    "characterbodymodification_set": ("charges_used",),
    "charactervehicle_set": (
        "structure_damage",
        "shields_used",
        "fuel",
        "engine_hits",
        "steering_hits",
        "current_speed",
        "is_burning",
    ),
    "characterfoe_set": ("boost", "protection_used"),
}

#: What a copy only takes along if it is asked for by name.
BACKDROP = "backdrop"
HOMEBREW = "homebrew"
COMPANIONS = "companions"
REPUTATION = "reputation"
CURRENCY = "currency"
EXTRAS = (BACKDROP, HOMEBREW, COMPANIONS, REPUTATION, CURRENCY)


def _defaults(model, names):
    return {name: model._meta.get_field(name).get_default() for name in names}


def _content(character):
    """The game content a copy of ``character`` takes along."""
    yield character.lineage
    if character.entity:
        yield character.entity
    for rows, name in COPIED_ROWS.items():
        for row in getattr(character, rows).all():
            yield getattr(row, name)
            if rows == "characterweapon_set":
                yield from row.modifications.all()
            elif rows == "characterspell_set":
                for template in row.characterspelltemplate_set.all():
                    yield template.spell_template
            elif rows == "charactervehicle_set":
                for installed in row.charactervehiclemachinery_set.all():
                    yield installed.machinery


def check_source(source, extras=(), copy=None):
    """Raise ``ValidationError`` if a copy of ``source`` would publish homebrew or
    companions that ``extras`` doesn't name. ``copy`` is the copy if it has other
    values: what it doesn't take along may be homebrew."""
    problems = []
    homebrew = {
        str(item)
        for item in _content(copy or source)
        if getattr(item, "is_homebrew", False)
    }
    if homebrew and HOMEBREW not in extras:
        problems.append(f"it has homebrew: {', '.join(sorted(homebrew))}")
    companions = [str(foe) for foe in source.characterfoe_set.all()]
    if companions and COMPANIONS not in extras:
        problems.append(f"it has companions: {', '.join(companions)}")
    if problems:
        raise ValidationError(f"{source} can't be copied, {' and '.join(problems)}.")


def check_entity(source, entity, extensions=None):
    """Raise ``ValidationError`` if ``source`` couldn't have ``entity`` on the site:
    the creation form offers the entities of the character's extensions (or of
    ``extensions``), and only with the pantheon."""
    if extensions is None:
        extensions = source.extensions.all()
    if not extensions.filter(identifier="pantheon").exists():
        raise ValidationError(
            f"{source} doesn't have the extension Pantheon and so no entity."
        )
    usable = Entity.objects.for_extensions(extensions)
    if not usable.filter(pk=entity.pk).exists():
        raise ValidationError(
            f"{entity} ({entity.pk}) is in none of the extensions of {source}."
        )
    # A game master's view: homebrew of its own still needs HOMEBREW (check_source).
    usable = exclude_foreign_homebrew(
        usable,
        character=source,
        campaign=source.pc_or_npc_campaign,
        plot=lore_plot_of(source),
        secrets=True,
    )
    if not usable.filter(pk=entity.pk).exists():
        raise ValidationError(f"{entity} ({entity.pk}) is the homebrew of others.")


#: ``copy_as_original``: the original follows the entity of its source.
KEEP_ENTITY = object()


@transaction.atomic
def copy_as_original(source, page, extras=(), entity=KEEP_ENTITY, values=None):
    """Create the original of the person ``page`` is about as a fresh copy of the
    character ``source``, which may belong to a closed plot: the original's sheet is
    open to everyone who can read the page. It gets the page's name and has no text
    and image of its own. ``extras`` names what it takes along besides its values
    (``EXTRAS``). ``entity`` (None for none) replaces the one of ``source`` before
    the copy exists, so nothing public ever names the other one. ``values``
    (``OriginalValues``) are the approved ones that differ from ``source``, given to
    the original before its page names it. ``page`` is locked by the caller or here."""
    page = WikiPage.objects.select_for_update().get(pk=page.pk)
    if page.character_id is not None:
        raise ValidationError("The page has an original already.")
    # Changed below, but never saved. The lock keeps others from giving it homebrew
    # or a companion between the check and the copy.
    source = Character.objects.select_for_update().get(pk=source.pk)
    if entity is not KEEP_ENTITY:
        if entity is not None:
            extensions = None if values is None else values.extensions_of(source)
            check_entity(source, entity, extensions)
        source.entity = entity
    if values is None:
        check_source(source, extras)
    source.name = page.name
    source.description = None
    # With the image goes what belongs to it: the page's image is shown now.
    source.image = source.image_copyright = source.image_copyright_url = None
    source.image_focal_x = source.image_focal_y = 50
    source.wiki_page = None
    if BACKDROP not in extras:
        source.backdrop_image = None
        source.backdrop_copyright = source.backdrop_copyright_url = None
        source.backdrop_image_focal_x = source.backdrop_image_focal_y = 50
    original = source.clone(is_pregen=False)
    files = copied_files(original)
    try:
        return _finish_original(original, source, page, extras, values)
    except Exception:
        # The database forgets the copied files, the disk doesn't.
        for file in files:
            file.storage.delete(file.name)
        raise


def copied_files(original):
    """The files on the disk that a new ``original`` has of its own."""
    files = [
        original.backdrop_image,
        *(foe.image for foe in original.characterfoe_set.all()),
    ]
    return [file for file in files if file]


def _finish_original(original, source, page, extras, values):
    """Turn a clone of ``source`` into the original and set it as the page's."""
    if values is not None:
        values.apply(original)
        check_source(source, extras, copy=Character.objects.get(pk=original.pk))
    for rows in DROPPED_ROWS:
        getattr(original, rows).all().delete()
    for rows, names in PLAY_ROW_FIELDS.items():
        queryset = getattr(original, rows).all()
        queryset.update(**_defaults(queryset.model, names))
    for gear in original.characterriotgear_set.all():
        gear.characterriotgearprotectionused_set.all().delete()
    for vehicle in original.charactervehicle_set.all():
        vehicle.charactervehicleprotectionused_set.all().delete()
        vehicle.charactervehiclemachinery_set.update(is_operational=True)
    original.characterfoe_set.update(health=F("max_health"))
    if CURRENCY not in extras:
        original.charactercurrency_set.all().delete()
        common = CurrencyMapUnit.objects.filter(
            currency_map=original.currency_map, is_common=True
        ).first()
        if common is not None:
            original.charactercurrency_set.create(currency_map_unit=common, quantity=0)

    # Read again: the maximums depend on the rows.
    original = Character.objects.get(pk=original.pk)
    names = PLAY_FIELDS
    if REPUTATION not in extras:
        names += ("civic_score_gained",)
    for name, value in _defaults(Character, names).items():
        setattr(original, name, value)
    original.health = original.max_health
    original.arcana = original.max_arcana
    original.cloned_from = None
    original.created_by = None
    original.wiki_page = page
    original.save()
    if REPUTATION not in extras:
        # What its templates cost, so nothing is left over or missing.
        original.set_initial_reputation()
    if values is not None:
        values.check(original)
    _set_original(page, original)
    return original


def outside_extensions(character):
    """The names of the canon objects of ``character`` that are in none of its
    extensions: it has them although nobody could add them on the site."""
    names = []
    for rows, name in COPIED_ROWS.items():
        # Everyone has all attributes and skills.
        if rows in ("characterattribute_set", "characterskill_set"):
            continue
        queryset = getattr(character, rows)
        model = queryset.model._meta.get_field(name).related_model
        present = exclude_homebrew(model.objects.filter(pk__in=queryset.values(name)))
        usable = filter_for_extensions(present, character.extensions).values("pk")
        names += map(str, present.exclude(pk__in=usable))
    return names


class Fact(NamedTuple):
    """What a character shows of the field or the rows called ``key``."""

    key: str
    label: str
    texts: list


def readable_facts(original):
    """The ``Fact``s that the readers of its page can find out about ``original``.
    Every field with a value counts, so none is forgotten."""
    facts = []
    for field in Character._meta.concrete_fields:
        value = getattr(original, field.name)
        if field.name in ("id", "created_at", "modified_at"):
            continue
        # Not "value in (...)": 0 equals False, and an attitude of 0 counts.
        if value is False or value in (None, ""):
            continue
        if field.is_relation or value != field.get_default():
            facts.append(Fact(field.name, str(field.verbose_name), [str(value)]))
    extensions = [*map(str, original.extensions.all())]
    facts.append(Fact("extensions", "extensions", extensions))
    for rows, name in COPIED_ROWS.items():
        texts = []
        for row in getattr(original, rows).all():
            text = str(getattr(row, name))
            if rows == "characterattribute_set":
                text += f" {row.value}"
            elif rows == "characterskill_set":
                text += f" {row.value}"
            own_name = getattr(row, "custom_name", None) or getattr(row, "name", None)
            if own_name and own_name != text:
                text = f"{own_name} (own name of {text})"
            parts = []
            if rows == "characterweapon_set":
                parts = row.modifications.all()
            elif rows == "characterspell_set":
                parts = [t.spell_template for t in row.characterspelltemplate_set.all()]
            elif rows == "charactervehicle_set":
                parts = [i.machinery for i in row.charactervehiclemachinery_set.all()]
            if parts:
                text += f" with {', '.join(map(str, parts))}"
            if getattr(row, "quantity", 1) != 1:
                text = f"{row.quantity} {text}"
            texts.append(text)
        if texts:
            label = getattr(original, rows).model._meta.get_field(name).verbose_name
            facts.append(Fact(rows, str(label), texts))
    money = [str(row) for row in original.charactercurrency_set.filter(quantity__gt=0)]
    if money:
        facts.append(Fact("currency", "currency", money))
    return facts
