"""The characters of a wiki page that is deleted, on its own, with others or with its
world (``wiki_page_links``)."""

from django.db.models.signals import post_delete, pre_delete
from django.dispatch import receiver

from apps.worlds.models import WikiPage
from apps.worlds.wiki_page_links import copies_of, originals_of

ORIGINALS = "_originals_to_delete"


@receiver(pre_delete, sender=WikiPage)
def keep_what_copies_show(sender, instance, **kwargs):
    """The copies take the page's text and image before the delete clears their link,
    as far as everyone could read them."""
    for character in copies_of([instance]):
        taken = character.take_from_page(instance)
        if taken:
            character.save(update_fields=taken)
    originals = set(originals_of([instance]).values_list("pk", flat=True))
    setattr(instance, ORIGINALS, originals)


@receiver(post_delete, sender=WikiPage)
def delete_originals(sender, instance, **kwargs):
    """The original goes with its page. Not before it: the page protects it."""
    from apps.characters.models import Character

    originals = getattr(instance, ORIGINALS, None)
    if originals:
        Character.objects.filter(pk__in=originals).delete()
