"""PhaseSix's own table pages around the Taflor table page.

The table lists, opening and creating tables, master tables and the preview are in
``pages``. The other pages of the retired ``apps.table`` keep their URL names, so links and
templates still resolve, but answer 501 until they are ported onto the host
(``host.PhaseSixHost``) and the links (``bridge``). Each names the task it waits for.
"""

from django.http import HttpResponse
from django.views import View


class NotPortedView(View):
    """A page of the retired ``apps.table`` that has no Taflor version yet: HTTP 501."""

    area = ""

    def dispatch(self, request, *args, **kwargs):
        return HttpResponse(
            f"Not available yet: the table switch ({self.area}) is in progress.",
            status=501,
            content_type="text/plain; charset=utf-8",
        )


def not_ported(area):
    return NotPortedView.as_view(area=area)
