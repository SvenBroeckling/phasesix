"""The icon of a character's vehicle tab (VI1): its world's, else its epoch's.

``Extension.vehicle_icon`` is data: a Font Awesome class (``fas fa-ship``) or a
Game Icon (``gi gi-delapouite-sailboat``), empty for no opinion. A character
takes the icon of its world extension, else of its epoch (the first in the
extensions' ``ordering``), else the car. A community world without an
extension (Salz & Souveränität) falls back to its characters' epoch. The sheet
tab, the table panel and the campaign sidebar show the same one.
"""

#: The icon when neither the world nor the epoch has one.
DEFAULT_VEHICLE_ICON = "gi gi-delapouite-city-car"


def vehicle_icon(character):
    """The vehicle tab's icon classes for ``character``."""
    extensions = sorted(
        (e for e in character.extensions.all() if e.type in ("w", "e")),
        key=lambda e: (e.ordering, e.pk),
    )
    for kind in ("w", "e"):
        for extension in extensions:
            if extension.type == kind and extension.vehicle_icon:
                return extension.vehicle_icon
    return DEFAULT_VEHICLE_ICON
