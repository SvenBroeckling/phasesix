from django.template import Library
from django.templatetags.static import static
from django.utils.html import json_script
from django.utils.safestring import mark_safe
from django.utils.translation import gettext

register = Library()


@register.inclusion_tag("modals_sidebars/site_modal.html")
def site_modal():
    return {}


@register.inclusion_tag("modals_sidebars/sidebar_right.html")
def sidebar_right():
    return {}


@register.simple_tag
def modals_sidebars_javascript():
    js_modules = [
        static("modals_sidebars/js/sidebar_right.js"),
        static("modals_sidebars/js/fetch_form.js"),
        static("modals_sidebars/js/modals.js"),
        static("modals_sidebars/js/action_trigger.js"),
        static("modals_sidebars/js/inline_edit.js"),
    ]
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
    return mark_safe(
        "\n".join(
            [inline_edit_labels]
            + [f'<script type="module" src="{js}"></script>' for js in js_modules]
        )
    )
