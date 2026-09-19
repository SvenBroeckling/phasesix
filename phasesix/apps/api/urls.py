from django.urls import path

from . import views

app_name = "api"

urlpatterns = [
    path("dump/<str:model>", views.DumpApiView.as_view(), name="dump_api"),
    path(
        "upload_rulebook", views.UploadRulebooksView.as_view(), name="upload_rulebook"
    ),
]
