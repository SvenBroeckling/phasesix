from django.db import migrations
from django.utils.text import slugify

MAX_LENGTH = 120


def skill_identifiers(skills):
    """Map each skill pk to a unique identifier slugified from its name."""
    identifiers = {}
    used = set()
    for skill in sorted(skills, key=lambda s: s.pk):
        base = slugify(skill.name_en or skill.name_de or "").replace("-", "_")
        base = base[: MAX_LENGTH - 10] or f"skill_{skill.pk}"
        identifier = base
        suffix = 2
        while identifier in used:
            identifier = f"{base}_{suffix}"
            suffix += 1
        used.add(identifier)
        identifiers[skill.pk] = identifier
    return identifiers


def backfill_skill_identifiers(apps, schema_editor):
    Skill = apps.get_model("rules", "Skill")
    skills = list(Skill.objects.all())
    identifiers = skill_identifiers(skills)
    for skill in skills:
        skill.identifier = identifiers[skill.pk]
    Skill.objects.bulk_update(skills, ["identifier"])


class Migration(migrations.Migration):
    dependencies = [
        ("rules", "0029_skill_identifier"),
    ]

    operations = [
        migrations.RunPython(backfill_skill_identifiers, migrations.RunPython.noop),
    ]
