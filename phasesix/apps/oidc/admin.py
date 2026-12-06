"""django-oauth-toolkit's admins in unfold's look.

``OAUTH2_PROVIDER["*_ADMIN_CLASS"]`` names the classes here, and ``oauth2_provider.admin``
registers them. Each one keeps DOT's admin first in its bases, so its token and code
masking, its revoke actions and its add and delete permissions stay as they are.

The classes are made on first access (``__getattr__``), not at import: ``oauth2_provider.admin``
looks them up while it is being imported itself, and this module is autodiscovered before it
(``apps.oidc`` comes first in ``INSTALLED_APPS``). Importing it at module level here would
import this module half-done from there.
"""

from unfold.admin import ModelAdmin

NAMES = (
    "ApplicationAdmin",
    "AccessTokenAdmin",
    "GrantAdmin",
    "IDTokenAdmin",
    "RefreshTokenAdmin",
)
_classes = {}


def __getattr__(name):
    if name not in NAMES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    if name not in _classes:
        from oauth2_provider import admin as dot_admin

        base = getattr(dot_admin, name)
        _classes[name] = type(name, (base, ModelAdmin), {"__module__": __name__})
    return _classes[name]
