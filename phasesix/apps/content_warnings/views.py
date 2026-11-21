"""The campaign widget: content warnings, the game master's editor, each
participant's lines and veils and the group's combined list.

The page first gets only what shows at once (``CampaignWidgetView``); the
topic groups to mark and the game master's catalogue load when they are
opened (``LimitGroupView``, ``WarningCatalogueView``). A change answers with
the parts it changed, the one that sent it as the target and the others
out of band (``hx-swap-oob``), so open groups and the open editor stay open
and the focus stays where the user was. Every form sends the keys of the
parts the page has loaded (``loaded``), so loaded copies are updated and
nothing else is sent. A request without htmx goes back to the campaign
page, with a rejected name as a message.

Who may do what:

- read the widget: whoever may see the campaign
  (``apps.campaigns.access.require_campaign_visible``), each getting their
  part only;
- change the campaign's content warnings and own topics, load the
  catalogue to add from: its game master (``Campaign.may_edit``);
- set their own lines and veils, load the topic groups: its participants
  (``limits.may_mark``).

A topic comes in as a form value (``lists.target_value``) and goes through
``lists.target_from_value``; a malformed, unknown or another campaign's value
is a 400, all alike. Nothing here logs, notifies or pushes a change to
other users.
"""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseRedirect,
)
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.views import View

from apps.campaigns.access import require_campaign_visible
from apps.campaigns.models import Campaign
from apps.content_warnings import limits, lists
from apps.content_warnings.models import CampaignTopic
from apps.content_warnings.widget import (
    CAMPAIGN,
    OWN,
    CampaignWidget,
    UnknownGroup,
)
from apps.plots.visibility import is_player_preview

PARTS = "content_warnings/campaign/"
WIDGET_TEMPLATE = PARTS + "_widget.html"
LEVELS = (limits.LINE, limits.VEIL)
ADD_LIST = "add-list"


class BadRequest(Exception):
    """The request names no valid topic, level or direction (answered 400)."""


def _message(error):
    return " ".join(str(message) for message in error.messages)


class CampaignWidgetMixin:
    """Resolves ``self.campaign`` from ``pk`` for whoever may see it and
    builds the ``CampaignWidget`` of the request."""

    def dispatch(self, request, *args, **kwargs):
        self.campaign = get_object_or_404(Campaign, pk=kwargs["pk"])
        require_campaign_visible(request, self.campaign)
        return super().dispatch(request, *args, **kwargs)

    def make_widget(self):
        data = self.request.POST if self.request.method == "POST" else {}
        return CampaignWidget(
            self.campaign,
            self.request.user,
            as_player=is_player_preview(self.request, self.campaign),
            loaded=data.getlist("loaded") if data else (),
        )

    def render_parts(self, widget, main, oob=(), **extra):
        """``main`` (a part's template name, or "") for the request's
        target, then the ``oob`` parts out of band."""
        context = widget.context(campaign_key=str(self.campaign.pk), **extra)
        html = [render_to_string(PARTS + main, context, self.request)] if main else []
        for part, part_extra in oob:
            html.append(
                render_to_string(
                    PARTS + part, {**context, **part_extra, "oob": True}, self.request
                )
            )
        return HttpResponse("".join(html))


class CampaignWidgetView(CampaignWidgetMixin, View):
    """The widget of campaign ``pk``, as much as shows at once."""

    def get(self, request, *args, **kwargs):
        widget = self.make_widget()
        context = widget.context(campaign_key=str(self.campaign.pk))
        return render(request, WIDGET_TEMPLATE, context)


class LimitGroupView(CampaignWidgetMixin, View):
    """One group of topics to mark (``key``: ``campaign``, ``own``,
    ``common`` or ``category-<identifier>``), for participants; an unknown
    key is a 404."""

    def get(self, request, *args, **kwargs):
        widget = self.make_widget()
        if not widget.may_mark:
            raise PermissionDenied
        try:
            group = widget.group(kwargs["key"])
        except UnknownGroup as error:
            raise Http404 from error
        return self.render_parts(widget, "_group_body.html", group=group, loaded=True)


