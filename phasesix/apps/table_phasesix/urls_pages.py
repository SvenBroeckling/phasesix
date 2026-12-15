"""The URLs of PhaseSix's pages around the table page (``views.pages``), in the ``table``
namespace (``urls.py``) under their names from the retired ``apps.table``.

The templates link the "Try the table" sandbox (``table:sandbox``, ``/table/try/``) with
``{% url 'table:sandbox' as sandbox_url %}``: without the URL its links stay hidden.
"""

from django.urls import path

from apps.table_phasesix.views import pages

urlpatterns = [
    path("try/", pages.SandboxView.as_view(), name="sandbox"),
    path(
        "campaign/<slug:campaign_slug>/",
        pages.TableListView.as_view(),
        name="list",
    ),
    path(
        "campaign/<slug:campaign_slug>/create/",
        pages.TableCreateView.as_view(),
        name="create",
    ),
    path(
        "campaign/<slug:campaign_slug>/open/",
        pages.TableOpenView.as_view(),
        name="open",
    ),
    path(
        "master/<int:pk>/create/",
        pages.MasterTableCreateView.as_view(),
        name="create_master_table",
    ),
    path("<int:pk>/preview/", pages.TablePreviewView.as_view(), name="preview"),
    path(
        "<int:pk>/preview/portrait/<uuid:object_id>/",
        pages.TablePreviewPortraitView.as_view(),
        name="preview_portrait",
    ),
]
