"""A form field for an ordered list of catalogue topics: a master plot's
content warnings in the author's order.

The widget works without JavaScript: every topic of the catalogue is a
checkbox, and each chosen one has a position number. The submitted order is
the positions (topics without one after those with one), then the order of
the checkboxes, so a newly ticked topic goes to the end.
"""

import re

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from apps.content_warnings.models import ContentWarning
from apps.content_warnings.widget import Topic, catalogue_groups


class OrderedWarningsWidget(forms.Widget):
    template_name = "content_warnings/widgets/ordered_warnings.html"

    def position_name(self, name, pk):
        return f"{name}-position-{pk}"

    def value_from_datadict(self, data, files, name):
        values = data.getlist(name) if hasattr(data, "getlist") else data.get(name)
        if isinstance(values, (str, int)):
            values = [values]
        chosen = [str(value) for value in values or () if value]

        def position(item):
            index, value = item
            try:
                return (0, int(data.get(self.position_name(name, value), "")), index)
            except ValueError:
                return (1, 0, index)

        return [value for _index, value in sorted(enumerate(chosen), key=position)]

    def value_omitted_from_data(self, data, files, name):
        # An unticked list sends nothing: that is an empty list, not "omitted".
        return False

    def format_value(self, value):
        return [str(getattr(item, "pk", item)) for item in value or ()]

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        chosen_values = context["widget"]["value"] or []
        catalogue = list(ContentWarning.objects.select_related("category"))
        by_pk = {str(warning.pk): warning for warning in catalogue}
        chosen = [
            {
                "topic": Topic(by_pk[value]),
                "pk": value,
                "position": position,
                "position_name": self.position_name(name, value),
            }
            for position, value in enumerate(
                (value for value in chosen_values if value in by_pk), start=1
            )
        ]
        exclude = {f"warning:{value}" for value in chosen_values}
        context["widget"].update(
            chosen=chosen, groups=catalogue_groups(catalogue, exclude=exclude)
        )
        return context


class ContentWarningsField(forms.Field):
    """A list of ``ContentWarning`` in the submitted order."""

    widget = OrderedWarningsWidget
    default_error_messages = {
        "invalid_choice": _("Choose topics of the list only."),
    }

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        super().__init__(**kwargs)

    def to_python(self, value):
        values = [str(item) for item in value or ()]
        # Plain ASCII digits only: str.isdigit() also takes "²", which int()
        # refuses.
        if not all(re.fullmatch(r"[0-9]{1,18}", item) for item in values):
            raise ValidationError(self.error_messages["invalid_choice"])
        found = ContentWarning.objects.in_bulk([int(item) for item in values])
        if len(found) != len(set(values)):
            raise ValidationError(self.error_messages["invalid_choice"])
        ordered, seen = [], set()
        for item in values:
            if item not in seen:
                seen.add(item)
                ordered.append(found[int(item)])
        return ordered

    def has_changed(self, initial, data):
        initial = [str(getattr(item, "pk", item)) for item in initial or ()]
        return initial != [str(item) for item in data or ()]
