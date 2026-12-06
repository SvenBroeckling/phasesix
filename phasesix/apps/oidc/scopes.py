from django.utils.translation import gettext_lazy as _
from oauth2_provider.scopes import BaseScopes

# The scopes Taflor relies on (SPEC §12.4). Scopes for PhaseSix's own data come later
# and need the user's consent like these.
SCOPES = {
    "openid": _("Confirm that you are logged in to PhaseSix"),
    "profile": _("See your public user name"),
    "email": _("See your e-mail address"),
}


class PhaseSixScopes(BaseScopes):
    def get_all_scopes(self):
        return SCOPES

    def get_available_scopes(self, application=None, request=None, *args, **kwargs):
        return list(SCOPES)

    def get_default_scopes(self, application=None, request=None, *args, **kwargs):
        return ["openid"]
