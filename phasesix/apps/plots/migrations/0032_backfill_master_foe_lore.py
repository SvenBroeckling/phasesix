"""Give three older masters their foes as plot lore.

Masters 28, 30 and 32 were made before plot lore existed. Their elements,
NPCs and tables still link foes that are homebrew of the source campaign
(or of one of its characters), so their plot lore tab is empty. This does
for those foes what ``Plot.make_master`` does for a new master's lore: the
master gets copies (``apps.plots.lore.copy_homebrew``) and its elements, NPCs
and table tokens link them (``repoint``). The source campaigns keep their
originals unchanged.

It is a one-shot for our single deployment, so it names the masters by id
and leaves alone a plot that is not a master, has another name or has been
adopted. It copies with the live app code rather than historical models, so
that copies come out exactly as mastering makes them (actions, translations,
links). The live models match the database only at this point of the
migration history, so they are used only after the historical model has found
one of the masters; on a fresh database none exists and nothing happens.
Running it again finds no campaign foes left to copy.
"""

from django.conf import settings
from django.db import migrations, transaction
from django.utils import translation

#: The masters, by id, with the name each must still have.
MASTERS = {28: "Inventur mit Leiche", 30: "Bernstedt", 32: "Hövelsenne"}


def masters_to_backfill(Plot, masters):
    """``(ids, log)``: the ``masters`` (``{id: name}``) to give their foes as lore.

    A missing plot is left out quietly; a plot that is not a master, has
    another name or has adopters is left out with a line in ``log``.
    """
    found = {
        plot["pk"]: plot
        for plot in Plot.objects.filter(pk__in=list(masters)).values(
            "pk", "name", "campaign_id", "cloned_from_id"
        )
    }
    adopted = set(
        Plot.objects.filter(cloned_from_id__in=list(found)).values_list(
            "cloned_from_id", flat=True
        )
    )
    ids, log = [], []
    for pk, name in masters.items():
        plot = found.get(pk)
        if plot is None:
            continue
        if plot["campaign_id"] is not None or plot["cloned_from_id"] is not None:
            log.append(f"Plot {pk} is not a master, skipped.")
        elif plot["name"] != name:
            log.append(f"Plot {pk} is {plot['name']!r}, not {name!r}, skipped.")
        elif pk in adopted:
            log.append(f"Master {pk} {name!r} has adopters, skipped.")
        else:
            ids.append(pk)
    return ids, log


def copy_foes_into_lore(ids):
    """Give each master of ``ids`` lore copies of the homebrew foes it uses.

    Those are the foes ``apps.plots.canon._uses`` finds that are homebrew and
    not plot lore yet. Returns ``(log, copies)``, ``copies`` by master id
    (``{original: copy}``). ``migrate`` deactivates translations, so the
    translated names (django-transmeta) are read in the default language.
    """
    with translation.override(settings.LANGUAGE_CODE):
        return _copy_foes_into_lore(ids)


def _copy_foes_into_lore(ids):
    from apps.plots.canon import _uses
    from apps.plots.lore import copy_homebrew, repoint
    from apps.plots.models import Plot
    from apps.rules.models import Foe
    from apps.table_phasesix import bridge

    log, copies = [], {}
    for master in Plot.objects.filter(pk__in=ids).order_by("pk"):
        foes = list(
            Foe.objects.filter(
                _uses(master, None)[Foe],
                is_homebrew=True,
                homebrew_plot__isnull=True,
            ).order_by("pk")
        )
        if not foes:
            log.append(f"Master {master.pk} {master.name!r}: no foes to copy.")
            continue
        with transaction.atomic():
            mapping = copy_homebrew(foes, plot=master)
            repoint(
                mapping,
                plot=master,
                npcs=master.plot_npc_set.all(),
                tables=list(bridge.tables_of(master)),
            )
        copies[master.pk] = mapping
        names = ", ".join(
            f"{foe.pk} {foe.name!r} -> {copy.pk}" for foe, copy in mapping.items()
        )
        log.append(f"Master {master.pk} {master.name!r}: lore copies of {names}.")
    return log, copies


def backfill_master_foe_lore(apps, schema_editor):
    ids, log = masters_to_backfill(apps.get_model("plots", "Plot"), MASTERS)
    if ids:
        copy_log, _copies = copy_foes_into_lore(ids)
        log += copy_log
    for line in log:
        print(f"  {line}")


class Migration(migrations.Migration):
    dependencies = [
        ("campaigns", "0042_campaign_own_worlds"),
        ("characters", "0041_remove_character_npc_campaign"),
        ("plots", "0031_plot_backdrop_image"),
        ("rules", "0032_copied_from"),
        # Was apps.table's migration; Taflor's 0001 holds that schema now.
        ("table", "0001_taflor_initial"),
    ]

    operations = [
        migrations.RunPython(
            backfill_master_foe_lore, migrations.RunPython.noop, elidable=True
        ),
    ]
