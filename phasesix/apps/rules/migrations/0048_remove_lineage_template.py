from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("rules", "0047_lineage_template_to_variant")]

    operations = [migrations.RemoveField(model_name="lineage", name="template")]
