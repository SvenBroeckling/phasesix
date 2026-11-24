"""Helpers for tests of several apps."""

from django.db.models.fields.files import FieldFile


def admin_change_form_data(response):
    """The POST data of an admin change page as its GET ``response`` shows it.

    The main form and every inline formset with its management form, each
    field with its current value; tests change or add entries and post it.
    """
    data = {}

    def add(form):
        for field in form:
            value = field.value()
            if isinstance(value, bool):
                if value:
                    data[field.html_name] = "on"
            elif isinstance(value, list | tuple):
                data[field.html_name] = [str(item) for item in value]
            elif value is not None and not isinstance(value, FieldFile):
                data[field.html_name] = value

    add(response.context["adminform"].form)
    for inline in response.context["inline_admin_formsets"]:
        add(inline.formset.management_form)
        for form in inline.formset.forms:
            add(form)
    return data


def formset_data(prefix, rows=(), initial=0):
    """The POST data of a formset under ``prefix``: its management form and
    ``rows`` (dicts of field values) as its forms 0, 1, ...

    ``initial`` says how many of the rows are existing objects (each with
    its ``id``); the others are new.
    """
    data = {
        f"{prefix}-TOTAL_FORMS": str(len(rows)),
        f"{prefix}-INITIAL_FORMS": str(initial),
    }
    for index, row in enumerate(rows):
        for name, value in row.items():
            data[f"{prefix}-{index}-{name}"] = value
    return data
