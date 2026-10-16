from channels.security.websocket import AllowedHostsOriginValidator
from django.urls import re_path

from .consumers import DiceConsumer

# Rolls and reveals act as the logged in user (session cookie), so only pages of
# our own hosts (ALLOWED_HOSTS) may open the socket, as for the table.
websocket_urlpatterns = [
    re_path(
        r"ws/campaign/(?P<room_name>[\w-]+)/$",
        AllowedHostsOriginValidator(DiceConsumer.as_asgi()),
    ),
]
