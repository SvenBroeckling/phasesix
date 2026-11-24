from django.urls import path

from apps.content_warnings import views

app_name = "content_warnings"

urlpatterns = [
    path("campaign/<int:pk>/", views.CampaignWidgetView.as_view(), name="campaign"),
    path(
        "campaign/<int:pk>/warnings/editor",
        views.WarningEditorView.as_view(),
        name="warning_editor",
    ),
    path(
        "campaign/<int:pk>/warnings/catalogue",
        views.WarningCatalogueView.as_view(),
        name="warning_catalogue",
    ),
    path(
        "campaign/<int:pk>/limits/group/<str:key>",
        views.LimitGroupView.as_view(),
        name="limit_group",
    ),
    path(
        "campaign/<int:pk>/warnings/add",
        views.AddWarningView.as_view(),
        name="add_warning",
    ),
    path(
        "campaign/<int:pk>/warnings/add-topic",
        views.AddWarningTopicView.as_view(),
        name="add_warning_topic",
    ),
    path(
        "campaign/<int:pk>/warnings/remove",
        views.RemoveWarningView.as_view(),
        name="remove_warning",
    ),
    path(
        "campaign/<int:pk>/warnings/move",
        views.MoveWarningView.as_view(),
        name="move_warning",
    ),
    path(
        "campaign/<int:pk>/warnings/order",
        views.OrderWarningsView.as_view(),
        name="order_warnings",
    ),
    path(
        "campaign/<int:pk>/topics/rename",
        views.RenameTopicView.as_view(),
        name="rename_topic",
    ),
    path(
        "campaign/<int:pk>/topics/remove",
        views.RemoveTopicView.as_view(),
        name="remove_topic",
    ),
    path(
        "campaign/<int:pk>/limits/set", views.SetLimitView.as_view(), name="set_limit"
    ),
    path(
        "campaign/<int:pk>/limits/add", views.AddLimitView.as_view(), name="add_limit"
    ),
]
