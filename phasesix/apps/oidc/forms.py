from django import forms
from django.utils.translation import gettext_lazy as _
from oauth2_provider.models import get_application_model

from apps.oidc.redirects import is_allowed_redirect_uri


class ClientForm(forms.ModelForm):
    """A user's own public client: a name and its exact redirect URIs."""

    class Meta:
        model = get_application_model()
        fields = ["name", "redirect_uris"]
        labels = {"name": _("Name"), "redirect_uris": _("Redirect URIs")}
        help_texts = {
            "name": _("Shown to people when they log in to your instance."),
            "redirect_uris": _(
                "One per line, exactly as your instance sends them. https, or http "
                "on 127.0.0.1, [::1] or localhost for a local test instance."
            ),
        }
        widgets = {"redirect_uris": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].required = True
        self.fields["name"].max_length = 100
        self.fields["redirect_uris"].required = True

    def clean_redirect_uris(self):
        uris = list(dict.fromkeys(self.cleaned_data["redirect_uris"].split()))
        refused = [uri for uri in uris if not is_allowed_redirect_uri(uri)]
        if refused:
            raise forms.ValidationError(
                _("Not allowed: %(uris)s. Use https, or http on a loopback address."),
                params={"uris": ", ".join(refused)},
            )
        if not uris:
            raise forms.ValidationError(_("Enter at least one redirect URI."))
        return " ".join(uris)
