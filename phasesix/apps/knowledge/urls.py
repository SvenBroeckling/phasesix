from django.urls import path

from apps.knowledge.mcp import McpView, MirrorView
from apps.knowledge.views import AccessCardView, TokenCreateView, TokenRevokeView

app_name = "knowledge"
urlpatterns = [
    path("mcp", McpView.as_view(), name="mcp"),
    path("access/", AccessCardView.as_view(), name="access_card"),
    path("access/token/", TokenCreateView.as_view(), name="token_create"),
    path("access/revoke/", TokenRevokeView.as_view(), name="token_revoke"),
    path("", MirrorView.as_view(), name="mirror-root"),
    path("<path:path>", MirrorView.as_view(), name="mirror"),
]
