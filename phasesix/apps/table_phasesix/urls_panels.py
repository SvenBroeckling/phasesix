"""The sheets the table frames (``host.sheets``) and what their buttons post, under the
URL names of the retired ``apps.table``: the rules templates and ``sidebar_right.js``
reverse them."""

from django.urls import path

from apps.table_phasesix.views import panels

urlpatterns = [
    path(
        "character/<int:pk>/",
        panels.CharacterPanelView.as_view(),
        name="character_panel",
    ),
    path("foe/<uuid:pk>/", panels.FoePanelView.as_view(), name="foe_panel"),
    path("pet/<uuid:pk>/", panels.PetPanelView.as_view(), name="pet_panel"),
    path("vehicle/<uuid:pk>/", panels.VehiclePanelView.as_view(), name="vehicle_panel"),
    path(
        "pet/<uuid:pk>/roll/<str:mode>/",
        panels.PetRollView.as_view(),
        name="pet_roll",
    ),
    path(
        "pet/<uuid:pk>/roll/action/<int:action_pk>/",
        panels.PetRollView.as_view(),
        {"mode": "action"},
        name="pet_action_roll",
    ),
    path(
        "pet/<uuid:pk>/health/<str:mode>/",
        panels.PetHealthView.as_view(),
        name="pet_health",
    ),
    path(
        "foe/<uuid:pk>/health/<str:mode>/",
        panels.TokenHealthView.as_view(),
        name="foe_health",
    ),
    path(
        "foe/<uuid:pk>/protection/<int:protection_type_pk>/spend/",
        panels.TokenProtectionView.as_view(),
        {"action": "spend"},
        name="foe_protection_spend",
    ),
    path(
        "foe/<uuid:pk>/protection/<int:protection_type_pk>/restore/",
        panels.TokenProtectionView.as_view(),
        {"action": "restore"},
        name="foe_protection_restore",
    ),
    path(
        "foe/<uuid:pk>/protection/restore-all/",
        panels.TokenProtectionView.as_view(),
        {"action": "restore-all"},
        name="foe_protection_restore_all",
    ),
    path(
        "pet/<uuid:pk>/protection/<int:protection_type_pk>/spend/",
        panels.PetProtectionView.as_view(),
        {"action": "spend"},
        name="pet_protection_spend",
    ),
    path(
        "pet/<uuid:pk>/protection/<int:protection_type_pk>/restore/",
        panels.PetProtectionView.as_view(),
        {"action": "restore"},
        name="pet_protection_restore",
    ),
    path(
        "pet/<uuid:pk>/protection/restore-all/",
        panels.PetProtectionView.as_view(),
        {"action": "restore-all"},
        name="pet_protection_restore_all",
    ),
]
