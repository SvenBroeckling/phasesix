from django.db import migrations

DESCRIPTION_DE = (
    "Kommt nach Deckung und Parade mindestens ein Treffer beim Angegriffenen an, "
    "verringert sich sein Schutzpool um {X}, und er wird {X} m vom Angreifer "
    "weggestoßen, auch wenn er alle Treffer mit Schutz verhindert. Welche "
    "Schutzeinheiten er streicht, wählt er selbst. Hat er weniger Schutz übrig, "
    "streicht er den Rest. Ein Hindernis hält ihn auf."
)
DESCRIPTION_EN = (
    "If at least one hit reaches the target after cover and parry, the target's "
    "protection pool drops by {X} and the target is pushed back {X} m from the "
    "attacker, even if they prevent all hits with protection. The target chooses "
    "which protection units to remove. A target with less protection left loses "
    "all of it. An obstacle stops the push."
)


FORCE_DEFAULTS = {
    "name_de": "Wucht",
    "name_en": "Force",
    "description_de": DESCRIPTION_DE,
    "description_en": DESCRIPTION_EN,
    "ordering": 996,
    "is_evergreen": True,
    "show_in_dice_rolls": True,
    "show_in_summary": True,
}


def create_force_keyword(apps, schema_editor):
    """Create Force, but leave a "force" keyword that exists already as it is."""
    Keyword = apps.get_model("armory", "Keyword")
    keyword, created = Keyword.objects.get_or_create(
        identifier="force", defaults=FORCE_DEFAULTS
    )
    if not created:
        print(
            f"\n  armory 0045: keyword 'force' exists already (pk {keyword.pk}), left as it is"
        )


def delete_force_keyword(apps, schema_editor):
    """Delete Force only while it is unchanged and nothing uses it any more.

    The keyword stays if its texts or flags were changed (or it existed before
    and differs), or while weapon or weapon modification keywords still point
    to it, for example homebrew weapons, lore copies or rows from the admin.
    Deleting it would cascade those rows away, so going back never removes
    anything this migration did not create.
    """
    Keyword = apps.get_model("armory", "Keyword")
    WeaponKeyword = apps.get_model("armory", "WeaponKeyword")
    WeaponModificationKeyword = apps.get_model("armory", "WeaponModificationKeyword")
    keyword = Keyword.objects.filter(identifier="force").first()
    if keyword is None:
        return
    if not all(
        getattr(keyword, field) == value for field, value in FORCE_DEFAULTS.items()
    ):
        print(f"\n  armory 0045: keyword 'force' (pk {keyword.pk}) was changed, kept")
        return
    weapons = WeaponKeyword.objects.filter(keyword=keyword).count()
    modifications = WeaponModificationKeyword.objects.filter(keyword=keyword).count()
    if weapons or modifications:
        print(
            f"\n  armory 0045: keyword 'force' (pk {keyword.pk}) is still used by "
            f"{weapons} weapon and {modifications} modification keyword(s), kept"
        )
        return
    keyword.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("armory", "0044_copied_from"),
    ]

    operations = [
        migrations.RunPython(create_force_keyword, delete_force_keyword),
    ]
