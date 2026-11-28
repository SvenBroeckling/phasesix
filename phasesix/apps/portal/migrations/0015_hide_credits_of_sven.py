"""The site owner, sven, is not credited as a creator (``Profile.hide_credits``).

Matched by username; a database without that user or profile is left as it is.
Going back turns the flag off again for that user.
"""

from django.db import migrations

USERNAME = "sven"


def hide(apps, schema_editor, value=True):
    Profile = apps.get_model("portal", "Profile")
    Profile.objects.filter(user__username=USERNAME).update(hide_credits=value)


def show(apps, schema_editor):
    hide(apps, schema_editor, value=False)


class Migration(migrations.Migration):
    dependencies = [
        ("portal", "0014_profile_hide_credits"),
    ]

    operations = [migrations.RunPython(hide, show)]
