from django import template

from apps.plots.kickoff import kickoff_context, needs_kickoff

register = template.Library()


@register.simple_tag
def needs_plot_kickoff(plot):
    return needs_kickoff(plot)


@register.inclusion_tag("plots/kickoff/_kickoff.html", takes_context=True)
def plot_kickoff(context, plot):
    """The kickoff wizard of ``plot`` with its alternatives."""
    return {
        **kickoff_context(plot),
        "request": context["request"],
        "csrf_token": context.get("csrf_token"),
    }
