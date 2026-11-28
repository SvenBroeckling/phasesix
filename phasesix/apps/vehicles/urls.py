from django.urls import path

from apps.vehicles import views

app_name = "vehicles"

urlpatterns = [
    path("", views.VehicleListView.as_view(), name="vehicle_list"),
    path("<int:pk>/", views.VehicleDetailView.as_view(), name="vehicle_detail"),
    path("machinery/", views.VehicleMachineryListView.as_view(), name="machinery_list"),
    path(
        "machinery/<int:pk>/",
        views.VehicleMachineryDetailView.as_view(),
        name="machinery_detail",
    ),
]
