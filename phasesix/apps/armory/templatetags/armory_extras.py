from dataclasses import replace

from django.template import Context, Library, Template

from apps.armory.models import Item, RiotGear, Weapon
from apps.body_modifications.models import BodyModification
from apps.characters.card_list import card_context, inline_panes, list_url
from apps.homebrew.visibility import shows_motives
from apps.horror.models import Quirk
from apps.magic.models import BaseSpell
from apps.potions.models import Recipe
from apps.rules.models import Foe
from apps.rules.models import Template as PhaseSixTemplate
from apps.rules.templatetags.rules_extras import viewer, wiki_links_cache
from apps.vehicles.models import Vehicle, VehicleMachinery
from apps.worlds.models import Language

register = Library()


@register.simple_tag
def rarity_color_class(rarity):
    rarity_colors = {
        "c": "secondary",  # Common
        "u": "success",  # Uncommon
        "r": "primary",  # Rare
        "1": "warning",  # Unique
        "l": "danger",  # Legendary
    }

    return rarity_colors.get(rarity, "default")


@register.inclusion_tag("armory/_riot_gear_protection_display.html", takes_context=True)
def riot_gear_protection_display(context, riot_gear):
    context.update({"riot_gear": riot_gear})
    return context


@register.inclusion_tag("armory/_item_widget.html", takes_context=True)
def item_widget(context, item, character=None, link_to_detail=False):
    context.update(
        {
            "item": item,
            "character": character,
            "link_to_detail": link_to_detail,
        }
    )
    return context


@register.inclusion_tag("armory/_weapon_widget.html", takes_context=True)
def weapon_widget(
    context, weapon, character=None, add_button=False, link_to_detail=False
):
    context.update(
        {
            "weapon": weapon,
            "character": character,
            "add_button": add_button,
            "link_to_detail": link_to_detail,
        }
    )
    return context


@register.inclusion_tag("armory/_riot_gear_widget.html", takes_context=True)
def riot_gear_widget(context, riot_gear, character=None, link_to_detail=False):
    context.update(
        {
            "riot_gear": riot_gear,
            "character": character,
            "link_to_detail": link_to_detail,
        }
    )
    return context


#: Compiled ``object_widget`` templates by model; a picker renders hundreds of cards.
_OBJECT_WIDGET_TEMPLATES = {}


@register.simple_tag(takes_context=True)
def object_widget(
    context,
    obj,
    character=None,
    add_button=False,
    link_to_detail=False,
    hide_motives=None,
):
    """The card of ``obj`` by its type.

    ``hide_motives``: a foe's card without its motives and tactics. Left out
    (None), ``card_hides_motives`` decides, so a caller that forgets it never
    shows a game master's foe to a player; a caller that knows its viewer may
    see them passes False.
    """
    if hide_motives is None:
        hide_motives = card_hides_motives(context, obj)
    template = _OBJECT_WIDGET_TEMPLATES.get(type(obj))
    if template is None:
        template = Template(_object_widget_source(type(obj)))
        _OBJECT_WIDGET_TEMPLATES[type(obj)] = template
    return template.render(
        Context(
            {
                "obj": obj,
                "character": character,
                "add_button": add_button,
                "link_to_detail": link_to_detail,
                "hide_motives": hide_motives,
                "world": context.get("world", None),
                "user": context["user"],
                # The list's GET parameters, e.g. the body modification list opened
                # for one socket (?socket=, its card installs there in one click).
                "request": context.get("request"),
                # One set of wiki links for every card of the page.
                "wiki_links_cache": wiki_links_cache(context),
            }
        )
    )


def card_hides_motives(context, obj):
    """Whether the card of ``obj`` leaves out a foe's motives and tactics.

    The rule is ``apps.homebrew.visibility.shows_motives`` (canon foes' are
    public, homebrew's are its writers' and its campaign's game master's),
    which the partials apply anyway (``rules_extras.foe_motives_shown``). A
    card list adds its own view: its ``character_object`` says whether the
    viewer sees the campaign's secrets (``CharacterObject.sees_secrets``),
    which is False in the game master's player preview too.
    """
    if not isinstance(obj, Foe) or not obj.is_homebrew:
        return False
    if not shows_motives(obj, viewer(context)):
        return True
    character_object = context.get("character_object")
    return character_object is not None and not character_object.sees_secrets


def _object_widget_source(model):
    mapping = {
        Weapon: "{% load armory_extras %}{% weapon_widget obj character=character add_button=add_button link_to_detail=link_to_detail %}",
        RiotGear: "{% load armory_extras %}{% riot_gear_widget obj character=character link_to_detail=link_to_detail %}",
        Item: "{% load armory_extras %}{% item_widget obj character=character link_to_detail=link_to_detail %}",
        BaseSpell: "{% load rules_extras %}{% basespell_widget obj character=character %}",
        PhaseSixTemplate: "{% load rules_extras %}{% template_widget obj character=character add_button=add_button link_to_detail=link_to_detail %}",
        Foe: "{% load rules_extras %}{% foe_widget obj character=character add_button=add_button link_to_detail=link_to_detail hide_motives=hide_motives %}",
        Quirk: "{% load horror_extras %}{% quirk_widget obj character=character add_button=add_button %}",
        Language: "{% load world_extras %}{% language_widget obj character=character add_button=add_button %}",
        BodyModification: "{% load body_modification_extras %}{% body_modification_widget obj character=character add_button=add_button link_to_detail=link_to_detail %}",
        Recipe: "{% load potions_extras %}{% recipe_widget obj character=character add_button=add_button %}",
        Vehicle: "{% load vehicle_extras %}{% vehicle_widget obj character=character link_to_detail=link_to_detail %}",
        VehicleMachinery: "{% load vehicle_extras %}{% machinery_widget obj link_to_detail=link_to_detail %}",
    }
    return mapping.get(model, "")


@register.inclusion_tag("portal/_searchable_object_card_list.html", takes_context=True)
def searchable_object_card_list(
    context,
    character_object,
    add_button=False,
):
    """The card list of ``character_object`` with its open tab's first cards
    (``apps.characters.card_list``, which also answers its tabs and searches)."""
    request = context["request"]
    # A list can open with filters chosen (``?socket=head``, the body tab's per-socket add)
    # or a search (``?q=``): it starts with their matches, the search box shows the
    # search, and the script searches once so the other tabs and counts follow.
    q, chosen = character_object.read_search(request.GET)
    panes = inline_panes(request, character_object, q, chosen)
    return {
        **card_context(request, character_object, add_button),
        "user": context["user"],
        "panes": panes,
        "initial_pane": character_object.initial_pane,
        "has_objects": any(pane.total for pane, _page in panes),
        "list_url": list_url(request, character_object),
        "card_filters": [
            replace(card_filter, value=chosen.get(card_filter.param, ""))
            for card_filter in with_choices(character_object.card_filters)
        ],
        "search_q": q,
        "preset_search": character_object.is_narrowed(q, chosen),
    }


@register.simple_tag
def budget_cost(character_object, obj):
    """What ``obj`` costs from the budget of the object modal, 0 without a budget."""
    if character_object.budget is None:
        return 0
    return character_object.get_cost(obj)


@register.filter
def with_choices(filters):
    """The filters of ``filters`` that have anything to choose from."""
    return [card_filter for card_filter in filters or () if card_filter.choices]


@register.filter
def replace_keyword_value(description, value):
    if not description:
        return ""
    return description.replace("{X}", str(value))
