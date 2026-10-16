from django.db import migrations


def backfill_plot_npc_campaign(apps, schema_editor):
    """An NPC of a campaign plot belongs to that campaign, so it is a table token."""
    Character = apps.get_model("characters", "Character")
    campaign_ids = (
        Character.objects.filter(
            plot__campaign__isnull=False,
            npc_campaign__isnull=True,
            campaign__isnull=True,
        )
        .values_list("plot__campaign_id", flat=True)
        .distinct()
    )
    for campaign_id in list(campaign_ids):
        Character.objects.filter(
            plot__campaign_id=campaign_id,
            npc_campaign__isnull=True,
            campaign__isnull=True,
        ).update(npc_campaign_id=campaign_id)


class Migration(migrations.Migration):
    dependencies = [
        ("characters", "0039_characterreputationaward"),
        ("plots", "0013_plot_campaign_plot_cloned_from"),
    ]

    operations = [
        migrations.RunPython(backfill_plot_npc_campaign, migrations.RunPython.noop),
    ]
