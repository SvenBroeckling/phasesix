"""The document paths, resolved with ``urlconf=PATHS_URLCONF`` only."""

from apps.knowledge.kinds import (
    character_gear,
    character_templates,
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
    *character_gear.patterns,
    *foes.patterns,
]
