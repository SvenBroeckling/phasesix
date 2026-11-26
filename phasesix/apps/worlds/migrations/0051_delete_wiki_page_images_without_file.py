from django.db import migrations
from django.db.models import Q


def delete_images_without_file(apps, schema_editor):
    """Delete wiki page images that have no file.

    An upload without a file used to store such a row (fixed in the upload view),
    and every page embedding its wiki tag then failed. Nothing refers to a
    WikiPageImage by foreign key, and without a file there is no file or
    thumbnail to remove.
    """
    WikiPageImage = apps.get_model("worlds", "WikiPageImage")
    deleted, _ = WikiPageImage.objects.filter(
        Q(image="") | Q(image__isnull=True)
    ).delete()
    print(
        f"\n  worlds 0051: deleted {deleted} wiki page image(s) without a file", end=""
    )


class Migration(migrations.Migration):
    dependencies = [
        ("worlds", "0050_visible_to_players"),
    ]

    operations = [
        migrations.RunPython(delete_images_without_file, migrations.RunPython.noop),
    ]
