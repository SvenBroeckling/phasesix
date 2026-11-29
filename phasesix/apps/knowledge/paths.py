"""The document paths, resolved with ``urlconf=PATHS_URLCONF`` only."""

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
    plots,
    recipe_objects,
    root,
    spell_objects,
    table_files,  # noqa: F401 (registers the file creators)
    table_notes,  # noqa: F401 (only registers table object creators)
    table_source_creators,  # noqa: F401 (registers its creators)
    table_sources,
    tables,
    template_objects,
    vehicle_objects,
    world,
)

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
    *spell_objects.patterns,
    *template_objects.patterns,
    *body_modification_objects.patterns,
    *recipe_objects.patterns,
    *entity_objects.patterns,
    *vehicle_objects.patterns,
    *tables.patterns,
    *table_sources.patterns,
]
