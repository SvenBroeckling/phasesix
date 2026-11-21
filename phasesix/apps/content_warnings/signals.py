"""Delete lines and veils that lose their campaign, user or topic.

``Limit`` rows are invisible to Django's collector (``DO_NOTHING`` keys, see
the model), so the admin's delete confirmation never lists them. Deleting a
campaign, a user or an own topic removes their marks here, in ``pre_delete``,
before the row itself goes.

A user's marks also go when their last character leaves a campaign.

A character's seat is its campaign and its owner (``campaign_id``,
``created_by_id``). When a saved or deleted character gave up a seat, the old
owner may no longer take part in the old campaign, and
``forget_former_participant`` deletes their marks there unless they still do.
That covers every path: removing a character, handing it to another player,
turning a PC into an NPC, deleting it, and any later one that saves the model.

``QuerySet.update`` and campaign deletion (``Character.campaign`` is
``SET_NULL``) send no signals. Campaign deletion removes the marks anyway
(``delete_campaign_limits``), and ``combined_limits`` and ``own_limits``
count current participants only, so a mark left behind by an update never
shows.
"""

from django.contrib.auth.models import User
from django.db.models.signals import post_delete, post_init, post_save, pre_delete
from django.dispatch import receiver

from apps.campaigns.models import Campaign
from apps.characters.models import Character
from apps.content_warnings.limits import forget_former_participant
from apps.content_warnings.models import CampaignTopic, Limit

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


@receiver(pre_delete, sender=Campaign)
def delete_campaign_limits(sender, instance, **kwargs):
    Limit.objects.filter(campaign_id=instance.pk).delete()


@receiver(pre_delete, sender=User)
def delete_user_limits(sender, instance, **kwargs):
    Limit.objects.filter(user_id=instance.pk).delete()


@receiver(pre_delete, sender=CampaignTopic)
def delete_topic_limits(sender, instance, **kwargs):
    Limit.objects.filter(topic_id=instance.pk).delete()
