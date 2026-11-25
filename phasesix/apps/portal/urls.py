from django.urls import path

from apps.portal import views

app_name = "portal"

urlpatterns = [
    path(
        "xhr/image-focal-point",
        views.UpdateImageFocalPointView.as_view(),
        name="update_image_focal_point",
    ),
    path("profile/<slug:slug>", views.ProfileView.as_view(), name="profile"),
    path(
        "wrapup/<int:pk>/<int:year>",
        views.YearlyWrapUpView.as_view(),
        name="wrapup",
    ),
    path(
        "wrapup/<int:pk>/<int:year>/og.jpg",
        views.YearlyWrapUpImageView.as_view(),
        name="wrapup_image",
    ),
]
