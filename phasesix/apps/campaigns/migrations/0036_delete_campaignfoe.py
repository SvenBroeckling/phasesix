from django.db import migrations


class Migration(migrations.Migration):
    """Foes of a campaign live in its plot; table foe tokens keep their health."""

    dependencies = [
        ("campaigns", "0035_remove_scene_and_handout"),
        # Both read CampaignFoe rows (forwards or backwards).
        ("plots", "0027_campaign_npcs_and_foes_into_plots"),
        # Was apps.table's migration; Taflor's 0001 holds that schema now.
        ("table", "0001_taflor_initial"),
    ]

    operations = [
        migrations.DeleteModel(
            name="CampaignFoe",
        ),
    ]
