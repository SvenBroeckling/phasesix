from django.db import migrations, models


def convert_scenes(TableObject):
    """Scenes with an image become maps (their background colour is dropped);
    scenes without one are deleted. Objects that lay inside stay put."""
    TableObject.objects.filter(kind="scene", file="").delete()
    for scene in TableObject.objects.filter(kind="scene"):
        scene.kind = "map"
        if isinstance(scene.data, dict):
            scene.data.pop("background", None)
        scene.save(update_fields=["kind", "data"])


def forwards(apps, schema_editor):
    convert_scenes(apps.get_model("table", "TableObject"))


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0003_dice_preferences"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="tableobject",
            name="kind",
            field=models.CharField(
                choices=[
                    ("image", "image"),
                    ("map", "map"),
                    ("token", "token"),
                    ("audio", "audio"),
                    ("video", "video"),
                    ("note", "note"),
                ],
                max_length=10,
                verbose_name="kind",
            ),
        ),
    ]
