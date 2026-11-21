"""Delete a user's lines and veils when their last character leaves a campaign.

A character's seat is its campaign and its owner (``campaign_id``,
``created_by_id``). When a saved or deleted character gave up a seat, the old
owner may no longer take part in the old campaign, and
``forget_former_participant`` deletes their marks there unless they still do.
That covers every path: removing a character, handing it to another player,
turning a PC into an NPC, deleting it, and any later one that saves the model.

``QuerySet.update`` and campaign deletion (``Character.campaign`` is
``SET_NULL``) send no signals. Campaign deletion cascades to the marks anyway,
and ``combined_limits`` and ``own_limits`` count current participants only,
so a mark left behind by an update never shows.
"""

from django.db.models.signals import post_delete, post_init, post_save
from django.dispatch import receiver

from apps.characters.models import Character
from apps.content_warnings.limits import forget_former_participant

SEAT = "_content_warnings_seat"


def _seat(character):
    """``(campaign_id, created_by_id)`` as loaded, None if either is deferred.

    Reads ``__dict__`` so a deferred field is not fetched for this.
    """
    values = character.__dict__
    if "campaign_id" not in values or "created_by_id" not in values:
        return None
    return values["campaign_id"], values["created_by_id"]


@receiver(post_init, sender=Character)
def remember_seat(sender, instance, **kwargs):
    setattr(instance, SEAT, _seat(instance))


@receiver(post_save, sender=Character)
def forget_on_leaving(sender, instance, raw=False, **kwargs):
    if raw:
        return
    old, new = getattr(instance, SEAT, None), _seat(instance)
    setattr(instance, SEAT, new)
    if old is not None and old != new:
        forget_former_participant(*old)


@receiver(post_delete, sender=Character)
def forget_on_delete(sender, instance, **kwargs):
    seat = getattr(instance, SEAT, None) or _seat(instance)
    if seat is not None:
        forget_former_participant(*seat)
