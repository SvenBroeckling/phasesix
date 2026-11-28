from django.urls import path

from apps.table import preview, sandbox, views

app_name = "table"

urlpatterns = [
    path("try/", sandbox.TableSandboxView.as_view(), name="sandbox"),
    path(
        "campaign/<slug:campaign_slug>/",
        views.TableListView.as_view(),
        name="list",
    ),
    path(
        "campaign/<slug:campaign_slug>/create/",
        views.TableCreateView.as_view(),
        name="create",
    ),
    path(
        "campaign/<slug:campaign_slug>/open/",
        views.TableOpenView.as_view(),
        name="open",
    ),
    path(
        "master/<int:pk>/create/",
        views.MasterTableCreateView.as_view(),
        name="create_master_table",
    ),
    path("<int:pk>/", views.TableDetailView.as_view(), name="detail"),
    path("<int:pk>/preview/", preview.TablePreviewView.as_view(), name="preview"),
    path(
        "<int:pk>/preview/portrait/<uuid:object_id>/",
        preview.TablePreviewPortraitView.as_view(),
        name="preview_portrait",
    ),
    path("<int:pk>/dice-log/", views.TableDiceLogView.as_view(), name="dice_log"),
    path("<int:pk>/upload/", views.TableUploadView.as_view(), name="upload"),
    path("<int:pk>/plot/", views.TablePlotView.as_view(), name="plot"),
    path("<int:pk>/cloth/", views.TableClothView.as_view(), name="cloth"),
    path("<int:pk>/plot-add/", views.TablePlotAddView.as_view(), name="plot_add"),
    path(
        "<int:pk>/plot-foe-add/",
        views.TablePlotFoeAddView.as_view(),
        name="plot_foe_add",
    ),
    path(
        "<int:pk>/objects/<uuid:object_id>/keep-as/",
        views.TableKeepAsView.as_view(),
        name="keep_as",
    ),
    path("<int:pk>/sources/", views.TableSourcesView.as_view(), name="sources"),
    path(
        "<int:pk>/portrait/<uuid:object_id>/",
        views.TablePortraitView.as_view(),
        name="portrait",
    ),
    path("<int:pk>/props/", views.TablePropsView.as_view(), name="props"),
    path(
        "character/<int:pk>/",
        views.CharacterPanelView.as_view(),
        name="character_panel",
    ),
    path("foe/<uuid:pk>/", views.FoePanelView.as_view(), name="foe_panel"),
    path("pet/<uuid:pk>/", views.PetPanelView.as_view(), name="pet_panel"),
    path("vehicle/<uuid:pk>/", views.VehiclePanelView.as_view(), name="vehicle_panel"),
    path(
        "pet/<uuid:pk>/roll/<str:mode>/",
        views.PetRollView.as_view(),
        name="pet_roll",
    ),
    path(
        "pet/<uuid:pk>/roll/action/<int:action_pk>/",
        views.PetRollView.as_view(),
        {"mode": "action"},
        name="pet_action_roll",
    ),
    path(
        "pet/<uuid:pk>/health/<str:mode>/",
        views.PetHealthView.as_view(),
        name="pet_health",
    ),
    path(
        "foe/<uuid:pk>/health/<str:mode>/",
        views.TokenHealthView.as_view(),
        name="foe_health",
    ),
    path(
        "foe/<uuid:pk>/protection/<int:protection_type_pk>/spend/",
        views.TokenProtectionView.as_view(),
        {"action": "spend"},
        name="foe_protection_spend",
    ),
    path(
        "foe/<uuid:pk>/protection/<int:protection_type_pk>/restore/",
        views.TokenProtectionView.as_view(),
        {"action": "restore"},
        name="foe_protection_restore",
    ),
    path(
        "foe/<uuid:pk>/protection/restore-all/",
        views.TokenProtectionView.as_view(),
        {"action": "restore-all"},
        name="foe_protection_restore_all",
    ),
    path(
        "pet/<uuid:pk>/protection/<int:protection_type_pk>/spend/",
        views.PetProtectionView.as_view(),
        {"action": "spend"},
        name="pet_protection_spend",
    ),
    path(
        "pet/<uuid:pk>/protection/<int:protection_type_pk>/restore/",
        views.PetProtectionView.as_view(),
        {"action": "restore"},
        name="pet_protection_restore",
    ),
    path(
        "pet/<uuid:pk>/protection/restore-all/",
        views.PetProtectionView.as_view(),
        {"action": "restore-all"},
        name="pet_protection_restore_all",
    ),
    path("dice-preferences/", views.DicePreferencesView.as_view(), name="dice_prefs"),
    path("preferences/", views.TablePreferencesView.as_view(), name="prefs"),
    path("<int:pk>/world/", views.TableWorldView.as_view(), name="world"),
    path("<int:pk>/world-add/", views.TableWorldAddView.as_view(), name="world_add"),
    path("<int:pk>/world-foes/", views.TableWorldFoesView.as_view(), name="world_foes"),
]
