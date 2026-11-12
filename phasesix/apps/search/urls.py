from django.urls import path

from apps.search import views

app_name = "search"

urlpatterns = [
    path("", views.SearchView.as_view(), name="results"),
    path("palette/", views.PaletteResultsView.as_view(), name="palette"),
]
