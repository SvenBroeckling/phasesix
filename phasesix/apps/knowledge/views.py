import json

from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import User
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views import View
from django.views.decorators.cache import never_cache
from django_htmx.http import HttpResponseClientRedirect

from apps.knowledge.docs import absolute_url
from apps.knowledge.mcp import preferred_language
from apps.knowledge.models import AccessToken
from apps.knowledge.prompts import PROMPTS
from apps.portal.models import user_may_use_ai


def snippets(token):
    """Client configurations for the MCP endpoint and the mirror, as copy texts."""
    mcp_url = absolute_url(reverse("knowledge:mcp"))
    mirror_url = absolute_url(reverse("knowledge:mirror-root"))
    index_url = mirror_url + "index.md"
    mcp_json = {
        "mcpServers": {
            "phasesix": {
                "url": mcp_url,
                "headers": {"Authorization": f"Bearer {token}"},
            }
        }
    }
    return [
        {
            "title": "Claude Code",
            "hint": _("Run this in a terminal."),
            "text": f"claude mcp add --transport http phasesix {mcp_url} "
            f'--header "Authorization: Bearer {token}"',
        },
        {
            "title": "LM Studio, Cursor, Jan",
            "hint": _("Add this to the client's mcp.json."),
            "text": json.dumps(mcp_json, indent=2),
        },
        {
            "title": "Codex",
            "hint": _(
                "Add this to ~/.codex/config.toml and set the environment "
                "variable PHASESIX_TOKEN to your token. Older Codex versions "
                "also need experimental_use_rmcp_client = true at the top of "
                "the file."
            ),
            "text": f'[mcp_servers.phasesix]\nurl = "{mcp_url}"\n'
            'bearer_token_env_var = "PHASESIX_TOKEN"',
        },
        {
            "title": "Open WebUI",
            "hint": _(
                "Add an MCP server (Streamable HTTP) with bearer authentication "
                "under external tools."
            ),
            "text": f"URL: {mcp_url}\nBearer: {token}",
        },
        {
            "title": _("Markdown mirror"),
            "hint": _("Read the same documents without MCP, e.g. with curl."),
            "text": f'curl -H "Authorization: Bearer {token}" {index_url}',
        },
        {
            "title": _("Image upload"),
            "hint": _(
                "Upload an image to a document you may edit, here a character "
                "portrait. Use slot=backdrop for the backdrop image."
            ),
            "text": f'curl -T portrait.png -H "Authorization: Bearer {token}" '
            f'"{mirror_url}characters/<slug>.md?slot=main"',
        },
    ]


def prompts(user):
    """The entry prompts, with placeholders for their arguments."""
    lang = preferred_language(user)
    values = {
        "plot": {"plot": "<id>"},
        "world": {"world": "<slug>", "lang": lang},
        "data": {},
        "table": {"scope": "/campaigns/<slug>"},
    }
    return [
        {
            "title": prompt.title,
            "hint": prompt.description,
            "text": prompt.render(**values[name]),
        }
        for name, prompt in PROMPTS.items()
    ]


@method_decorator(never_cache, name="dispatch")
class AccessCardView(LoginRequiredMixin, View):
    """The LLM access card on the user's own profile."""

    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not user_may_use_ai(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def handle_no_permission(self):
        if self.request.htmx and not self.request.user.is_authenticated:
            # A redirect would swap the login page into the card.
            next_url = self.request.htmx.current_url or self.request.get_full_path()
            login = redirect_to_login(next_url)
            return HttpResponseClientRedirect(login.url)
        return super().handle_no_permission()

    def get(self, request):
        return self.render_card()

    def render_card(self, token=None):
        user = self.request.user
        access_token = AccessToken.objects.filter(user=user).first()
        placeholder = _("<your token>")
        context = {
            "access_token": access_token,
            "token": token,
            "placeholder": placeholder,
        }
        if access_token:
            context["snippets"] = snippets(token or placeholder)
            context["prompts"] = prompts(user)
        return render(self.request, "knowledge/_profile_card_body.html", context)


class TokenCreateView(AccessCardView):
    """Issue a new token; the response shows it once."""

    http_method_names = ["post"]

    def post(self, request):
        with transaction.atomic():
            # Two requests at once would race on the one token per user.
            User.objects.select_for_update().get(pk=request.user.pk)
            token = AccessToken.issue(request.user)
        return self.render_card(token)


class TokenRevokeView(AccessCardView):
    http_method_names = ["post"]

    def post(self, request):
        AccessToken.objects.filter(user=request.user).delete()
        return self.render_card()
