from django.db import migrations

from apps.worlds.unique_slugify import unique_slugify


def create_missing_profiles(apps, schema_editor):
    User = apps.get_model("auth", "User")
    Profile = apps.get_model("portal", "Profile")

    for user in User.objects.filter(profile__isnull=True):
        profile = Profile(user=user)
        unique_slugify(profile, user.username)
        profile.save()


class Migration(migrations.Migration):

    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("portal", "0012_profile_settings_show_image_focus_button"),
    ]

    operations = [
        migrations.RunPython(create_missing_profiles, migrations.RunPython.noop),
    ]
