from django.db.models import Q
from django.template import Library

from apps.worlds.models import WikiPageGameAction

register = Library()


@register.simple_tag
def entity_work(character, priest_action):
    if character.entity is None or priest_action.work_type is None:
        return []
    return WikiPageGameAction.objects.filter(
        entity_work_type=priest_action.work_type, wiki_page__is_active=True
    ).filter(
        Q(wiki_page__entity=character.entity)
        | Q(wiki_page__parent__entity=character.entity)
    )
