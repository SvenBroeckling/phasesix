from django.db import migrations

# The starter catalogue: categories with their topics, in catalogue order.
# A topic is (identifier, English name, German name, English note, German note,
# common). Staff extend and change it in the admin afterwards.
CATALOGUE = (
    (
        "violence",
        "Violence and gore",
        "Gewalt und Blut",
        (
            (
                "graphic-violence",
                "Graphic violence",
                "Explizite Gewalt",
                "Injuries described in detail",
                "Ausführlich beschriebene Verletzungen",
                True,
            ),
            ("blood-and-gore", "Blood and gore", "Blut und Gore", "", "", True),
            ("torture", "Torture", "Folter", "", "", True),
            (
                "mutilation",
                "Mutilation, dismemberment",
                "Verstümmelung, Zerstückelung",
                "",
                "",
                False,
            ),
            (
                "murder",
                "Murder",
                "Mord",
                "Also killing the defenceless",
                "Auch das Töten von Wehrlosen",
                False,
            ),
            ("cannibalism", "Cannibalism", "Kannibalismus", "", "", False),
            (
                "character-death",
                "Character death",
                "Tod von Spielercharakteren",
                "",
                "",
                False,
            ),
            (
                "player-versus-player",
                "Player versus player",
                "Konflikte zwischen Spielercharakteren (PvP)",
                "Includes betrayal and secrets",
                "Auch Verrat und Geheimnisse untereinander",
                True,
            ),
        ),
    ),
    (
        "horror",
        "Horror and fear",
        "Horror und Angst",
        (
            ("horror", "Horror, dread", "Horror und Grusel", "", "", True),
            (
                "body-horror",
                "Body horror",
                "Body-Horror",
                "Bodies changing against their will",
                "Körper, die sich ungewollt verändern",
                True,
            ),
            (
                "demons-possession",
                "Demons, possession, occult rituals",
                "Dämonen, Besessenheit, okkulte Rituale",
                "Includes ritual sacrifice",
                "Auch Ritualopfer",
                False,
            ),
            (
                "mind-control",
                "Mind control",
                "Gedankenkontrolle",
                "Losing control of one's own character",
                "Die Kontrolle über die eigene Figur verlieren",
                False,
            ),
            (
                "gaslighting",
                "Gaslighting, manipulation",
                "Gaslighting, psychische Manipulation",
                "",
                "",
                False,
            ),
            (
                "isolation-paranoia",
                "Isolation, paranoia",
                "Isolation, Paranoia",
                "",
                "",
                False,
            ),
            (
                "parasites",
                "Parasites, infestation",
                "Parasiten, befallene Körper",
                "",
                "",
                False,
            ),
        ),
    ),
    (
        "phobias",
        "Phobias",
        "Phobien",
        (
            ("spiders", "Spiders", "Spinnen", "", "", True),
            (
                "vermin",
                "Insects, rats, vermin",
                "Insekten, Ratten, Ungeziefer",
                "",
                "",
                False,
            ),
            ("snakes", "Snakes", "Schlangen", "", "", False),
            ("clowns-dolls", "Clowns, dolls", "Clowns, Puppen", "", "", False),
            (
                "confined-spaces",
                "Confined spaces",
                "Enge Räume",
                "Claustrophobia, being buried alive",
                "Klaustrophobie, lebendig begraben werden",
                False,
            ),
            (
                "eyes",
                "Eyes, eye injury",
                "Augen, Augenverletzungen",
                "",
                "",
                False,
            ),
            (
                "needles-dentists",
                "Needles, dentists",
                "Spritzen, Zahnärzte",
                "",
                "",
                False,
            ),
        ),
    ),
    (
        "romance-and-sex",
        "Romance and sex",
        "Romantik und Sex",
        (
            ("romance", "Romance", "Romantik", "", "", False),
            (
                "romance-player-characters",
                "Romance or sex involving player characters",
                "Romantik oder Sex mit Spielercharakteren",
                "Between player characters, or with NPCs",
                "Zwischen Spielercharakteren oder mit NSCs",
                True,
            ),
            (
                "sex-fade-to-black",
                "Sex, fade to black",
                "Sex, nur angedeutet",
                "",
                "",
                False,
            ),
            (
                "sex-explicit",
                "Sex, described explicitly",
                "Sex, explizit beschrieben",
                "Includes nudity",
                "Auch Nacktheit",
                True,
            ),
            (
                "sexual-violence",
                "Sexual violence",
                "Sexualisierte Gewalt",
                "",
                "",
                True,
            ),
            (
                "sexual-harassment",
                "Sexual harassment",
                "Sexuelle Belästigung",
                "",
                "",
                False,
            ),
            ("incest", "Incest", "Inzest", "", "", False),
        ),
    ),
    (
        "abuse",
        "Abuse and harm to the vulnerable",
        "Missbrauch und Gewalt gegen Schutzlose",
        (
            (
                "harm-to-children",
                "Harm to children",
                "Gewalt gegen Kinder",
                "Includes abuse and death of children",
                "Auch Missbrauch und Tod von Kindern",
                True,
            ),
            (
                "harm-to-animals",
                "Harm to animals",
                "Gewalt gegen Tiere",
                "Cruelty, hunting in detail",
                "Tierquälerei, ausführlich beschriebene Jagd",
                True,
            ),
            (
                "death-of-pets",
                "Death of pets or companions",
                "Tod von Haus- und Begleittieren",
                "",
                "",
                False,
            ),
            (
                "domestic-violence",
                "Domestic violence",
                "Häusliche Gewalt",
                "",
                "",
                True,
            ),
            (
                "abusive-relationships",
                "Abusive relationships",
                "Missbrauch in Beziehungen",
                "",
                "",
                False,
            ),
            (
                "bullying",
                "Bullying, humiliation",
                "Mobbing, Demütigung",
                "",
                "",
                False,
            ),
            (
                "slavery",
                "Slavery, human trafficking",
                "Sklaverei, Menschenhandel",
                "",
                "",
                True,
            ),
            (
                "kidnapping",
                "Kidnapping, captivity",
                "Entführung, Gefangenschaft",
                "Includes restraint and paralysis",
                "Auch Fesselung und Lähmung",
                False,
            ),
        ),
    ),
    (
        "discrimination",
        "Discrimination",
        "Diskriminierung",
        (
            (
                "racism",
                "Racism",
                "Rassismus",
                "Includes racism between fantasy peoples",
                "Auch Rassismus zwischen Fantasy-Völkern",
                True,
            ),
            ("sexism", "Sexism", "Sexismus", "", "", True),
            (
                "homophobia-transphobia",
                "Homophobia, transphobia",
                "Queerfeindlichkeit",
                "",
                "",
                True,
            ),
            (
                "other-discrimination",
                "Classism and other discrimination",
                "Klassismus und andere Diskriminierung",
                "For example disability, looks or age",
                "Etwa wegen einer Behinderung, des Aussehens oder des Alters",
                False,
            ),
            (
                "real-world-religion",
                "Real-world religion",
                "Reale Religionen",
                "",
                "",
                False,
            ),
            (
                "colonialism",
                "Colonialism, cultural stereotypes",
                "Kolonialismus, kulturelle Klischees",
                "",
                "",
                False,
            ),
        ),
    ),
    (
        "mental-health",
        "Mental health",
        "Psychische Gesundheit",
        (
            ("suicide", "Suicide", "Suizid", "", "", True),
            ("self-harm", "Self-harm", "Selbstverletzung", "", "", True),
            (
                "mental-illness",
                "Depression, mental illness",
                "Depression, psychische Erkrankungen",
                "",
                "",
                False,
            ),
            (
                "madness-mechanic",
                '"Madness" as a game mechanic',
                '"Wahnsinn" als Spielmechanik',
                "Sanity rules in horror games",
                "Stabilitätsregeln in Horrorspielen",
                False,
            ),
            (
                "grief",
                "Grief, loss of loved ones",
                "Trauer, Verlust von Angehörigen",
                "",
                "",
                False,
            ),
        ),
    ),
    (
        "body-and-medical",
        "Body and medical",
        "Körper und Medizin",
        (
            (
                "serious-illness",
                "Serious illness",
                "Schwere Krankheit",
                "For example cancer",
                "Zum Beispiel Krebs",
                False,
            ),
            (
                "pregnancy",
                "Pregnancy, miscarriage, abortion",
                "Schwangerschaft, Fehlgeburt, Schwangerschaftsabbruch",
                "",
                "",
                True,
            ),
            (
                "human-experimentation",
                "Human experimentation",
                "Menschenversuche",
                "",
                "",
                False,
            ),
            (
                "starvation",
                "Starvation, thirst, exposure",
                "Verhungern, Verdursten, Erfrieren",
                "",
                "",
                False,
            ),
            (
                "bodily-fluids",
                "Bodily fluids, disgust",
                "Körperflüssigkeiten, Ekel",
                "",
                "",
                False,
            ),
        ),
    ),
    (
        "substances-gambling-language",
        "Substances, gambling and language",
        "Rauschmittel, Glücksspiel und Sprache",
        (
            ("alcohol", "Alcohol", "Alkohol", "", "", False),
            ("drug-use", "Drug use, addiction", "Drogenkonsum, Sucht", "", "", True),
            ("gambling", "Gambling", "Glücksspiel", "", "", False),
            ("strong-language", "Strong language", "Derbe Sprache", "", "", False),
        ),
    ),
    (
        "real-world",
        "Real-world topics",
        "Reale Themen",
        (
            ("war", "War", "Krieg", "", "", True),
            ("genocide", "Genocide", "Völkermord", "", "", False),
            ("terrorism", "Terrorism", "Terrorismus", "", "", False),
            (
                "state-violence",
                "Police violence, state repression",
                "Polizeigewalt, staatliche Repression",
                "",
                "",
                False,
            ),
            (
                "natural-disasters",
                "Natural disasters, extreme weather",
                "Naturkatastrophen, Unwetter",
                "",
                "",
                False,
            ),
            (
                "historical-crimes",
                "Nazism and other historical crimes",
                "Nationalsozialismus und andere historische Verbrechen",
                "",
                "",
                False,
            ),
        ),
    ),
)


