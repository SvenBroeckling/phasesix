"""Making the original of a person of the wiki (``Character.is_original``)."""

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.armory.models import CurrencyMap
from apps.campaigns.own_worlds import generic_world_extension
from apps.characters.bare import create_bare_character
from apps.homebrew.models import exclude_homebrew
from apps.rules.models import Extension, Lineage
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
    page.character = original
    page.is_person = True
    page.save(update_fields=["character", "is_person", "modified_at"])
    return original