class WarningEditorView(CampaignWidgetMixin, View):
    """The game master's ordered list and own topics, loaded when the
    editor opens."""

    def get(self, request, *args, **kwargs):
        widget = self.make_widget()
        if not self.campaign.may_edit(request.user):
            raise PermissionDenied
        return self.render_parts(widget, "_editor_body.html", loaded=True)


class WarningCatalogueView(CampaignWidgetMixin, View):
    """The catalogue the game master adds content warnings from."""

    def get(self, request, *args, **kwargs):
        widget = self.make_widget()
        if not self.campaign.may_edit(request.user):
            raise PermissionDenied
        return self.render_parts(widget, "_editor_add_list.html")


class WidgetActionView(CampaignWidgetMixin, View):
    """A POST that changes the widget. Subclasses check ``allowed``, change
    things in ``act`` (setting the widget's ``errors`` and ``focus``) and
    name the parts to send back in ``respond``."""

    http_method_names = ["post"]

    def allowed(self, user):
        raise NotImplementedError

    def act(self, widget, data):
        raise NotImplementedError

    def respond(self, widget):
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
        widget = self.make_widget()
        try:
            self.act(widget, request.POST)
        except BadRequest:
            return HttpResponseBadRequest()
        if not request.htmx:
            for error in widget.errors.values():
                messages.error(request, error[-2])
            return HttpResponseRedirect(
                f"{self.campaign.get_absolute_url()}#content-warnings-{self.campaign.pk}"
            )
        return self.respond(widget)

    def loaded_groups(self, widget, keys):
        """``oob`` entries for the loaded topic groups among ``keys``."""
        return [
            ("_group_body.html", {"group": widget.group(key), "loaded": True})
            for key in keys
            if key in widget.loaded
        ]


class GameMasterActionView(WidgetActionView):
    """The game master's changes answer with the editor's ordered list (or
    the add form that was sent) and, out of band, the labels, the loaded
    catalogue and topic groups, and the game master's own marks and the
    combined list, which renaming or deleting an own topic changes."""

    main = "_editor_body.html"

    def allowed(self, user):
        return self.campaign.may_edit(user)

    def respond(self, widget):
        oob = [("_current.html", {})]
        if self.main != "_editor_body.html":
            oob.append(("_editor_body.html", {"loaded": True}))
        if self.main != "_editor_add_list.html" and ADD_LIST in widget.loaded:
            oob.append(("_editor_add_list.html", {}))
        if widget.focus_id == "add-topic" and self.main != "_editor_add_topic.html":
            oob.append(("_editor_add_topic.html", {}))
        if widget.may_mark:
            oob += self.loaded_groups(widget, [CAMPAIGN, OWN])
            oob += [("_own_marks.html", {}), ("_combined.html", {})]
        return self.render_parts(widget, self.main, oob, loaded=True)

    def move_focus(self, widget, current, index, controls):
        """Focus the first of ``controls`` the item at ``index`` of the new
        list ``current`` has (the up button of the first item is gone)."""
        last = len(current) - 1
        for control in controls:
            if (control == "up" and index == 0) or (
                control == "down" and index == last
            ):
                continue
            widget.focus = (lists.target_value(current[index]), control)
            return

    def focus_neighbour(self, widget, before, removed, control):
        """After ``removed`` left the list ``before``: focus ``control`` of
        the next item, else of the previous one, else the add form."""
        values = [lists.target_value(target) for target in before]
        index = values.index(removed) if removed in values else -1
        rest = values[index + 1 :] + values[:index][::-1] if index >= 0 else []
        if rest:
            widget.focus = (rest[0], control)
        else:
            widget.focus_id = "add-topic"


