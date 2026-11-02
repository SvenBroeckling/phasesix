"""Mark the core worlds and give every other campaign its own world.

Tirakan, Nexus and Nexus Origins are the core worlds. A campaign of any other
world extension is linked to that extension's world (Froeleikrfold), or gets a
new world named after it, owned by its game master and without an extension:
its rules stay on the world extension.
"""

from django.db import migrations
from django.utils.text import slugify

CORE_EXTENSIONS = ("tirakan", "nexus", "nexus_origins")


def unique_slug(World, name):
    base = slugify(name)[:200] or "world"
    slug, number = base, 2
    while World.objects.filter(slug=slug).exists():
        slug = f"{base}-{number}"
        number += 1
    return slug


def own_worlds(apps, schema_editor):
    World = apps.get_model("worlds", "World")
    Campaign = apps.get_model("campaigns", "Campaign")
    World.objects.filter(extension__identifier__in=CORE_EXTENSIONS).update(
        is_core=True
    )
    core = World.objects.filter(is_core=True).values("extension")
    campaigns = Campaign.objects.filter(world__isnull=True).exclude(
        world_extension__in=core
    )
    for campaign in campaigns.order_by("pk"):
        world = (
            World.objects.filter(
                extension=campaign.world_extension_id, is_default=False
            )
            .order_by("pk")
            .first()
        )
        if world is None:
            world = World.objects.create(
                name_de=campaign.name,
                name_en=campaign.name,
                brand_name_de=campaign.name,
                brand_name_en=campaign.name,
                slug=unique_slug(World, campaign.name),
                created_by_id=campaign.created_by_id,
            )
        campaign.world = world
        campaign.save(update_fields=["world"])


def no_own_worlds(apps, schema_editor):
    """Unlink the campaigns and drop the own worlds that have no wiki page."""
    World = apps.get_model("worlds", "World")
    Campaign = apps.get_model("campaigns", "Campaign")
    Campaign.objects.update(world=None)
    World.objects.filter(
        extension__isnull=True, is_core=False, is_default=False, wikipage__isnull=True
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("campaigns", "0041_campaign_world"),
        ("worlds", "0041_world_is_core"),
    ]

    operations = [migrations.RunPython(own_worlds, no_own_worlds)]
