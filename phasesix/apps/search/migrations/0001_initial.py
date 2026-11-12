import django.contrib.postgres.indexes
import django.contrib.postgres.search
import django.db.models.deletion
from django.contrib.postgres.operations import TrigramExtension, UnaccentExtension
from django.db import migrations, models

CONFIGS = (("search_german", "german"), ("search_english", "english"))

# There is no CREATE TEXT SEARCH CONFIGURATION IF NOT EXISTS: skip a config a
# superuser created beforehand (see .claude-herdr/report-SR2.md, deploy).
CREATE_CONFIGS = "".join(
    f"""DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_ts_config WHERE cfgname = '{name}') THEN
        CREATE TEXT SEARCH CONFIGURATION {name} (COPY = pg_catalog.{base});
        ALTER TEXT SEARCH CONFIGURATION {name}
            ALTER MAPPING FOR hword, hword_part, word WITH unaccent, {base}_stem;
    END IF;
END $$;"""
    for name, base in CONFIGS
)
DROP_CONFIGS = "".join(
    f"DROP TEXT SEARCH CONFIGURATION IF EXISTS {name};" for name, _ in CONFIGS
)


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("worlds", "0049_wiki_page_backdrop_image"),
    ]

    operations = [
        TrigramExtension(),
        UnaccentExtension(),
        migrations.RunSQL(CREATE_CONFIGS, DROP_CONFIGS),
        migrations.CreateModel(
            name="SearchDocument",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("kind", models.CharField(max_length=32)),
                ("object_id", models.PositiveBigIntegerField()),
                ("lang", models.CharField(max_length=2)),
                ("title", models.CharField(max_length=255)),
                ("title_key", models.CharField(max_length=255)),
                ("keywords", models.TextField(blank=True)),
                ("lead", models.TextField(blank=True)),
                ("body", models.TextField(blank=True)),
                ("context", models.CharField(blank=True, max_length=255)),
                ("url", models.CharField(max_length=500)),
                ("image", models.CharField(blank=True, max_length=255)),
                (
                    "vector",
                    django.contrib.postgres.search.SearchVectorField(null=True),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "twin_page",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="worlds.wikipage",
                    ),
                ),
                (
                    "world",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="worlds.world",
                    ),
                ),
            ],
            options={
                "indexes": [
                    django.contrib.postgres.indexes.GinIndex(
                        fields=["vector"], name="search_document_vector"
                    ),
                    django.contrib.postgres.indexes.GinIndex(
                        fields=["title_key"],
                        name="search_document_title_trgm",
                        opclasses=["gin_trgm_ops"],
                    ),
                    models.Index(
                        fields=["lang", "kind"], name="search_document_lang_kind"
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("kind", "object_id", "lang"),
                        name="search_document_unique",
                    )
                ],
            },
        ),
    ]
