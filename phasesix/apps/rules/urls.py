from django.urls import path

from apps.rules import views

app_name = "rules"

urlpatterns = [
    path("templates/", views.TemplateListView.as_view(), name="template_list"),
    path(
        "templates/<int:pk>/",
        views.TemplateDetailView.as_view(),
        name="template_detail",
    ),
    path("foes/", views.FoeListView.as_view(), name="foe_list"),
    path("foes/<slug:slug>/", views.FoeDetailView.as_view(), name="foe_detail"),
]
