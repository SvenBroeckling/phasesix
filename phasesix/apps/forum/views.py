from django.contrib import messages
from django.http import (
    Http404,
    HttpResponseForbidden,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import DetailView
from django.views.generic.edit import FormMixin

from .forms import NewPostForm, NewThreadForm
from .models import Board, Post, Thread


class BoardDetailView(FormMixin, DetailView):
    model = Board
    form_class = NewThreadForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["boards"] = Board.objects.order_by("is_staff_only", "name")
        if self.request.user.is_authenticated:
            context["is_subscribed"] = self.object.boardsubscription_set.filter(
                user=self.request.user
            ).exists()
        return context

    def get(self, request, *args, **kwargs):
        obj = self.get_object()
        if obj.is_staff_only:
            if not request.user.is_authenticated or not request.user.is_staff:
                messages.error(request, _("You have no access to this forum"))
                return HttpResponseRedirect(reverse("index"))
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        obj = self.get_object()
        form = self.get_form()

        if not request.user.is_authenticated:
            return HttpResponseForbidden()
        if obj.is_staff_only and not request.user.is_staff:
            return HttpResponseForbidden()

        if form.is_valid():
            thread = Thread.objects.create(
                board=obj, name=form.cleaned_data["name"], created_by=request.user
            )
            post = thread.post_set.create(
                text=form.cleaned_data["text"], created_by=request.user
            )
            thread.notify_subscribers(post, request=request)
            return HttpResponseRedirect(thread.get_absolute_url())
        else:
            return self.form_invalid(form)


class ThreadDetailView(FormMixin, DetailView):
    model = Thread
    form_class = NewPostForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["boards"] = Board.objects.order_by("is_staff_only", "name")
        if self.request.user.is_authenticated:
            context["is_subscribed"] = self.object.threadsubscription_set.filter(
                user=self.request.user
            ).exists()
            context["is_subscribed_to_board"] = (
                self.object.board.boardsubscription_set.filter(
                    user=self.request.user
                ).exists()
            )
        return context

    def get(self, request, *args, **kwargs):
        obj = self.get_object()
        if obj.board.is_staff_only:
            if not request.user.is_authenticated or not request.user.is_staff:
                messages.error(request, _("You have no access to this forum"))
                return HttpResponseRedirect(reverse("index"))
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        obj = self.get_object()
        form = self.get_form()

        if not request.user.is_authenticated:
            return HttpResponseForbidden()
        if obj.board.is_staff_only and not request.user.is_staff:
            return HttpResponseForbidden()

        if form.is_valid():
            post = obj.post_set.create(
                text=form.cleaned_data["text"], created_by=request.user
            )
            obj.notify_subscribers(post, request=request)
            return HttpResponseRedirect(obj.get_absolute_url())
        else:
            return self.form_invalid(form)


class XhrImageUploadView(View):
    def post(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return HttpResponseForbidden()

        image = request.FILES.get("image")
        if image:
            image = request.user.forumimage_set.create(image=image)
            title = _("Image")
            markdown_url = f"![{title}]({image.image.url})"
            return JsonResponse({"status": "ok", "markdown_link": markdown_url})
        else:
            return JsonResponse({"status": "error"})


class RawPostTextView(DetailView):
    model = Post

    def get(self, request, *args, **kwargs):
        obj = self.get_object()
        if obj.thread.board.is_staff_only:
            if not request.user.is_authenticated or not request.user.is_staff:
                messages.error(request, _("You have no access to this forum"))
                return HttpResponseRedirect(reverse("index"))
        text = "\n".join([f"> {line}" for line in obj.text.splitlines()])
        return JsonResponse(
            {"text": f"{text}\n\n"},
        )


class SubscribeView(View):
    """Turns the user's subscription to a thread or a board on or off.

    Only for users who may read it: subscribing to a staff-only board or one of
    its threads needs staff rights, or the notification emails would hand its
    posts to everyone. Unsubscribing is always allowed.
    """

    models = {"thread": Thread, "board": Board}

    def post(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return HttpResponseForbidden()
        model = self.models.get(kwargs["mode"])
        if model is None:
            raise Http404
        try:
            pk = int(request.POST.get("object", ""))
        except ValueError:
            raise Http404 from None
        obj = get_object_or_404(model, pk=pk)
        if model is Thread:
            board = obj.board
            subscriptions = request.user.threadsubscription_set
            lookup = {"thread": obj}
        else:
            board = obj
            subscriptions = request.user.boardsubscription_set
            lookup = {"board": obj}

        if request.POST.get("value", "") == "true":
            if board.is_staff_only and not request.user.is_staff:
                return HttpResponseForbidden()
            # Older subscriptions may be duplicated, so no get_or_create().
            if not subscriptions.filter(**lookup).exists():
                subscriptions.create(**lookup)
        else:
            subscriptions.filter(**lookup).delete()

        return JsonResponse({"status": "ok"})
