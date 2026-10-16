from django.db import migrations


def copy_campaign_foes(apps, schema_editor):
    """Foe tokens keep the foe and the health of their CampaignFoe themselves."""
    TableObject = apps.get_model("table", "TableObject")
    tokens = TableObject.objects.filter(campaign_foe__isnull=False).select_related(
        "campaign_foe__foe"
    )
    for token in tokens.iterator():
        campaign_foe = token.campaign_foe
        data = token.data if isinstance(token.data, dict) else {}
        token.foe_id = campaign_foe.foe_id
        token.data = {
            **data,
            "health": {"value": campaign_foe.health, "max": campaign_foe.foe.health},
        }
        token.save(update_fields=["foe", "data"])


def restore_campaign_foes(apps, schema_editor):
    """Give every foe token a CampaignFoe of its own, with the token's health."""
    TableObject = apps.get_model("table", "TableObject")
    CampaignFoe = apps.get_model("campaigns", "CampaignFoe")
    tokens = TableObject.objects.filter(foe__isnull=False).select_related(
        "foe", "table"
    )
    for token in tokens.iterator():
        data = token.data if isinstance(token.data, dict) else {}
        health = data.get("health")
        value = health.get("value") if isinstance(health, dict) else None
        if not isinstance(value, int) or isinstance(value, bool):
            value = token.foe.health
        token.campaign_foe = CampaignFoe.objects.create(
            campaign_id=token.table.campaign_id, foe=token.foe, health=value
        )
        token.save(update_fields=["campaign_foe"])


class Migration(migrations.Migration):
    # On PostgreSQL a table whose rows were just changed under a deferred
    # foreign key can't be altered in the same transaction, so the schema
    # changes around this copy are migrations of their own.
    dependencies = [
        ("table", "0012_tableobject_foe"),
    ]

    operations = [
        migrations.RunPython(copy_campaign_foes, restore_campaign_foes),
    ]