class AddWarningView(GameMasterActionView):
    """Append a catalogue or own topic (``value``) to the content warnings;
    answers with the catalogue again, without it."""

    main = "_editor_add_list.html"

    def act(self, widget, data):
        lists.add_campaign_warning(self.campaign, self.target(data.get("value")))


class AddWarningTopicView(GameMasterActionView):
    """Append a content warning by ``name``: the catalogue topic of that name,
    else an own topic of the campaign."""

    main = "_editor_add_topic.html"

    def act(self, widget, data):
        name = data.get("name", "")
        try:
            lists.add_campaign_topic(self.campaign, name)
        except ValidationError as error:
            widget.errors["warning_topic"] = (_message(error), name)


class RemoveWarningView(GameMasterActionView):
    """Take ``value`` off the content warnings; marks on it stay."""

    def act(self, widget, data):
        target = self.target(data.get("value"))
        before = [entry.target for entry in lists.campaign_warnings(self.campaign)]
        lists.remove_campaign_warning(self.campaign, target)
        self.focus_neighbour(widget, before, lists.target_value(target), "remove")


class MoveWarningView(GameMasterActionView):
    """Move the content warning ``value`` one place ``up`` or ``down``. The
    list is read and written under the campaign's lock, so a warning added
    at the same moment is kept."""

    def act(self, widget, data):
        direction = data.get("direction")
        if direction not in ("up", "down"):
            raise BadRequest
        value = lists.target_value(self.target(data.get("value")))
        with transaction.atomic():
            lists.lock_campaign(self.campaign.pk)
            current = [entry.target for entry in lists.campaign_warnings(self.campaign)]
            values = [lists.target_value(target) for target in current]
            if value not in values:
                return
            index = values.index(value)
            other = index - 1 if direction == "up" else index + 1
            if 0 <= other < len(current):
                current[index], current[other] = current[other], current[index]
                lists.set_campaign_warnings(self.campaign, current)
                index = other
        opposite = "down" if direction == "up" else "up"
        self.move_focus(widget, current, index, [direction, opposite, "remove"])


class OrderWarningsView(GameMasterActionView):
    """Reorder the content warnings: the ``value`` list first, in its order,
    then those it leaves out; adds and removes nothing. For a drag and drop
    list. Read and written under the campaign's lock."""

    def act(self, widget, data):
        targets = [self.target(value) for value in data.getlist("value")]
        with transaction.atomic():
            lists.lock_campaign(self.campaign.pk)
            current = [entry.target for entry in lists.campaign_warnings(self.campaign)]
            keys = {lists.target_value(target) for target in current}
            first, seen = [], set()
            for target in targets:
                key = lists.target_value(target)
                if key in keys and key not in seen:
                    seen.add(key)
                    first.append(target)
            rest = [t for t in current if lists.target_value(t) not in seen]
            lists.set_campaign_warnings(self.campaign, first + rest)


class RenameTopicView(GameMasterActionView):
    """Rename the campaign's own topic ``value`` to ``name``."""

    def act(self, widget, data):
        topic = self.own_topic(data.get("value"))
        name = data.get("name", "")
        try:
            lists.rename_topic(self.campaign, topic, name)
        except ValidationError as error:
            widget.errors["rename"] = (lists.target_value(topic), _message(error), name)


class RemoveTopicView(GameMasterActionView):
    """Delete the campaign's own topic ``value``, everybody's marks on it
    and its place among the content warnings."""

    def act(self, widget, data):
        topic = self.own_topic(data.get("value"))
        before = list(lists.campaign_topics(self.campaign))
        lists.remove_topic(self.campaign, topic)
        self.focus_neighbour(widget, before, lists.target_value(topic), "delete")


