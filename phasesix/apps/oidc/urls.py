from django.urls import include, path
from oauth2_provider import urls as oauth2_urls
from oauth2_provider.views import ConnectDiscoveryInfoView

from apps.oidc import views

client_patterns = [
    path("", views.ClientListView.as_view(), name="client_list"),
    path("new/", views.ClientCreateView.as_view(), name="client_create"),
    path("<int:pk>/delete/", views.ClientDeleteView.as_view(), name="client_delete"),
]

# Mounted at the site root: the issuer is https://phasesix.org, so OIDC discovery
# lives at /.well-known/openid-configuration. DOT's authorize, token, userinfo and
# JWKS endpoints sit under /o/; its own client management pages are left out.
oauth2_patterns = [
    p
    for p in oauth2_urls.base_urlpatterns + oauth2_urls.oidc_urlpatterns
    if p.name not in {"rp-initiated-logout"} and not p.name.startswith("device")
]

urlpatterns = [
    path(
        ".well-known/openid-configuration",
        ConnectDiscoveryInfoView.as_view(),
        name="oidc_discovery",
    ),
    path("o/", include((oauth2_patterns, "oauth2_provider"))),
    path("oidc/clients/", include((client_patterns, "oidc"))),
]
