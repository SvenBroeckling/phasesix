from django.db import migrations

# The Lizard Folk (Echsen) of Tirakan: a lineage and its template, both for
# NPCs only. A database without the Tirakan extension (tests, a fresh install)
# gets neither; one that already has them is left alone.
WORLD = "tirakan"

LINEAGE = {
    "name_de": "Echsen",
    "name_en": "Lizard Folk",
    "description_de": (
        "Die Echsen stammen aus der Dämonensphäre und tauchen im 4. Jahrhundert "
        "auf Tirakan auf. Unter der Echsenpriesterin Telatoon übernehmen sie "
        "bald die Heeresführung der Minotauren und tragen den Krieg nach "
        "Yadosien und Gasdaria. Ihre Krieger sind menschengroß, tragen leichte "
        "Kettenhemden und kämpfen mit Speer und Schwert; ihre Priester wirken "
        "eine fremdartige Magie, die Nicht-Echsen bisher nicht erlernen können. "
        "Kein Leben ist ihnen etwas wert, nicht einmal ihr eigenes. Ihre "
        "Schwäche ist die Kälte der Nacht, die sie träge macht."
    ),
    "description_en": (
        "The Lizard Folk come from the demon sphere and appear on Tirakan in the "
        "4th century. Under the lizard priestess Telatoon they soon take over "
        "the command of the Minotaur armies and carry the war into Yadosia and "
        "Gasdaria. Their warriors are human-sized, wear light chain mail and "
        "fight with spear and sword; their priests work an alien magic that no "
        "one but a lizard has yet been able to learn. No life is worth anything "
        "to them, not even their own. Their weakness is the cold of the night, "
        "which makes them sluggish."
    ),
    # As the other lineages of Tirakan.
    "base_max_health": 10,
    "base_max_stress": 6,
    "base_sockets_head": 2,
    "template_points": 20,
    "npc_only": True,
}

TEMPLATE = {
    "name_de": "Echsen",
    "name_en": "Lizard Folk",
    "rules_de": (
        "*Schuppenhaut*: Harte Schuppen schützen Echsen wie eine leichte "
        "Rüstung.\n\n"
        "*Kaltblütig*: Echsen brauchen die Wärme der Sonne. In der Kälte der "
        "Nacht, bei Frost oder in eisigem Wasser halbiert sich ihre "
        "Bewegungsreichweite, und bei allen Proben, bei denen es auf Bewegung "
        "ankommt (etwa *Nahkampf*, *Akrobatik* oder *Heimlichkeit*), würfeln "
        "sie 2 Würfel weniger, bis sie sich an einem Feuer oder in der Sonne "
        "aufgewärmt haben. Die zehn Hohepriester Telatoons kennen diese "
        "Schwäche nicht.\n\n"
        "*Witterung*: Echsen riechen mit ihrer gespaltenen Zunge. Bei allen "
        "*Wahrnehmungsproben*, bei denen ein Geruch hilft, etwa um Blut, eine "
        "Fährte oder einen Versteckten aufzuspüren, erhalten Echsen 2 Würfel "
        "zusätzlich.\n\n"
        "*Amphibisch*: Echsen schwimmen so schnell, wie sie gehen, und bleiben "
        "mehrere Minuten unter Wasser.\n\n"
        "*Echsenmagie*: Nur Echsen können Echsenmagie erlernen; allen anderen "
        "Wesen bleibt sie verschlossen."
    ),
    "rules_en": (
        "*Scaled hide*: Hard scales protect the Lizard Folk like light "
        "armour.\n\n"
        "*Cold-blooded*: The Lizard Folk need the warmth of the sun. In the cold "
        "of the night, in frost or in icy water their movement range is halved, "
        "and they roll 2 dice fewer on every roll that depends on movement "
        "(such as *hand to hand combat*, *acrobatics* or *stealth*) until they "
        "have warmed up at a fire or in the sun. Telatoon's ten high priests do "
        "not share this weakness.\n\n"
        "*Keen scent*: The Lizard Folk smell with their forked tongues. On every "
        "*perception* roll a scent can help with, such as tracking blood, a "
        "trail or someone hiding, they get 2 additional dice.\n\n"
        "*Amphibious*: The Lizard Folk swim as fast as they walk and stay under "
        "water for several minutes.\n\n"
        "*Lizard Folk Magick*: Only the Lizard Folk can learn Lizard Folk "
        "Magick; it stays closed to every other being."
    ),
    "cost": 0,
    "npc_only": True,
}

