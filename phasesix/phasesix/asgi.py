import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "phasesix.settings")
django.setup()

import taflor_server.routing
from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from django.core.asgi import get_asgi_application

import apps.campaigns.routing

application = ProtocolTypeRouter(
    {
        "http": get_asgi_application(),
        "websocket": AuthMiddlewareStack(
            URLRouter(
                apps.campaigns.routing.websocket_urlpatterns
                + taflor_server.routing.websocket_urlpatterns
            )
        ),
    }
)
