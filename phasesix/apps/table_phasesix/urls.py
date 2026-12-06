"""The table's URLs under ``/table/`` (namespace ``table``): Taflor's own and PhaseSix's
pages around it, in one namespace, so ``/table/<id>/`` links (database, MCP, bookmarks) keep
working."""

from taflor_server import urls as taflor_urls

from apps.table_phasesix import urls_pages, urls_panels

app_name = "table"

host_urlpatterns = [*urls_pages.urlpatterns, *urls_panels.urlpatterns]

urlpatterns = host_urlpatterns + taflor_urls.urlpatterns
