"""What happens to foes, gods and characters when their wiki page goes.

A foe and an entity hold on to their page (``PROTECT``): whoever deletes the page
or its world releases the links first (``release_links``, an admin action and
``manage.py release_wiki_links``). The copies of a person's original never hold a
page. Every way takes the page's opening and image into the empty fields
(``ShowsWikiPage.take_from_page``), so nothing loses what it showed.

A person's original goes with its page. Signals do it (``signals``), as Django
doesn't call ``WikiPage.delete`` for a world's pages or several pages at once.
"""

from django.apps import apps
from django.db import transaction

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


def release_links(pages):
    """Unlink every foe, entity and copy of a character from ``pages`` (a queryset),
    each with the text and image it shows. The originals stay with their pages.
    Returns ``{model: how many}``."""
    released = {}
    with transaction.atomic():
        for objects in linked_objects(pages):
            released[objects.model] = len(objects)
            for obj in objects:
                obj.wiki_page = None
                # Saves the fields it takes from the page as well.
                obj.save(update_fields=["wiki_page"])
    return released
