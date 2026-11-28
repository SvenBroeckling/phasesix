"""The web page that shows a piece of content, homebrew included."""


def site_url(obj, user):
    """The page of ``obj`` (an item, a foe, ... with ``HomebrewModel``)
    for ``user``, or None.

    Canon has its rules page (None for a kind without, such as recipes). Homebrew has no page of its own (the rules
    pages show canon only), so it is the page of what keeps it, if ``user``
    may open that: the master plot's editor for plot lore
    (``Plot.may_edit``), else its campaign's page (``Campaign.may_view``) or
    its character's sheet (``Character.may_view_sheet``). A reader who gets
    the object another way (a plot of another campaign links the foe) gets
    None rather than a page that refuses them or names what they may not
    see. ``user`` None checks nothing, for the admin's staff.
    """
    if not obj.is_homebrew:
        # Canon has its rules page, if its kind has one (recipes have none).
        get_url = getattr(obj, "get_absolute_url", None)
        return get_url() if get_url else None
    if obj.is_lore:
        plot = obj.homebrew_plot
        return plot.get_editor_url() if user is None or plot.may_edit(user) else None
    if obj.homebrew_campaign is not None:
        campaign = obj.homebrew_campaign
        if user is None or campaign.may_view(user):
            return campaign.get_absolute_url()
        return None
    character = obj.homebrew_character
    if character is not None and (user is None or character.may_view_sheet(user)):
        return character.get_absolute_url()
    return None
