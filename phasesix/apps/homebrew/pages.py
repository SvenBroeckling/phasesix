"""The web page that shows a piece of content, homebrew included."""

from django.urls import reverse


def site_url(obj):
    """The page of ``obj`` (an item, a foe, ... with ``HomebrewModel``):
    its rules page when it is canon; for homebrew, which has no page of its
    own (the rules pages show canon only), the page it is kept on: the
    master plot's lore page for plot lore, else its campaign's page (the
    Homebrew tab) or its character's sheet; None for homebrew of neither.
    """
    if not obj.is_homebrew:
        return obj.get_absolute_url()
    if obj.is_lore:
        return reverse(
            "curators_desk:master_plot_lore", kwargs={"pk": obj.homebrew_plot_id}
        )
    owner = obj.homebrew_campaign or obj.homebrew_character
    return owner.get_absolute_url() if owner else None
