"""The document paths, resolved with ``urlconf=PATHS_URLCONF`` only."""

from taflor_server import api

from apps.knowledge.kinds import (
    armory_objects,
    body_modification_objects,
    character_companions,
    character_gear,
    character_magic,
    character_templates,
    character_traits,
    content_warnings,
    data,
    entity_objects,
    extensions,
    foes,
    items,
    lineage_objects,
    plots,
    recipe_objects,
    root,
    spell_objects,
    spell_template_objects,
    template_objects,
    vehicle_objects,
    weapon_modification_objects,
    world,
)
from apps.table_phasesix import docs as table_docs

urlpatterns = [
    *root.patterns,
    *content_warnings.patterns,
    *world.patterns,
    *plots.patterns,
    *data.patterns,
    *character_templates.patterns,
    *character_traits.patterns,
    *character_magic.patterns,
    *character_companions.patterns,
    *character_gear.patterns,
    *foes.patterns,
    *extensions.patterns,
    *items.patterns,
    *armory_objects.patterns,
    *weapon_modification_objects.patterns,
    *spell_objects.patterns,
    *spell_template_objects.patterns,
    *template_objects.patterns,
    *body_modification_objects.patterns,
    *recipe_objects.patterns,
    *entity_objects.patterns,
    *lineage_objects.patterns,
    *vehicle_objects.patterns,
    # The virtual tables: the lists of campaigns and master plots, then Taflor's table
    # documents with the ones PhaseSix registers (sources.md, table_phasesix.docs.install).
    *table_docs.patterns,
    *api.docs.urlpatterns,
]
