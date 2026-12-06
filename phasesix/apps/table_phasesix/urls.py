"""The table's URLs under ``/table/`` (namespace ``table``): Taflor's own and PhaseSix's
pages around it, in one namespace, so ``/table/<id>/`` links (database, MCP, bookmarks) keep
working."""

from django.urls import path
from taflor_server import urls as taflor_urls

from apps.table_phasesix.views import not_ported

app_name = "table"

# TODO(SW-pages): the sandbox, the campaign's table list, creating and opening tables, the
# master table and the master table's preview.
# TODO(SW-panels): the character, foe, pet and vehicle panels and their actions.
host_urlpatterns = [
    path("try/", not_ported("SW-pages"), name="sandbox"),
    path("campaign/<slug:campaign_slug>/", not_ported("SW-pages"), name="list"),
    path(
        "campaign/<slug:campaign_slug>/create/", not_ported("SW-pages"), name="create"
    ),
    path("campaign/<slug:campaign_slug>/open/", not_ported("SW-pages"), name="open"),
    path(
        "master/<int:pk>/create/",
        not_ported("SW-pages"),
        name="create_master_table",
    ),
    path("<int:pk>/preview/", not_ported("SW-pages"), name="preview"),
    path(
        "<int:pk>/preview/portrait/<uuid:object_id>/",
        not_ported("SW-pages"),
        name="preview_portrait",
    ),
    path("character/<int:pk>/", not_ported("SW-panels"), name="character_panel"),
    path("foe/<uuid:pk>/", not_ported("SW-panels"), name="foe_panel"),
    path("pet/<uuid:pk>/", not_ported("SW-panels"), name="pet_panel"),
    path("vehicle/<uuid:pk>/", not_ported("SW-panels"), name="vehicle_panel"),
    path("pet/<uuid:pk>/roll/<str:mode>/", not_ported("SW-panels"), name="pet_roll"),
    path(
        "pet/<uuid:pk>/roll/action/<int:action_pk>/",
        not_ported("SW-panels"),
        {"mode": "action"},
        name="pet_action_roll",
    ),
    path(
        "pet/<uuid:pk>/health/<str:mode>/", not_ported("SW-panels"), name="pet_health"
    ),
    path(
        "foe/<uuid:pk>/health/<str:mode>/", not_ported("SW-panels"), name="foe_health"
    ),
    path(
        "foe/<uuid:pk>/protection/<int:protection_type_pk>/spend/",
        not_ported("SW-panels"),
        {"action": "spend"},
        name="foe_protection_spend",
    ),
    path(
        "foe/<uuid:pk>/protection/<int:protection_type_pk>/restore/",
        not_ported("SW-panels"),
        {"action": "restore"},
        name="foe_protection_restore",
    ),
    path(
        "foe/<uuid:pk>/protection/restore-all/",
        not_ported("SW-panels"),
        {"action": "restore-all"},
        name="foe_protection_restore_all",
    ),
    path(
        "pet/<uuid:pk>/protection/<int:protection_type_pk>/spend/",
        not_ported("SW-panels"),
        {"action": "spend"},
        name="pet_protection_spend",
    ),
    path(
        "pet/<uuid:pk>/protection/<int:protection_type_pk>/restore/",
        not_ported("SW-panels"),
        {"action": "restore"},
        name="pet_protection_restore",
    ),
    path(
        "pet/<uuid:pk>/protection/restore-all/",
        not_ported("SW-panels"),
        {"action": "restore-all"},
        name="pet_protection_restore_all",
    ),
]

urlpatterns = host_urlpatterns + taflor_urls.urlpatterns