# Rows of the template's modifiers, looked up by name; a missing attribute,
# skill, knowledge or spell origin only drops that part of its row.
MODIFIERS = (
    {
        "aspect": "base_protection",
        "aspect_modifier": 1,
        "attribute": "strength",
        "attribute_modifier": 1,
        "skill": "Intimidation",
        "skill_modifier": 2,
    },
    {
        "attribute": "resistance",
        "attribute_modifier": 1,
        "skill": "Hand to Hand Combat",
        "skill_modifier": 1,
        "knowledge": "Swimming",
        "knowledge_modifier": 2,
    },
    {
        "attribute": "endurance",
        "attribute_modifier": 1,
        "skill": "Stealth",
        "skill_modifier": 1,
        "unlocks_spell_origin": "Lizard Folk Magick",
    },
)


def modifier_values(apps, row):
    """The ``TemplateModifier`` fields of ``row``, with the names looked up."""
    lookups = {
        "attribute": (apps.get_model("rules", "Attribute"), "identifier"),
        "skill": (apps.get_model("rules", "Skill"), "name_en"),
        "knowledge": (apps.get_model("rules", "Knowledge"), "name_en"),
        "unlocks_spell_origin": (apps.get_model("magic", "SpellOrigin"), "name_en"),
    }
    values = {}
    for name, value in row.items():
        if name not in lookups:
            values[name] = value
            continue
        model, field = lookups[name]
        obj = model.objects.filter(**{field: value}).order_by("pk").first()
        if obj is not None:
            values[name] = obj
    for name in ("attribute", "skill", "knowledge"):
        if name not in values:
            values.pop(f"{name}_modifier", None)
    return values


def lineage_category(apps, world):
    """The template category of the world's lineage templates."""
    Template = apps.get_model("rules", "Template")
    template = (
        Template.objects.filter(lineage__extensions=world)
        .select_related("category")
        .order_by("pk")
        .first()
    )
    return template.category if template is not None else None


def add_lizard_folk(apps, schema_editor):
    Extension = apps.get_model("rules", "Extension")
    Lineage = apps.get_model("rules", "Lineage")
    Template = apps.get_model("rules", "Template")

    world = Extension.objects.filter(identifier=WORLD).first()
    if world is None:
        return
    if Lineage.objects.filter(extensions=world, name_de=LINEAGE["name_de"]).exists():
        return
    category = lineage_category(apps, world)
    if category is None:
        return

    template = Template.objects.create(category=category, **TEMPLATE)
    template.extensions.add(world)
    for row in MODIFIERS:
        template.templatemodifier_set.create(**modifier_values(apps, row))

    lineage = Lineage.objects.create(template=template, **LINEAGE)
    lineage.extensions.add(world)


def remove_lizard_folk(apps, schema_editor):
    """Remove what ``add_lizard_folk`` made; characters keep what they use."""
    Lineage = apps.get_model("rules", "Lineage")
    Template = apps.get_model("rules", "Template")
    Character = apps.get_model("characters", "Character")
    CharacterTemplate = apps.get_model("characters", "CharacterTemplate")

    lineages = Lineage.objects.filter(
        extensions__identifier=WORLD, name_de=LINEAGE["name_de"], npc_only=True
    )
    templates = Template.objects.filter(
        extensions__identifier=WORLD, name_de=TEMPLATE["name_de"], npc_only=True
    )
    lineages.exclude(pk__in=Character.objects.values("lineage_id")).delete()
    templates.exclude(
        pk__in=CharacterTemplate.objects.values("template_id")
    ).exclude(
        pk__in=Lineage.objects.filter(template__isnull=False).values("template_id")
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("characters", "0041_remove_character_npc_campaign"),
        ("magic", "0016_remove_basespell_essential_enabled_and_more"),
        ("rules", "0029_lineage_npc_only_template_npc_only"),
    ]

    operations = [migrations.RunPython(add_lizard_folk, remove_lizard_folk)]