def _rows():
    """``(category identifier, category defaults, [(identifier, defaults)])``."""
    for category_position, (identifier, name_en, name_de, topics) in enumerate(
        CATALOGUE, start=1
    ):
        category = {
            "name_de": name_de,
            "name_en": name_en,
            "ordering": category_position * 10,
        }
        warnings = [
            (
                topic_identifier,
                {
                    "name_de": topic_de,
                    "name_en": topic_en,
                    "description_de": note_de,
                    "description_en": note_en,
                    "is_common": common,
                    "ordering": topic_position * 10,
                },
            )
            for topic_position, (
                topic_identifier,
                topic_en,
                topic_de,
                note_en,
                note_de,
                common,
            ) in enumerate(topics, start=1)
        ]
        yield identifier, category, warnings


def seed(apps, schema_editor):
    """Create the catalogue; rows whose identifier exists already stay as they are."""
    Category = apps.get_model("content_warnings", "ContentWarningCategory")
    ContentWarning = apps.get_model("content_warnings", "ContentWarning")
    for identifier, category_defaults, warnings in _rows():
        category, _created = Category.objects.get_or_create(
            identifier=identifier, defaults=category_defaults
        )
        for warning_identifier, defaults in warnings:
            ContentWarning.objects.get_or_create(
                identifier=warning_identifier,
                defaults={"category": category, **defaults},
            )


