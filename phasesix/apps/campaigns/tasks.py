from celery import shared_task


@shared_task
def post_roll_to_discord(roll_id, header=None):
    """Post the saved roll ``roll_id`` to its campaign's Discord webhook
    (``consumers.send_saved_roll_to_discord``), off the socket or request that
    rolled it. ``header`` replaces the roll's own in the message, e.g. a table
    roll's "Hound: Initiative". Nothing if the roll is gone."""
    from apps.campaigns import consumers
    from apps.campaigns.models import Roll

    roll = (
        Roll.objects.select_related("campaign", "character").filter(pk=roll_id).first()
    )
    if roll is not None:
        consumers.send_saved_roll_to_discord(roll, header)
