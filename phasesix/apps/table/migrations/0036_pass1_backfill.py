"""Pass 1 of the Taflor switch, backfill (SPEC §14.3 P1-b … P1-e, P1-j).

- P1-b: one ``Game`` + ``GameLink`` per campaign and per master plot that has tables.
- P1-b2 (OQ-2): the same for every other plot that has tables (a campaign plot, an
  orphan clone); production had none on 2026-12-05.
- P1-c: ``Table.game`` from ``campaign`` / ``plot``.
- P1-d: one ``ObjectLink`` per object with one of the six old foreign keys, and
  ``source`` = ``{"provider": "phasesix", "kind", "id"}`` for the four token sources.
- P1-e: ``TableProp.names`` from ``name_de`` / ``name_en``, blank names left out.
- P1-j: the stray keys ``salzSource`` and ``t1`` leave ``data``.

``modified_at`` of tables, objects and props stays as it was (queryset updates). An
object with two of the old keys stops the migration: it has no single source.
The way back is the backup restore of the runbook, so the reverse does nothing.
"""

from django.db import migrations

PROVIDER = "phasesix"
SOURCE_KINDS = {
    "character": "character",
    "foe": "foe",
    "character_foe": "pet",
    "character_vehicle": "vehicle",
}
TARGETS = (*SOURCE_KINDS, "handout", "location")
STRAY_KEYS = ("salzSource", "t1")
SYSTEM = "phasesix"
BATCH = 500


def create_games(apps):
    Table = apps.get_model("table", "Table")
    Game = apps.get_model("table", "Game")
    GameLink = apps.get_model("table_links", "GameLink")
    Campaign = apps.get_model("campaigns", "Campaign")
    Plot = apps.get_model("plots", "Plot")

    campaign_ids = set(
        Table.objects.filter(campaign__isnull=False).values_list("campaign_id", flat=True)
    )
    for campaign in Campaign.objects.filter(pk__in=campaign_ids).order_by("pk"):
        game = Game.objects.create(
            key=f"campaign-{campaign.pk}",
            name=campaign.name,
            system=SYSTEM,
            settings={},
            public_view=campaign.visibility == "public",
        )
        GameLink.objects.create(game=game, campaign=campaign)
        Table.objects.filter(campaign=campaign).update(game=game)

    plot_ids = set(
        Table.objects.filter(plot__isnull=False).values_list("plot_id", flat=True)
    )
    plots = Plot.objects.filter(pk__in=plot_ids).select_related("campaign")
    for plot in plots.order_by("pk"):
        # A master plot (no campaign, not cloned) and an orphan clone are
        # public to nobody; a campaign plot as public as its campaign.
        public = plot.campaign_id is not None and plot.campaign.visibility == "public"
        game = Game.objects.create(
            key=f"plot-{plot.pk}",
            name=plot.name,
            system=SYSTEM,
            settings={},
            public_view=public,
        )
        GameLink.objects.create(game=game, plot=plot)
        Table.objects.filter(plot=plot).update(game=game)

    left = list(Table.objects.filter(game__isnull=True).values_list("pk", flat=True))
    if left:
        raise RuntimeError(f"Tables without a campaign or plot: {left}")


def link_objects(apps):
    TableObject = apps.get_model("table", "TableObject")
    ObjectLink = apps.get_model("table_links", "ObjectLink")

    columns = [f"{target}_id" for target in TARGETS]
    linked = TableObject.objects.exclude(
        **{f"{target}__isnull": True for target in TARGETS}
    )
    # exclude(a=None, b=None) is "not all None": every object with any key.
    links, sources, ambiguous = [], {}, []
    for pk, *values in linked.values_list("pk", *columns).order_by("pk"):
        set_targets = [(t, v) for t, v in zip(TARGETS, values, strict=True) if v is not None]
        if len(set_targets) != 1:
            ambiguous.append(str(pk))
            continue
        target, target_id = set_targets[0]
        links.append(ObjectLink(table_object_id=pk, **{f"{target}_id": target_id}))
        if target in SOURCE_KINDS:
            sources[pk] = {
                "provider": PROVIDER,
                "kind": SOURCE_KINDS[target],
                "id": str(target_id),
            }
    if ambiguous:
        raise RuntimeError(
            f"Table objects with more than one source or plot item: {ambiguous}"
        )
    ObjectLink.objects.bulk_create(links, batch_size=BATCH)
    objects = []
    for obj in TableObject.objects.filter(pk__in=list(sources)).only("pk"):
        obj.source = sources[obj.pk]
        objects.append(obj)
    TableObject.objects.bulk_update(objects, ["source"], batch_size=BATCH)


def name_props(apps):
    TableProp = apps.get_model("table", "TableProp")
    props = []
    for prop in TableProp.objects.only("pk", "name_de", "name_en"):
        prop.names = {
            language: name
            for language, name in (("de", prop.name_de), ("en", prop.name_en))
            if name and name.strip()
        }
        props.append(prop)
    TableProp.objects.bulk_update(props, ["names"], batch_size=BATCH)


def strip_stray_keys(schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "UPDATE table_tableobject SET data = data - %s::text[] WHERE data ?| %s",
            [list(STRAY_KEYS), list(STRAY_KEYS)],
        )


def forward(apps, schema_editor):
    create_games(apps)
    link_objects(apps)
    name_props(apps)
    strip_stray_keys(schema_editor)


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0035_pass1_expand"),
        ("table_links", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forward, migrations.RunPython.noop, elidable=False),
    ]
