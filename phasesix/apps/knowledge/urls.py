from django.urls import path

from apps.knowledge.mcp import McpView, MirrorView

app_name = "knowledge"
urlpatterns = [
    path("mcp", McpView.as_view(), name="mcp"),
    path("", MirrorView.as_view(), name="mirror-root"),
    path("<path:path>", MirrorView.as_view(), name="mirror"),
]
