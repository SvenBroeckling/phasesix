"""The document paths, resolved with ``urlconf=PATHS_URLCONF`` only."""

from apps.knowledge.kinds import (
    character_companions,
    character_gear,
    character_magic,
    character_templates,
    character_traits,
    data,
    foes,
    plots,
    root,
    world,
)

urlpatterns = [
    *root.patterns,
    *world.patterns,
    *plots.patterns,
    *data.patterns,
    *character_templates.patterns,
    *character_traits.patterns,
    *character_magic.patterns,
    *character_companions.patterns,
    *character_gear.patterns,
    *foes.patterns,
]