def unseed(apps, schema_editor):
    """Delete the catalogue rows this migration made, unless they changed since
    or a campaign, a plot or a line or veil uses them: deleting those would
    cascade into what users wrote. Categories go once they hold no topic."""
    Category = apps.get_model("content_warnings", "ContentWarningCategory")
    ContentWarning = apps.get_model("content_warnings", "ContentWarning")
    used = set()
    for model_name in ("CampaignContentWarning", "PlotContentWarning", "Limit"):
        model = apps.get_model("content_warnings", model_name)
        used.update(
            model.objects.filter(warning__isnull=False).values_list(
                "warning_id", flat=True
            )
        )
    kept = []
    for identifier, category_defaults, warnings in _rows():
        for warning_identifier, defaults in warnings:
            warning = ContentWarning.objects.filter(
                identifier=warning_identifier
            ).first()
            if warning is None:
                continue
            unchanged = all(
                getattr(warning, field) == value for field, value in defaults.items()
            )
            if warning.pk in used or not unchanged:
                kept.append(warning_identifier)
                continue
            warning.delete()
        category = Category.objects.filter(identifier=identifier).first()
        if category is not None and not ContentWarning.objects.filter(
            category=category
        ).exists():
            category.delete()
    if kept:
        print(
            "\n  content_warnings 0002: kept changed or used topics: "
            + ", ".join(kept)
        )


class Migration(migrations.Migration):
    dependencies = [("content_warnings", "0001_initial")]

    operations = [migrations.RunPython(seed, unseed)]
