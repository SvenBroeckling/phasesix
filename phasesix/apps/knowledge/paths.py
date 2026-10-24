"""The document paths, resolved with ``urlconf=PATHS_URLCONF`` only."""

from apps.knowledge.kinds import data, plots, root, world

urlpatterns = [*root.patterns, *world.patterns, *plots.patterns, *data.patterns]
