from django.urls import path, reverse_lazy
from django.views.generic import RedirectView

from apps.rulebook import views

app_name = "rulebook"

urlpatterns = [
    # The chapters were pages until 0.29; old links lead to the books.
    path(
        "chapter/<int:pk>",
        RedirectView.as_view(url=reverse_lazy("rulebook:download"), permanent=True),
    ),
    path("download", views.DownloadView.as_view(), name="download"),
]
