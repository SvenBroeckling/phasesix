from django import template

from apps.knowledge.prompts import plot_prompt

register = template.Library()


@register.simple_tag(takes_context=True)
def plot_llm_prompt(context, plot):
    """The copyable LLM prompt for ``plot`` and the requesting user."""
    return plot_prompt(plot, context["request"].user)
