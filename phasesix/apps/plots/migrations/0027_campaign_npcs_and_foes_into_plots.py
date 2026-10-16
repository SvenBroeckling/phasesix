from django.db import migrations
from django.db.models import Max

STUB_PLOT_MARKER = "Created automatically from the campaign's NPCs and foes."
HOLDING_ELEMENT_NAME = "NPCs and foes"


def move_campaign_npcs_and_foes_into_plots(apps, schema_editor):
    """Give every campaign NPC and foe a place in the campaign plot.

    A character that is both PC and NPC of a campaign becomes its NPC. NPCs of
    a campaign that are in no element of its plot go into a GM-only root
    element (created with a stub plot if the campaign has none) and get that
    plot; an NPC with the same name as an element NPC of the plot is a
    leftover duplicate from cloning and is deleted. Foes of CampaignFoe rows
    are added to the element; the rows stay. Running it again changes nothing.
    """
    Campaign = apps.get_model("campaigns", "Campaign")
    CampaignFoe = apps.get_model("campaigns", "CampaignFoe")
    Character = apps.get_model("characters", "Character")
    Plot = apps.get_model("plots", "Plot")
    PlotElement = apps.get_model("plots", "PlotElement")

    for campaign in Campaign.objects.order_by("id"):
        Character.objects.filter(campaign=campaign, npc_campaign=campaign).update(
            campaign=None
        )
        plot = Plot.objects.filter(campaign=campaign).first()
        orphans = Character.objects.filter(npc_campaign=campaign)
        campaign_foes = CampaignFoe.objects.filter(campaign=campaign)
        if plot is not None:
            element_npcs = Character.objects.filter(plotelement__plot=plot)
            orphans = orphans.exclude(id__in=element_npcs.values("id"))
            element_npc_names = set(element_npcs.values_list("name", flat=True))
            for npc in orphans.filter(name__in=element_npc_names):
                npc.delete()
            campaign_foes = campaign_foes.exclude(foe__plotelement__plot=plot)
        orphan_ids = list(orphans.values_list("id", flat=True))
        foe_ids = set(campaign_foes.values_list("foe_id", flat=True))
        if not orphan_ids and not foe_ids:
            continue

        if plot is None:
            plot = Plot.objects.create(
                name=campaign.name,
                language="de",
                player_abstract="",
                gm_description=STUB_PLOT_MARKER,
                epoch_extension_id=campaign.epoch_extension_id,
                world_extension_id=campaign.world_extension_id,
                created_by_id=campaign.created_by_id,
                campaign=campaign,
            )
            plot.extensions.set(campaign.extensions.all())
        element = PlotElement.objects.filter(
            plot=plot, parent=None, name=HOLDING_ELEMENT_NAME
        ).first()
        if element is None:
            last = PlotElement.objects.filter(plot=plot, parent=None).aggregate(
                Max("ordering")
            )["ordering__max"]
            element = PlotElement.objects.create(
                plot=plot,
                name=HOLDING_ELEMENT_NAME,
                ordering=0 if last is None else last + 1,
            )
        element.npc.add(*orphan_ids)
        element.foes.add(*foe_ids)
        Character.objects.filter(id__in=orphan_ids).update(plot=plot)


def remove_holding_elements_and_stub_plots(apps, schema_editor):
    """Undo the holding elements and stub plots.

    Deleted duplicates stay deleted and former PC+NPC characters stay NPCs.
    """
    Character = apps.get_model("characters", "Character")
    Plot = apps.get_model("plots", "Plot")
    PlotElement = apps.get_model("plots", "PlotElement")

    elements = PlotElement.objects.filter(
        plot__campaign__isnull=False, parent=None, name=HOLDING_ELEMENT_NAME
    )
    for element in elements:
        Character.objects.filter(plotelement=element, plot=element.plot_id).exclude(
            plotelement__in=PlotElement.objects.filter(plot=element.plot_id).exclude(
                id=element.id
            )
        ).update(plot=None)
        element.delete()
    Plot.objects.filter(
        campaign__isnull=False,
        gm_description=STUB_PLOT_MARKER,
        plotelement__isnull=True,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("plots", "0026_alter_plot_options_alter_handout_description_and_more"),
        ("campaigns", "0034_remove_campaign_ruleset_remove_scene_essential_npc"),
        ("characters", "0040_backfill_plot_npc_campaign"),
    ]

    operations = [
        migrations.RunPython(
            move_campaign_npcs_and_foes_into_plots,
            remove_holding_elements_and_stub_plots,
        ),
    ]
