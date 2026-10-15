from channels.security.websocket import AllowedHostsOriginValidator
from django.urls import path

from apps.table.consumers import TableConsumer

# The socket is authenticated by the session cookie, so other sites must not
# be able to open it in the name of a logged in user.
websocket_urlpatterns = [
    path(
        "ws/table/<int:table_id>/",
        AllowedHostsOriginValidator(TableConsumer.as_asgi()),
    ),
]
