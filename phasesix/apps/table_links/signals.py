from django.db.models.signals import post_delete
from django.dispatch import receiver

from apps.table_links.models import GameLink


@receiver(post_delete, sender=GameLink)
def delete_game_with_its_scope(sender, instance, **kwargs):
    """A campaign's or plot's tables go with it, as before the switch: the
    link goes by CASCADE, its game (and with it the tables) here.

    Warning: deleting a ``GameLink`` deletes its ``Game`` with every table and
    object on it. To move a game to another campaign or plot, update the
    link's ``campaign``/``plot`` in place. Never delete the link and create a
    new one.
    """
    game_model = sender._meta.get_field("game").related_model
    game_model.objects.filter(pk=instance.game_id).delete()
