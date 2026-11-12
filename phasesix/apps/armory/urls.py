from django.urls import path
from django.views.generic import RedirectView

from apps.armory import views

app_name = "armory"

urlpatterns = [
    # The former Material overview: the main navigation's "Material" opens the
    # foe list now; old links follow it there.
    path(
        "marterial/",
        RedirectView.as_view(pattern_name="rules:foe_list", permanent=True),
    ),
    path("weapons/", views.WeaponListView.as_view(), name="weapon_list"),
    path("riot_gear/", views.RiotGearListView.as_view(), name="riot_gear_list"),
    path("items/", views.ItemListView.as_view(), name="item_list"),
    path("weapons/<int:pk>/", views.WeaponDetailView.as_view(), name="weapon_detail"),
    path(
        "riot_gear/<int:pk>/",
        views.RiotGearDetailView.as_view(),
        name="riot_gear_detail",
    ),
    path("items/<int:pk>/", views.ItemDetailView.as_view(), name="item_detail"),
]
