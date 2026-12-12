from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.generic import TemplateView
from django.views.static import serve

from apps.characters.feeds import LatestModifiedAdmin, LatestNewAdmin
from apps.portal.forms import CustomRegistrationForm
from apps.portal.views import (
    ActivationCompleteView,
    ActivationView,
    IndexView,
    PasswordResetView,
    RegistrationCompleteView,
    RegistrationView,
)

urlpatterns = [
    path("", IndexView.as_view(), name="index"),
    path("feeds/new_admin/", LatestNewAdmin()),
    path("feeds/modified_admin/", LatestModifiedAdmin()),
    path("api/", include("apps.api.urls", namespace="api")),
    path("", include("apps.oidc.urls")),
    path("", include("apps.characters.urls", namespace="characters")),
    path("admin/", admin.site.urls),
    path(
        "contact/", TemplateView.as_view(template_name="contact.html"), name="contact"
    ),
    path("campaigns/", include("apps.campaigns.urls", namespace="campaigns")),
    path("magic/", include("apps.magic.urls", namespace="magic")),
    path("forum/", include("apps.forum.urls", namespace="forum")),
    path("rulebook/", include("apps.rulebook.urls", namespace="rulebook")),
    path("homebrew/", include("apps.homebrew.urls", namespace="homebrew")),
    path("rules/vehicles/", include("apps.vehicles.urls", namespace="vehicles")),
    path("rules/", include("apps.rules.urls", namespace="rules")),
    path("armory/", include("apps.armory.urls", namespace="armory")),
    path(
        "body_modifications/",
        include("apps.body_modifications.urls", namespace="body_modifications"),
    ),
    path("world/", include("apps.worlds.urls", namespace="world")),
    path(
        "curators_desk/", include("apps.curators_desk.urls", namespace="curators_desk")
    ),
    path("plots/", include("apps.plots.urls", namespace="plots")),
    path(
        "content-warnings/",
        include("apps.content_warnings.urls", namespace="content_warnings"),
    ),
    # Taflor's management pages (plugins, skins, audit log, a game's screens): instance
    # admins (superusers) see every screen, a GM the screens of the games they lead
    # (PhaseSixHost.led_game_ids). The table page's "Manage" link leads here.
    path("table/manage/", include("taflor_server.manage.urls")),
    path("table/", include("apps.table_phasesix.urls", namespace="table")),
    path("llm/", include("apps.knowledge.urls", namespace="knowledge")),
    path("search/", include("apps.search.urls", namespace="search")),
    path(
        "accounts/password_reset/",
        PasswordResetView.as_view(),
        name="password_reset",
    ),
    path("accounts/", include("django.contrib.auth.urls")),
    path(
        "accounts/register/",
        RegistrationView.as_view(form_class=CustomRegistrationForm),
        name="django_registration_register",
    ),
    path(
        "accounts/activate/",
        ActivationView.as_view(),
        name="django_registration_activate",
    ),
    path(
        "accounts/activate/complete/",
        ActivationCompleteView.as_view(),
        name="django_registration_activation_complete",
    ),
    path(
        "accounts/register/complete/",
        RegistrationCompleteView.as_view(),
        name="django_registration_complete",
    ),
    path("accounts/", include("django_registration.backends.activation.urls")),
    path("i18n/", include("django.conf.urls.i18n")),
    path("portal/", include("apps.portal.urls", namespace="portal")),
]

if settings.DEBUG:
    urlpatterns += [
        re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT})
    ]
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    if settings.DEBUG_TOOLBAR:
        urlpatterns += [path("__debug__/", include("debug_toolbar.urls"))]

# Brand-style error pages (phasesix/error_views.py); Django uses them only with DEBUG=False.
handler400 = "phasesix.error_views.bad_request"
handler403 = "phasesix.error_views.permission_denied"
handler404 = "phasesix.error_views.page_not_found"
handler500 = "phasesix.error_views.server_error"
