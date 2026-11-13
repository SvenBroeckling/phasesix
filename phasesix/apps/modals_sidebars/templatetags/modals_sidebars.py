from django.template import Library
from django.utils.html import json_script
from django.utils.safestring import mark_safe
from django.utils.translation import gettext

from phasesix.importmap import ModuleSet, import_map_script

register = Library()

# The modules import each other (``./common.js``); their versioned URLs keep a browser from
# combining a cached old module with a new one (see ``phasesix.importmap``).
MODULES = ModuleSet("modals_sidebars/js/")
ENTRY_MODULES = (
    "modals_sidebars/js/sidebar_right.js",
    "modals_sidebars/js/fetch_form.js",
    "modals_sidebars/js/modals.js",
    "modals_sidebars/js/action_trigger.js",
    "modals_sidebars/js/inline_edit.js",
)


@register.inclusion_tag("modals_sidebars/site_modal.html")
def site_modal():
    return {}


@register.inclusion_tag("modals_sidebars/sidebar_right.html")
def sidebar_right():
    return {}


@register.simple_tag
def modals_sidebars_javascript():
    """The page's import map and the modules. Renders the only import map of a page, so it must
    come before every other module script of the page."""
    # inline_edit.js reads its status texts from here.
    inline_edit_labels = json_script(
        {
            "dirty": gettext("Unsaved changes…"),
            "saving": gettext("Saving…"),
            "saved": gettext("Saved"),
            "failed": gettext("Not saved"),
            "hint": gettext("Saves automatically · Esc restores the previous text"),
        },
        "inline-edit-labels",
    )
    # One finder walk per render (with DEBUG every versions() call walks and hashes).
    versions = MODULES.versions()
    return mark_safe(
        "\n".join(
            [
                inline_edit_labels,
                import_map_script({"imports": MODULES.imports(versions)}),
            ]
            + [
                f'<script type="module" src="{MODULES.url(path, versions)}"></script>'
                for path in ENTRY_MODULES
            ]
        )
    )
