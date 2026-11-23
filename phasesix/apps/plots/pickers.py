"""The content pickers of the plot sidebars (NPCs, foes, locations, handouts).

A picker shows groups of rows. Each group renders its first ``PAGE_SIZE``
rows; "Show more" loads the next page and the search field asks the server
again, so a picker stays small however many characters or foes there are.
The views pass the groups their full, scoped querysets; searching and paging
only narrow them down.

GET parameters of a picker URL: ``q`` (the search, matched against the
group's ``search_fields``) renders only the results, ``group`` and
``offset`` one more page of one group's rows. A picker's ``filters``
(``PickerFilter``) add parameters of their own that narrow every group like
the search, e.g. a foe's ``role`` and ``tier``; an unknown value is ignored.
"""

from dataclasses import dataclass
from functools import reduce
from operator import or_
from urllib.parse import urlencode

from django.db.models import Q
from django.http import Http404
from django.shortcuts import render
from django.utils.functional import cached_property

PAGE_SIZE = 30

RESULTS_TEMPLATE = "plots/sidebar/_picker_results.html"
ROWS_TEMPLATE = "plots/sidebar/_picker_rows.html"


class PickerPage:
    """One page of a group's rows, from ``offset`` on."""

    def __init__(self, queryset, offset):
        self.offset = offset
        # One row more than shown tells whether there is a next page.
        rows = list(queryset[offset : offset + PAGE_SIZE + 1])
        self.has_more = len(rows) > PAGE_SIZE
        self.rows = rows[:PAGE_SIZE]
        self.next_offset = offset + PAGE_SIZE


@dataclass
class PickerFilter:
    """A GET parameter that narrows every group of a picker.

    ``choices`` are ``(value, label)``; a value in them filters the rows by
    ``lookup`` (a field lookup, ``role`` or ``tier``) with the value as it
    stands in ``choices``. Any other value leaves the rows as they are.
    """

    param: str
    label: str
    choices: list
    lookup: str
    value: object = None

    def read(self, request):
        """This filter set to its value in ``request.GET``, or to none."""
        raw = request.GET.get(self.param, "")
        value = next(
            (value for value, _label in self.choices if str(value) == raw), None
        )
        return PickerFilter(self.param, self.label, self.choices, self.lookup, value)

    @property
    def is_active(self):
        return self.value is not None

    def apply(self, queryset):
        if not self.is_active:
            return queryset
        return queryset.filter(**{self.lookup: self.value})


class PickerGroup:
    """A titled list of rows: ``queryset`` holds every entry the viewer may pick.

    ``row_template`` renders one row (the entry is ``item``); ``action`` tells
    row templates with several actions which one this group offers.
    """

    def __init__(
        self,
        key,
        title,
        queryset,
        row_template,
        search_fields=("name",),
        hint=None,
        empty_text=None,
        action=None,
    ):
        self.key = key
        self.title = title
        self.all = queryset
        self.row_template = row_template
        self.search_fields = search_fields
        self.hint = hint
        self.empty_text = empty_text
        self.action = action
        self.q = ""
        self.filters = ()

    def search(self, q, filters=()):
        self.q = q
        self.filters = tuple(f for f in filters if f.is_active)
        return self

    @cached_property
    def queryset(self):
        """The entries matching the search and the filters (all of them without)."""
        queryset = self.all
        for picker_filter in self.filters:
            queryset = picker_filter.apply(queryset)
        if not self.q:
            return queryset
        return queryset.filter(
            reduce(
                or_,
                (Q(**{f"{field}__icontains": self.q}) for field in self.search_fields),
            )
        )

    @cached_property
    def total(self):
        """How many entries the group has, the search and the filters aside."""
        return self.all.count()

    @cached_property
    def count(self):
        return self.queryset.count() if self.q or self.filters else self.total

    @cached_property
    def page(self):
        return PickerPage(self.queryset, 0)


class Picker:
    """The groups of one picker sidebar, searched with ``request.GET["q"]``.

    ``url`` answers the search and "Show more" (GET). It is the picker's own
    URL, not ``request.path``: a form error re-renders the picker from the
    create view, which may accept POST only.
    """

    def __init__(self, request, url, groups, picker_id, filters=()):
        self.url = url
        self.q = request.GET.get("q", "").strip()[:100]
        self.filters = [picker_filter.read(request) for picker_filter in filters]
        self.groups = [group.search(self.q, self.filters) for group in groups]
        self.picker_id = picker_id

    @cached_property
    def query(self):
        """The search and the active filters as a query string, for the URLs
        of "Show more" (``group`` and ``offset`` come on top)."""
        params = [("q", self.q)] if self.q else []
        params += [(f.param, f.value) for f in self.filters if f.is_active]
        return urlencode(params)

    @property
    def is_narrowed(self):
        """Whether the search or a filter narrows the rows."""
        return bool(self.q) or any(f.is_active for f in self.filters)

    def group(self, key):
        for group in self.groups:
            if group.key == key:
                return group
        raise Http404()

    @cached_property
    def total(self):
        """Every entry to choose from, for the "Choose" tab's count."""
        return sum(group.total for group in self.groups)

    @cached_property
    def match_count(self):
        return sum(group.count for group in self.groups)

    @property
    def has_search(self):
        return self.total > 6


def render_picker(request, template_name, context):
    """The picker sidebar, or only its search results (``q`` or a filter's
    parameter in the request) or one more page of rows."""
    picker = context["picker"]
    if "group" in request.GET:
        group = picker.group(request.GET["group"])
        try:
            offset = max(int(request.GET.get("offset", 0)), 0)
        except ValueError:
            offset = 0
        return render(
            request,
            ROWS_TEMPLATE,
            {**context, "group": group, "page": PickerPage(group.queryset, offset)},
        )
    if "q" in request.GET or any(f.param in request.GET for f in picker.filters):
        return render(request, RESULTS_TEMPLATE, context)
    return render(request, template_name, context)
