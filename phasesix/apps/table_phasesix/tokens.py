"""PhaseSix's token sources: characters, NPCs, pets, vehicles, plot and world foes.

TODO(SW-tokens): the ``TokenSourceProvider`` (picker kinds and filters, ``resolve`` with
footprints, mirrored keys and owners, private portraits, pet health write-back, data-key
policies) lives here.
"""

from apps.plots.models import Plot
from apps.rules.models import Foe


def campaign_foes(scope):
    """Every foe a token of this campaign may link: its plot foes, the foes of its rule
    extensions (and the core) and its own homebrew foes. A master plot (``scope`` a
    ``Plot``) offers its plot lore foes instead."""
    if isinstance(scope, Plot):
        return Foe.objects.for_plot(scope)
    return Foe.objects.for_campaign(scope)
