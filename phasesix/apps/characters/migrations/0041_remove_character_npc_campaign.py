from django.db import migrations


def refill_npc_campaign(apps, schema_editor):
    """Reverse: an NPC of a campaign plot gets the plot's campaign again."""
    Character = apps.get_model("characters", "Character")
    Plot = apps.get_model("plots", "Plot")
    for plot in Plot.objects.filter(campaign__isnull=False):
        Character.objects.filter(plot=plot, campaign__isnull=True).update(
            npc_campaign_id=plot.campaign_id
        )


class Migration(migrations.Migration):
    """The campaign of an NPC is the campaign of its plot from now on."""

    dependencies = [
        ("characters", "0040_backfill_plot_npc_campaign"),
        ("plots", "0027_campaign_npcs_and_foes_into_plots"),
    ]

    operations = [
        migrations.RunPython(migrations.RunPython.noop, refill_npc_campaign),
        migrations.RemoveField(
            model_name="character",
            name="npc_campaign",
        ),
    ]
