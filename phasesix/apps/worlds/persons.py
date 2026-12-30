"""The game values of a person on their wiki page: a few of the original's."""

from types import SimpleNamespace

from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from apps.campaigns.person_plots import may_copy_person, person_original


def main_values(original):
    """The main values of ``original`` as ``(label, value)``, none for a
    character without attributes, as the admin can make one: its values can't
    be worked out, and the page of the person still has to open."""
    if not original.attributes():
        return []
    protection = original.base_protection + sum(
        row["available_protection"] for row in original.total_protection_available
    )
    values = [
        (pgettext("life points", "Health"), original.max_health),
        (_("Actions"), original.actions),
        (_("Minimum Roll"), f"{original.minimum_roll}+"),
        (_("Evasion"), original.evasion),
        (_("Protection"), protection),
    ]
    if original.is_magical:
        values.append((_("Arcana"), original.max_arcana))
    return values


def person_values(page, user):
    """What the box "Game Values" of ``page`` shows ``user``: the original, its
    occupations, the main values as ``(label, value)`` and whether the user has
    a plot to copy it to. None without an original the user may see."""
    original = person_original(page, user)
    if original is None:
        return None
    return SimpleNamespace(
        original=original,
        occupations=[
            row.template
            for row in original.charactertemplate_set.filter(
                template__category__name_en="Occupation"
            ).select_related("template")
        ],
        values=main_values(original),
        may_copy=may_copy_person(user, page),
    )
