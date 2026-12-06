from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views.generic import CreateView, DeleteView, ListView
from oauth2_provider.models import get_application_model
from oauth2_provider.settings import oauth2_settings

from apps.oidc.forms import ClientForm

Application = get_application_model()


class OwnClientsMixin(LoginRequiredMixin):
    """Every page works on the logged-in user's own clients only."""

    def get_queryset(self):
        return Application.objects.filter(user=self.request.user).order_by("name", "pk")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["issuer"] = oauth2_settings.OIDC_ISS_ENDPOINT
        return context


class ClientListView(OwnClientsMixin, ListView):
    template_name = "oidc/client_list.html"
    context_object_name = "clients"


class ClientCreateView(OwnClientsMixin, CreateView):
    template_name = "oidc/client_form.html"
    form_class = ClientForm
    success_url = reverse_lazy("oidc:client_list")

    def dispatch(self, request, *args, **kwargs):
        # The model refuses RS256 clients while the issuer has no signing key.
        if request.user.is_authenticated and not oauth2_settings.OIDC_RSA_PRIVATE_KEY:
            messages.error(request, _("Logging in with PhaseSix is not set up yet."))
            return redirect("oidc:client_list")
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        # Set before validation: the model's clean() checks the grant type and algorithm.
        kwargs["instance"] = Application(
            user=self.request.user,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            algorithm=Application.RS256_ALGORITHM,
            skip_authorization=False,
        )
        return kwargs

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(
            self.request,
            _("Registered %(name)s. Enter its client ID in your instance.")
            % {"name": self.object.name},
        )
        return response


class ClientDeleteView(OwnClientsMixin, DeleteView):
    template_name = "oidc/client_confirm_delete.html"
    context_object_name = "client"
    success_url = reverse_lazy("oidc:client_list")
