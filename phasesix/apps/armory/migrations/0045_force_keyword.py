from django.db import migrations

DESCRIPTION_DE = (
    "Kommt nach Deckung und Parade mindestens ein Treffer beim Angegriffenen an, "
    "streicht er {X} Schutzeinheiten seiner Wahl aus seinem Schutzpool und wird {X} Meter "
    "vom Angreifer weggestoßen. Das gilt auch, wenn er alle Treffer mit Schutz verhindert. "
    "Hat er weniger Schutz, streicht er den Rest. Ein Hindernis hält ihn auf."
)
DESCRIPTION_EN = (
    "If at least one hit reaches the target after cover and parry, the target removes {X} "
    "protection units of their choice from their protection pool and is pushed back {X} metres "
    "from the attacker. This applies even if the target prevents all hits with protection. "
    "A target with less protection removes what is left. An obstacle stops the push."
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
    """Delete Force only while it is still the keyword this migration created.

    A "force" keyword whose texts were changed afterwards (or that existed before
    and differs) stays, so going back never deletes someone else's keyword and
    the weapon keywords that hang on it.
    """
    Keyword = apps.get_model("armory", "Keyword")
    keyword = Keyword.objects.filter(identifier="force").first()
    if keyword is None:
        return
    if all(getattr(keyword, field) == value for field, value in FORCE_DEFAULTS.items()):
        keyword.delete()
    else:
        print(f"\n  armory 0045: keyword 'force' (pk {keyword.pk}) was changed, kept")


class Migration(migrations.Migration):
    dependencies = [
        ("armory", "0044_copied_from"),
    ]

    operations = [
        migrations.RunPython(create_force_keyword, delete_force_keyword),
    ]
