from django import template
from django.utils.translation import get_language

from apps.knowledge.prompts import plot_prompt, world_prompt

register = template.Library()


@register.simple_tag(takes_context=True)
def plot_llm_prompt(context, plot):
    """The copyable LLM prompt for ``plot`` and the requesting user."""
    return plot_prompt(plot, context["request"].user)


@register.simple_tag(takes_context=True)
def world_llm_prompt(context, world):
    """The copyable LLM prompt for ``world``, in the page's language."""
    lang = "de" if (get_language() or "").startswith("de") else "en"
    return world_prompt(world, context["request"].user, lang)
