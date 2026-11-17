"""Give the weapons in FORCE_WEAPONS the keyword Force (Wucht).

Each weapon is matched by its id *and* its English name, so a database whose ids
differ skips the row instead of giving Force to the wrong weapon. A weapon that
has Force already keeps it with its value. Nothing else of a weapon is touched,
neither its other keywords nor any field.

The reverse removes the Force keywords of the listed weapons whose value is the
listed one. It cannot tell them from a Force keyword with the same value that a
weapon had before this migration, so such a weapon loses Force on the way back.
The reverse names every weapon it takes Force from, to check against the skip
list of the forward run.
"""

from django.db import migrations

#: (weapon id, name_en, force value). The list to swap when the selection changes.
FORCE_WEAPONS = [
    (134, "Morning Star", 1),  # Morgenstern
    (127, "Battle flail", 2),  # Kriegsflegel
    (15, "Warhammer", 1),  # Kriegshammer
    (143, "Forging hammer", 1),  # Schmiedehammer
    (149, "Mace", 1),  # Streitkolben
    (14, "Maul", 2),  # Treibhammer
    (151, "Tss'Glonx", 2),  # Tss'Glonx
    (154, "Sledgehammer", 1),  # Vorschlaghammer
    (153, "Tournament lance", 2),  # Turnierlanze
    (10, "Two-handed Sword", 1),  # Zweihänder
    (108, "Barbarian sword", 1),  # Barbarenschwert
    (13, "Battle Axe", 1),  # Kriegsaxt
    (152, "Tss'Krokk", 1),  # Tss'Krokk
    (51, "Barrett", 1),  # Barrett
    (94, "Gauss Rifle", 1),  # Gauss Gewehr
]


def matching_weapons(Weapon, rows=FORCE_WEAPONS):
    """``(matched, skipped)``: ``(weapon, value)`` pairs for the rows whose id and
    English name match, and ``(id, name_en, reason)`` for the others."""
    weapons = Weapon.objects.in_bulk([pk for pk, _name, _value in rows])
    matched, skipped = [], []
    for pk, name_en, value in rows:
        weapon = weapons.get(pk)
        if weapon is None:
            skipped.append((pk, name_en, "no weapon with this id"))
        elif weapon.name_en != name_en:
            skipped.append((pk, name_en, f"name is {weapon.name_en!r}"))
        else:
            matched.append((weapon, value))
    return matched, skipped


def log(message):
    print(f"\n  armory 0046: {message}", end="")


def add_force(apps, schema_editor, rows=FORCE_WEAPONS):
    Keyword = apps.get_model("armory", "Keyword")
    Weapon = apps.get_model("armory", "Weapon")
    WeaponKeyword = apps.get_model("armory", "WeaponKeyword")
    force = Keyword.objects.filter(identifier="force").first()
    if force is None:
        log("no keyword 'force', nothing to do")
        return []
    matched, skipped = matching_weapons(Weapon, rows)
    has_force = dict(
        WeaponKeyword.objects.filter(
            keyword=force, weapon__in=[weapon for weapon, _value in matched]
        ).values_list("weapon_id", "value")
    )
    for weapon, value in matched:
        if weapon.pk in has_force:
            skipped.append(
                (weapon.pk, weapon.name_en, f"has force {has_force[weapon.pk]} already")
            )
        else:
            WeaponKeyword.objects.create(weapon=weapon, keyword=force, value=value)
    if not matched:
        # A fresh database (tests) has none of the weapons, one line is enough.
        log(f"none of the {len(rows)} listed weapons found, nothing to do")
        return skipped
    for pk, name_en, reason in skipped:
        log(f"skipped weapon {pk} {name_en!r}: {reason}")
    return skipped


def remove_force(apps, schema_editor, rows=FORCE_WEAPONS):
    Keyword = apps.get_model("armory", "Keyword")
    Weapon = apps.get_model("armory", "Weapon")
    WeaponKeyword = apps.get_model("armory", "WeaponKeyword")
    force = Keyword.objects.filter(identifier="force").first()
    if force is None:
        return
    matched, _skipped = matching_weapons(Weapon, rows)
    for weapon, value in matched:
        deleted, _ = WeaponKeyword.objects.filter(
            weapon=weapon, keyword=force, value=value
        ).delete()
        if deleted:
            log(f"removed force {value} from weapon {weapon.pk} {weapon.name_en!r}")


class Migration(migrations.Migration):
    dependencies = [
        ("armory", "0045_force_keyword"),
    ]

    operations = [
        migrations.RunPython(add_force, remove_force),
    ]
