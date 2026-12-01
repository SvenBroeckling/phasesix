"""Helpers for the game content models of several apps."""


def extension_dicts(obj):
    """``obj``'s extensions as the book export (``as_dict``) lists them."""
    return [
        {"name": e.name, "identifier": e.identifier, "icon": e.fa_icon_latex}
        for e in obj.extensions.all()
    ]
