from django.db import migrations

# The former GM-only root element for NPCs and foes without a scene (plots/0027).
HOLDING_ELEMENT_NAME = "NPCs and foes"
# What a holding element that still has notes or parts is called afterwards.
NOTES_NAME = "Notes"


def _give_plots(model, through, item_field, report):
    """Every handout or location gets the plot of its first link; one that no
    element links is unreachable and goes."""
    first_plot = {}
    plots = {}
    for item_id, plot_id in (
        through.objects.order_by("pk")
        .values_list(f"{item_field}_id", "plotelement__plot_id")
        .iterator()
    ):
        first_plot.setdefault(item_id, plot_id)
        plots.setdefault(item_id, set()).add(plot_id)
    for item_id, plot_id in first_plot.items():
        model.objects.filter(pk=item_id).update(plot_id=plot_id)
    shared = sorted(item_id for item_id, ids in plots.items() if len(ids) > 1)
    orphans = list(
        model.objects.filter(plot__isnull=True)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    model.objects.filter(pk__in=orphans).delete()
    name = model._meta.model_name
    if shared:
        report.append(f"{name}s in more than one plot, kept in the first: {shared}")
    if orphans:
        report.append(f"{name}s no element linked, deleted: {orphans}")


def fill_unassigned_pool(apps, schema_editor):
    """Move the plots' content into the unassigned pool.

    Handouts and locations get their plot from their links. The foe pool gets
    every foe an element links and the plot lore foes of masters. Holding
    elements ("NPCs and foes") lose their hidden links to their plot's NPCs
    and to foes, handouts and locations, which stay on the plot unassigned.
    Links players see are kept: players see an item through any visible link,
    and an unassigned one only the game master sees. A holding element with
    nothing left (no parts, no texts, no links) is deleted, any other is
    renamed "Notes" and kept as a chapter, visible or not as before.
    """
    Foe = apps.get_model("rules", "Foe")
    Handout = apps.get_model("plots", "Handout")
    Location = apps.get_model("plots", "Location")
    PlotElement = apps.get_model("plots", "PlotElement")
    PlotElementFoe = apps.get_model("plots", "PlotElementFoe")
    PlotElementHandout = apps.get_model("plots", "PlotElementHandout")
    PlotElementLocation = apps.get_model("plots", "PlotElementLocation")
    PlotElementNpc = apps.get_model("plots", "PlotElementNpc")
    PlotFoe = apps.get_model("plots", "PlotFoe")
    report = []

    _give_plots(Handout, PlotElementHandout, "handout", report)
    _give_plots(Location, PlotElementLocation, "location", report)

    pairs = set(
        PlotElementFoe.objects.values_list("plotelement__plot_id", "foe_id").distinct()
    )
    pairs |= set(
        Foe.objects.filter(
            is_homebrew=True,
            homebrew_plot__isnull=False,
            homebrew_plot__campaign__isnull=True,
            homebrew_plot__cloned_from__isnull=True,
        ).values_list("homebrew_plot_id", "pk")
    )
    PlotFoe.objects.bulk_create(
        [PlotFoe(plot_id=plot_id, foe_id=foe_id) for plot_id, foe_id in sorted(pairs)],
        ignore_conflicts=True,
    )

    renamed = []
    kept_visible = []
    throughs = (PlotElementFoe, PlotElementHandout, PlotElementLocation, PlotElementNpc)
    holding = PlotElement.objects.filter(parent=None, name=HOLDING_ELEMENT_NAME)
    for element in holding.order_by("pk"):
        hidden = {"plotelement": element, "is_visible": False}
        PlotElementFoe.objects.filter(**hidden).delete()
        PlotElementHandout.objects.filter(**hidden).delete()
        PlotElementLocation.objects.filter(**hidden).delete()
        # The plot's own NPCs stay on it, unassigned; another plot's NPC or a
        # player character keeps the link, so the element keeps it too.
        PlotElementNpc.objects.filter(
            **hidden, character__plot_id=element.plot_id
        ).delete()
        if any(
            through.objects.filter(plotelement=element, is_visible=True).exists()
            for through in throughs
        ):
            kept_visible.append(element.plot_id)
        empty = not (
            (element.gm_notes or "").strip()
            or (element.player_summary or "").strip()
            or PlotElement.objects.filter(parent=element).exists()
            or any(
                through.objects.filter(plotelement=element).exists()
                for through in throughs
            )
        )
        if empty:
            element.delete()
        else:
            element.name = NOTES_NAME
            element.save(update_fields=["name"])
            renamed.append(element.plot_id)
    if renamed:
        report.append(
            f'plots whose "{HOLDING_ELEMENT_NAME}" became "{NOTES_NAME}": {renamed}'
        )
    if kept_visible:
        report.append(
            f"plots whose holding element kept links players see: {kept_visible}"
        )
    for line in report:
        print(f"\n  plots.0037: {line}", end="")


class Migration(migrations.Migration):
    """The data part is not undone: going back drops the plot FKs and the pool
    (0036), and the holding elements stay as they are now."""

    dependencies = [
        ("plots", "0036_unassigned_pool"),
        ("characters", "0042_character_is_pregen"),
    ]

    operations = [
        migrations.RunPython(fill_unassigned_pool, migrations.RunPython.noop),
    ]
