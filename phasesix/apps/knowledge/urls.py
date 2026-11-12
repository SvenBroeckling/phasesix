from django.urls import path

from apps.knowledge.mcp import (
    McpView,
    MirrorView,
    SearchView,
    TableUploadUrlView,
    UploadUrlView,
)
from apps.knowledge.views import AccessCardView, TokenCreateView, TokenRevokeView

app_name = "knowledge"
urlpatterns = [
    path("mcp", McpView.as_view(), name="mcp"),
    path("access/", AccessCardView.as_view(), name="access_card"),
    path("access/token/", TokenCreateView.as_view(), name="token_create"),
    path("access/revoke/<int:pk>/", TokenRevokeView.as_view(), name="token_revoke"),
    path("upload/<str:signed>", UploadUrlView.as_view(), name="upload"),
    path(
        "table-upload/<str:signed>",
        TableUploadUrlView.as_view(),
        name="table-upload",
    ),
    path("search", SearchView.as_view(), name="search"),
    path("search.md", SearchView.as_view(markdown=True), name="search-markdown"),
    path("", MirrorView.as_view(), name="mirror-root"),
    path("<path:path>", MirrorView.as_view(), name="mirror"),
]