class ParticipantActionView(WidgetActionView):
    def allowed(self, user):
        return limits.may_mark(self.campaign, user)

    def mark_parts(self, widget, target, skip=None):
        """``oob`` entries for ``target``'s rows in the loaded groups (all
        of the own topics' group for an own topic), except the group
        ``skip`` the response's target shows, then the viewer's marks and
        the combined list."""
        oob = []
        for key in widget.groups_of(target) if target is not None else ():
            if key == skip or key not in widget.loaded:
                continue
            if key == OWN:
                oob += self.loaded_groups(widget, [OWN])
                continue
            topic = widget.topic(target, key)
            oob.append(("_limit_row.html", {"topic": topic}))
        return oob + [("_own_marks.html", {}), ("_combined.html", {})]


class SetLimitView(ParticipantActionView):
    """The user marks ``value`` as a ``line`` or a ``veil``, or clears the
    mark with an empty ``level``, in the row of group ``group``.

    Answers with that row and the topic's rows in other loaded groups. A row
    among the campaign's own topics answers with that whole group, which
    loses the topic when its last mark goes (the focus moves to the
    neighbouring row, or to the form to add a topic).
    """

    def act(self, widget, data):
        level = data.get("level", "")
        if level not in ("", *LEVELS):
            raise BadRequest
        target = self.target(data.get("value"))
        self.group = data.get("group", "")
        self.target_obj = target
        widget.focus = (lists.target_value(target), level or "none")
        own_before = list(widget.topics)
        limits.set_limit(self.campaign, self.request.user, target, level or None)
        widget.forget()
        if isinstance(target, CampaignTopic) and target not in widget.topics:
            # Its last mark went, and the topic with it: focus a neighbour.
            self.target_obj = None
            self.focus_next_own_topic(widget, own_before, target)

    def focus_next_own_topic(self, widget, before, gone):
        index = before.index(gone)
        shown = [
            topic
            for topic in before[index + 1 :] + before[:index][::-1]
            if lists.target_value(topic) not in widget.listed_keys
        ]
        if shown:
            topic = shown[0]
            widget.focus = (
                lists.target_value(topic),
                widget.own.level_of(topic) or "none",
            )
        else:
            widget.focus, widget.focus_id = None, "add-limit"

    def respond(self, widget):
        target = self.target_obj
        if self.group == OWN:
            oob = self.mark_parts(widget, target, skip=OWN)
            if widget.focus_id == "add-limit":
                oob.append(("_add_limit.html", {}))
            response = self.render_parts(
                widget,
                "_group_body.html",
                oob,
                group=widget.group(OWN),
                loaded=True,
            )
            # The row may be gone with its topic: swap the whole group.
            response["HX-Retarget"] = f"#lv-{self.campaign.pk}-group-{OWN}"
            response["HX-Reswap"] = "outerHTML"
            return response
        main, extra = "", {}
        if target is not None and self.group in widget.groups_of(target):
            main = "_limit_row.html"
            extra["topic"] = widget.topic(target, self.group)
            extra["topic"].focus = widget.focus[1]
        return self.render_parts(
            widget, main, self.mark_parts(widget, target, skip=self.group), **extra
        )


class AddLimitView(ParticipantActionView):
    """The user marks a topic by ``name`` (a catalogue topic of that name or
    an own topic, added if new) as a ``line`` or a ``veil``. Answers with the
    add form, cleared or with the error, and the topic's loaded rows."""

    def act(self, widget, data):
        level = data.get("level")
        if level not in LEVELS:
            raise BadRequest
        name = data.get("name", "")
        self.target_obj = None
        try:
            self.target_obj = limits.add_topic_limit(
                self.campaign, self.request.user, name, level
            )
        except ValidationError as error:
            widget.errors["limit_topic"] = (_message(error), name)
            return
        widget.focus_id = "add-limit"
        widget.forget()

    def respond(self, widget):
        if self.target_obj is None:
            return self.render_parts(widget, "_add_limit.html")
        return self.render_parts(
            widget, "_add_limit.html", self.mark_parts(widget, self.target_obj)
        )
