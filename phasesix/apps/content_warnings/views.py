"""The campaign widget: content warnings, the game master's editor, each
participant's lines and veils and the group's combined list.

Every endpoint answers with the whole widget as the requesting user sees it
(``widget.campaign_widget_context``), for htmx to swap in place; a request
without htmx is sent back to the campaign page. Who may do what:

- read the widget: whoever may see the campaign
  (``apps.campaigns.access.require_campaign_visible``), each getting their
  part only;
- change the campaign's content warnings and own topics: its game master
  (``Campaign.may_edit``);
- set their own lines and veils: its participants (``limits.may_mark``).

A topic comes in as a form value (``lists.target_value``) and goes through
``lists.target_from_value``; a malformed, unknown or another campaign's value
is a 400, all alike. Nothing here logs, notifies or pushes a change to
other users.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.views import View

from apps.campaigns.access import require_campaign_visible
from apps.campaigns.models import Campaign
from apps.content_warnings import limits, lists
from apps.content_warnings.models import CampaignTopic
from apps.content_warnings.widget import campaign_widget_context
from apps.plots.visibility import is_player_preview

WIDGET_TEMPLATE = "content_warnings/campaign/_widget.html"
LEVELS = (limits.LINE, limits.VEIL)


class BadRequest(Exception):
    """The request names no valid topic, level or direction (answered 400)."""


def _message(error):
    return " ".join(str(message) for message in error.messages)


class CampaignWidgetView(View):
    """The widget of campaign ``pk`` for whoever may see the campaign."""

    def dispatch(self, request, *args, **kwargs):
        self.campaign = get_object_or_404(Campaign, pk=kwargs["pk"])
        require_campaign_visible(request, self.campaign)
        return super().dispatch(request, *args, **kwargs)

    #: The part of the widget a change keeps unfolded.
    opened = None

    def render_widget(self, errors=None):
        context = campaign_widget_context(
            self.campaign,
            self.request.user,
            as_player=is_player_preview(self.request, self.campaign),
            errors=errors,
            opened=self.opened if self.request.method == "POST" else None,
            acted=self.request.POST.get("value"),
        )
        return render(self.request, WIDGET_TEMPLATE, context)

    def get(self, request, *args, **kwargs):
        return self.render_widget()


class WidgetActionView(CampaignWidgetView):
    """A POST that changes the widget; subclasses check ``allowed`` and
    implement ``act``, which returns the rejected input (see
    ``campaign_widget_context``) or None."""

    http_method_names = ["post"]

    def allowed(self, user):
        raise NotImplementedError

    def act(self, data):
        raise NotImplementedError

    def target(self, value):
        try:
            return lists.target_from_value(self.campaign, value)
        except ValueError as error:
            raise BadRequest from error

    def own_topic(self, value):
        topic = self.target(value)
        if not isinstance(topic, CampaignTopic):
            raise BadRequest
        return topic

    def post(self, request, *args, **kwargs):
        if not self.allowed(request.user):
            raise PermissionDenied
        try:
            errors = self.act(request.POST)
        except BadRequest:
            return HttpResponseBadRequest()
        if not request.htmx:
            return HttpResponseRedirect(
                f"{self.campaign.get_absolute_url()}#content-warnings-{self.campaign.pk}"
            )
        return self.render_widget(errors)


class GameMasterActionView(WidgetActionView):
    opened = "editor"

    def allowed(self, user):
        return self.campaign.may_edit(user)

    def reorder(self, targets):
        """Put ``targets`` (current content warnings) first, in this order,
        followed by the other current ones; adds and removes nothing."""
        current = [entry.target for entry in lists.campaign_warnings(self.campaign)]
        keys = {lists.target_value(target) for target in current}
        first = [target for target in targets if lists.target_value(target) in keys]
        first_keys = {lists.target_value(target) for target in first}
        rest = [
            target for target in current if lists.target_value(target) not in first_keys
        ]
        lists.set_campaign_warnings(self.campaign, first + rest)


class AddWarningView(GameMasterActionView):
    """Append a catalogue or own topic (``value``) to the content warnings."""

    def act(self, data):
        lists.add_campaign_warning(self.campaign, self.target(data.get("value")))


class AddWarningTopicView(GameMasterActionView):
    """Append a content warning by ``name``: the catalogue topic of that name,
    else an own topic of the campaign."""

    def act(self, data):
        name = data.get("name", "")
        try:
            lists.add_campaign_topic(self.campaign, name)
        except ValidationError as error:
            return {"warning_topic": (_message(error), name)}


class RemoveWarningView(GameMasterActionView):
    """Take ``value`` off the content warnings; marks on it stay."""

    def act(self, data):
        lists.remove_campaign_warning(self.campaign, self.target(data.get("value")))


class MoveWarningView(GameMasterActionView):
    """Move the content warning ``value`` one place ``up`` or ``down``."""

    def act(self, data):
        direction = data.get("direction")
        if direction not in ("up", "down"):
            raise BadRequest
        value = lists.target_value(self.target(data.get("value")))
        current = [entry.target for entry in lists.campaign_warnings(self.campaign)]
        values = [lists.target_value(target) for target in current]
        if value not in values:
            return None
        index = values.index(value)
        other = index - 1 if direction == "up" else index + 1
        if 0 <= other < len(current):
            current[index], current[other] = current[other], current[index]
            lists.set_campaign_warnings(self.campaign, current)
        return None


class OrderWarningsView(GameMasterActionView):
    """Reorder the content warnings: the ``value`` list first, in its order,
    then those it leaves out. For a drag and drop list."""

    def act(self, data):
        self.reorder([self.target(value) for value in data.getlist("value")])


class RenameTopicView(GameMasterActionView):
    """Rename the campaign's own topic ``value`` to ``name``."""

    def act(self, data):
        topic = self.own_topic(data.get("value"))
        name = data.get("name", "")
        try:
            lists.rename_topic(self.campaign, topic, name)
        except ValidationError as error:
            return {"rename": (lists.target_value(topic), _message(error), name)}


class RemoveTopicView(GameMasterActionView):
    """Delete the campaign's own topic ``value``, everybody's marks on it
    and its place among the content warnings."""

    def act(self, data):
        lists.remove_topic(self.campaign, self.own_topic(data.get("value")))


class ParticipantActionView(WidgetActionView):
    opened = "choice"

    def allowed(self, user):
        return limits.may_mark(self.campaign, user)


class SetLimitView(ParticipantActionView):
    """The user marks ``value`` as a ``line`` or a ``veil``, or clears the
    mark with an empty ``level``."""

    def act(self, data):
        level = data.get("level", "")
        if level not in ("", *LEVELS):
            raise BadRequest
        target = self.target(data.get("value"))
        limits.set_limit(self.campaign, self.request.user, target, level or None)


class AddLimitView(ParticipantActionView):
    """The user marks a topic by ``name`` (a catalogue topic of that name or
    an own topic, added if new) as a ``line`` or a ``veil``."""

    def act(self, data):
        level = data.get("level")
        if level not in LEVELS:
            raise BadRequest
        name = data.get("name", "")
        try:
            limits.add_topic_limit(self.campaign, self.request.user, name, level)
        except ValidationError as error:
            return {"limit_topic": (_message(error), name)}
