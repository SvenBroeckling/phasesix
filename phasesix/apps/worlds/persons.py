"""The persons of a world: the list on the page the world names for it
(``World.persons_page``), and the game values on a person's own page."""

from types import SimpleNamespace

from django.db.models import Q
from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from apps.campaigns.person_plots import may_copy_person, person_original
from apps.characters.character_objects import name_order
from apps.worlds.models import WikiPage
from apps.worlds.shown import as_markdown, excerpt


def listed_persons(page, user):
    """The persons ``page`` lists: if it is its world's ``persons_page``, the
    other pages of the world that are about a person or have an original and that
    ``user`` may view, by their shown name, else none. Who may view a page may view
    the sheet of its original too.

    Each has its ``opening``, without pictures: one within the text would cost
    a query and a thumbnail per card.
    """
    world = page.world
    if world.persons_page_id != page.pk:
        return []
    persons = list(
        WikiPage.objects.visible_to(user)
        .filter(world=world)
        .filter(Q(is_person=True) | Q(character__isnull=False))
        .exclude(pk=page.pk)
        .order_by(*name_order(WikiPage))
    )
    for person in persons:
        # One instance for all: it remembers the slugs for the links in the openings.
        person.world = world
        person.opening = as_markdown(excerpt(person.text).linked)
    return persons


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
