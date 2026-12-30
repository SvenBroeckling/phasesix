"""What happens to foes, gods and characters when their wiki page goes.

A foe and an entity hold on to their page (``PROTECT``): whoever deletes the page
or its world releases the links first (``release_links``, an admin action and
``manage.py release_wiki_links``). The copies of a person's original never hold a
page. Every way takes the page's opening and image into the empty fields
(``ShowsWikiPage.take_from_page``), so nothing loses what it showed to everybody.

What only some could read, as in a private or an inactive world, is not written:
such a link stays when the others are released, and a copy whose page is deleted
ends up empty (``losing_copies_of``).

A person's original goes with its page. Signals do it (``signals``), as Django
doesn't call ``WikiPage.delete`` for a world's pages or several pages at once.
"""

from typing import NamedTuple

from django.apps import apps
from django.db import transaction
from django.utils.translation import ngettext

from apps.characters.models.character import IS_ORIGINAL


def linked_objects(pages):
    """The foes, the entities and the characters but the originals that are linked to
    ``pages``, as one queryset per model."""
    models = [apps.get_model("rules", "Foe"), apps.get_model("pantheon", "Entity")]
    linked = [model._base_manager.filter(wiki_page__in=pages) for model in models]
    return [*linked, copies_of(pages)]


def copies_of(pages):
    Character = apps.get_model("characters", "Character")
    return Character.objects.filter(wiki_page__in=pages).exclude(IS_ORIGINAL)


def originals_of(pages):
    """The originals of ``pages``: also one that no page names as its ``character``,
    as after going back to an older version of the page."""
    Character = apps.get_model("characters", "Character")
    return Character.objects.filter(IS_ORIGINAL, wiki_page__in=pages)


def losing_copies_of(pages):
    """The copies that lose their text or image when ``pages`` are deleted."""
    copies = copies_of(pages).select_related("wiki_page__world", "plot__campaign")
    return [copy for copy in copies if copy.would_lose(copy.wiki_page)]


def names_of(objects):
    """The names of foes and gods, and how many characters there are: those belong
    to other people's games."""
    Character = apps.get_model("characters", "Character")
    characters = [obj for obj in objects if isinstance(obj, Character)]
    names = [str(obj) for obj in objects if not isinstance(obj, Character)]
    if characters:
        names.append(
            ngettext(
                "%(count)d copied character",
                "%(count)d copied characters",
                len(characters),
            )
            % {"count": len(characters)}
        )
    return ", ".join(names)


class Released(NamedTuple):
    """``counts`` of the released links per model, and the objects that ``kept``
    theirs, as releasing them would publish a text or an image."""

    counts: dict
    kept: list


def release_links(pages, publish=False, dry_run=False):
    """Unlink every foe, entity and copy of a character from ``pages`` (a queryset),
    each with the text and image it shows. The originals stay with their pages.
    An object keeps its link if not everyone it is shown to can read the page,
    unless ``publish`` writes the text and image anyway. Returns ``Released``."""
    counts, kept = {}, []
    with transaction.atomic():
        for objects in linked_objects(pages):
            counts[objects.model] = 0
            for obj in objects.select_related("wiki_page__world"):
                if not publish and obj.would_lose(obj.wiki_page):
                    kept.append(obj)
                    continue
                counts[objects.model] += 1
                if not dry_run:
                    obj.save(update_fields=obj.leave_page(publish=publish))
    return Released(counts, kept)
