import re
import secrets

import reversion
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Case, F, Q, Value, When
from django.db.models.functions import Coalesce, Lower, NullIf
from django.http import (
    Http404,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, render
from django.urls import reverse_lazy
from django.utils.translation import get_language, ngettext
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import (
    CreateView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
)
from django_htmx.http import HttpResponseClientRedirect
from transmeta import fallback_language, get_real_fieldname_in_each_language

from apps.characters.models import Character
from apps.content_warnings.lists import plot_warnings_prefetch
from apps.plots.chronicle import (
    chronicle_context,
    ranked_chronicles,
    world_chronicles,
)
from apps.worlds import kickoff, master
from apps.worlds.forms import (
    CreateWorldForm,
    OwnWorldForm,
    WikiPageForm,
    WikiPageTextForm,
)
from apps.worlds.models import WikiPage, World
from apps.worlds.opengraph import wiki_page_opengraph, world_opengraph
from apps.worlds.persons import listed_persons, person_values


class WorldListView(ListView):
    """The showcase worlds and, on the PhaseSix brand, the worlds users published."""

    model = World
    template_name = "worlds/world_list.html"

    def get_queryset(self):
        return World.objects.showcase()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["community_worlds"] = (
            World.objects.community()
            .exclude(slug=None)
            .select_related("created_by__profile")
            .for_cards(self.request.user)
            .order_by("-modified_at")
            if self.request.world is None
            else World.objects.none()
        )
        return context


class CreateWorldView(LoginRequiredMixin, FormView):
    """A new, private world of the user (modal form); its page then offers the
    kickoff wizard. Success opens it by ``HX-Redirect``."""

    template_name = "worlds/modals/create_world.html"
    form_class = CreateWorldForm

    def form_valid(self, form):
        world = World.objects.create_own(form.cleaned_data["name"], self.request.user)
        url = world.get_absolute_url()
        if self.request.htmx:
            return HttpResponseClientRedirect(url)
        return HttpResponseRedirect(url)


def world_kickoff_context(world, form=None, step=1):
    return {
        "kickoff_form": form or kickoff.WorldKickoffForm(initial={"name": world.name}),
        "kickoff_steps": kickoff.STEPS,
        "kickoff_step": step,
        "kickoff_last_step": kickoff.STEPS[-1][0],
    }


class WorldKickoffView(View):
    """The kickoff wizard's answers become the description and the first pages."""

    def post(self, request, slug):
        world = get_object_or_404(World.objects.visible_to(request.user), slug=slug)
        if not world.may_edit(request.user):
            raise PermissionDenied
        if not world.needs_kickoff:
            return HttpResponse(status=409)
        form = kickoff.WorldKickoffForm(request.POST)
        if not form.is_valid():
            context = {"world": world} | world_kickoff_context(
                world, form, form.first_error_step()
            )
            return render(request, "worlds/kickoff/_form.html", context)
        kickoff.kick_off_world(world, form, request.user, get_language()[:2])
        url = world.get_absolute_url()
        if request.htmx:
            return HttpResponseClientRedirect(url)
        return HttpResponseRedirect(url)


class WorldJoinView(LoginRequiredMixin, TemplateView):
    """The invite link: a confirmation page, joining on POST."""

    template_name = "worlds/join.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.world = get_object_or_404(
            World.objects.filter(is_core=False, is_active=True), slug=kwargs["slug"]
        )
        token = self.world.invite_token
        if not token or not secrets.compare_digest(token, kwargs["token"]):
            raise Http404
        if self.world.may_edit(request.user):
            return HttpResponseRedirect(self.world.get_absolute_url())
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs) | {"world": self.world}

    def post(self, request, *args, **kwargs):
        self.world.members.add(request.user)
        messages.success(
            request, _("You are now an author of %(world)s.") % {"world": self.world}
        )
        return HttpResponseRedirect(self.world.get_absolute_url())


class WorldMemberMixin:
    def dispatch(self, request, *args, **kwargs):
        self.world = get_object_or_404(
            World.objects.visible_to(request.user), slug=kwargs["slug"]
        )
        return super().dispatch(request, *args, **kwargs)


class XhrRemoveWorldMemberView(WorldMemberMixin, View):
    """The creator removes a member; a member leaves the world."""

    def post(self, request, *args, **kwargs):
        member = get_object_or_404(
            self.world.members.all(), pk=request.POST.get("user")
        )
        if member == request.user:
            self.world.members.remove(member)
            messages.success(request, _("You left %(world)s.") % {"world": self.world})
            return HttpResponseRedirect(request.user.profile.get_absolute_url())
        if not self.world.may_manage(request.user):
            raise PermissionDenied
        self.world.members.remove(member)
        messages.success(
            request,
            _("%(user)s is no longer an author of this world.") % {"user": member},
        )
        return HttpResponseRedirect(self.world.get_absolute_url())


class XhrRenewWorldInviteView(WorldMemberMixin, View):
    """A new invite link; the old one stops working."""

    def post(self, request, *args, **kwargs):
        if not self.world.may_manage(request.user):
            raise PermissionDenied
        self.world.renew_invite_token()
        messages.success(
            request, _("The world has a new invite link; the old one no longer works.")
        )
        return HttpResponseRedirect(self.world.get_absolute_url())


class StaffWorldMixin(WorldMemberMixin):
    """A world the staff user may view, for the staff's world actions."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class XhrPromoteMasterWorldView(StaffWorldMixin, TemplateView):
    """Staff make a user's world a master world (confirmed in a modal): it gets
    a world extension of its own, and its campaigns move onto it."""

    template_name = "worlds/modals/promote_master_world.html"

    def get(self, request, *args, **kwargs):
        if not master.may_promote(self.world):
            raise Http404
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs) | {
            "world": self.world,
            "campaigns": master.campaigns_to_move(self.world).select_related(
                "created_by", "world_extension"
            ),
        }

    def post(self, request, *args, **kwargs):
        if not master.may_promote(self.world):
            raise Http404
        campaigns = master.promote_to_master_world(self.world)
        count = len(campaigns)
        message = ngettext(
            "%(world)s is now a master world; %(count)d campaign moved onto its "
            "world extension.",
            "%(world)s is now a master world; %(count)d campaigns moved onto its "
            "world extension.",
            count,
        )
        messages.success(request, message % {"world": self.world, "count": count})
        return HttpResponseRedirect(self.world.get_absolute_url())


class XhrToggleShowcaseWorldView(StaffWorldMixin, View):
    """Staff list a world among the platform's signature worlds, or no longer."""

    def post(self, request, *args, **kwargs):
        world = self.world
        world.is_showcase = not world.is_showcase
        world.save(update_fields=["is_showcase"])
        if world.is_showcase:
            message = _("%(world)s is now a showcase world.")
        else:
            message = _("%(world)s is no longer a showcase world.")
        messages.success(request, message % {"world": world})
        return HttpResponseRedirect(world.get_absolute_url())


class VisibleMixin:
    """Only worlds, or pages of worlds, the user may view; others are not found."""

    def get_queryset(self):
        return self.model.objects.visible_to(self.request.user)


class WorldDetailView(VisibleMixin, DetailView):
    model = World
    context_object_name = "world"
    template_name = "worlds/world_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["may_edit"] = self.object.may_edit(self.request.user)
        # The cards show their content warnings (content_warning_labels).
        context["chronicles"] = ranked_chronicles(
            world_chronicles(self.object, self.request.user).prefetch_related(
                plot_warnings_prefetch()
            )
        )
        context["chronicles_ordered"] = any(
            plot.play_rank for plot in context["chronicles"]
        )
        context["chronicles_optional"] = any(
            plot.play_optional for plot in context["chronicles"]
        )
        context["opengraph"] = world_opengraph(self.object)
        if context["may_edit"] and self.object.needs_kickoff:
            context.update(world_kickoff_context(self.object))
        return context


class ChronicleDetailView(DetailView):
    """A master plot of the world, told like the library page (``chronicle_context``)."""

    context_object_name = "plot"
    template_name = "worlds/chronicle_detail.html"

    def get_object(self, queryset=None):
        self.world = get_object_or_404(
            World.objects.visible_to(self.request.user), slug=self.kwargs["world_slug"]
        )
        return get_object_or_404(
            world_chronicles(self.world, self.request.user), pk=self.kwargs["pk"]
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["world"] = self.world
        context.update(
            chronicle_context(
                self.object, self.request.user, self.world, self.request.path
            )
        )
        return context


class WikiPageDetailView(VisibleMixin, DetailView):
    model = WikiPage
    template_name = "worlds/wiki_page_detail.html"
    slug_field = "slug"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["may_edit"] = self.object.may_edit(self.request.user)
        # Character cards name a participants-only campaign only to who may view it.
        context["viewable_campaign_ids"] = Character.objects.filter(
            wikipageembedding__wiki_page=self.object
        ).viewable_campaign_ids(self.request.user)
        context["opengraph"] = wiki_page_opengraph(self.object)
        context["person"] = person_values(self.object, self.request.user)
        context["persons"] = persons = listed_persons(self.object, self.request.user)
        # A person below the list's page is on the list already.
        context["subpages"] = subpages = list(
            self.object.wikipage_set.visible_to(self.request.user).exclude(
                pk__in=[person.pk for person in persons]
            )
        )
        for subpage in subpages:
            # One instance for all, as in ``listed_persons``.
            subpage.world = self.object.world
        return context


class WikiPageEditTextView(VisibleMixin, DetailView):
    model = WikiPage
    template_name = "worlds/wiki_page_edit.html"
    slug_field = "slug"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form"] = WikiPageTextForm(instance=self.object)
        context["may_edit"] = self.object.may_edit(self.request.user)
        return context

    def post(self, request, *args, **kwargs):
        obj = self.get_object()
        form = WikiPageTextForm(request.POST, instance=obj)

        if not obj.may_edit(request.user):
            return HttpResponseRedirect(obj.get_absolute_url())

        if form.is_valid():
            with reversion.create_revision():
                form.save()
                reversion.set_user(request.user)
                reversion.set_comment("Edit wiki page text from web interface.")
            return HttpResponseRedirect(obj.get_absolute_url())
        else:
            context = self.get_context_data()
            context["form"] = form
            return self.render_to_response(context)


class XhrCreateWikiPageView(CreateView):
    """A new page of a world, optionally below a page of the same world. Only
    the world's editors open the form; to others the world and the parent page
    are not found, so their names never leave the server."""

    template_name = "worlds/modals/create_wiki_page.html"
    model = WikiPage
    form_class = WikiPageForm

    def dispatch(self, request, *args, **kwargs):
        self.world = get_object_or_404(World, id=kwargs["world_pk"])
        if not self.world.may_edit(request.user):
            raise Http404()
        self.parent = None
        if "parent_pk" in kwargs:
            self.parent = get_object_or_404(
                WikiPage, id=kwargs["parent_pk"], world=self.world
            )
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self):
        return reverse_lazy(
            "worlds:wiki_page",
            kwargs={"world_slug": self.world.slug, "slug": self.object.slug},
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["world"] = self.world
        if self.parent is not None:
            context["parent"] = self.parent
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.created_by = self.request.user
        self.object.world = self.world
        self.object.parent = self.parent
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class XhrSidebarView(VisibleMixin, DetailView):
    model = WikiPage
    slug_field = "slug"
    # The sidebars this view may render; the URL names one of them.
    sidebar_templates = {"images", "links"}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            context["may_edit"] = self.object.may_edit(self.request.user)
        except AttributeError:
            context["may_edit"] = False
        context["linkable_pages"] = WikiPage.objects.visible_to(
            self.request.user
        ).filter(world=self.object.world)
        context["image_copyright_default"] = (
            self.request.user.profile.last_wiki_image_copyright
        )
        context["image_copyright_url_default"] = (
            self.request.user.profile.last_wiki_image_copyright_url
        )
        return context

    def get_template_names(self):
        sidebar_template = self.kwargs["sidebar_template"]
        if sidebar_template not in self.sidebar_templates:
            raise Http404("Invalid sidebar template")
        return [f"worlds/sidebar/{sidebar_template}.html"]


class XhrWorldSortSubPagesSidebarView(XhrSidebarView):
    model = World
    sidebar_templates = {"sort_sub_pages"}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["model"] = "world"
        context["sub_pages"] = WikiPage.objects.visible_to(self.request.user).filter(
            world=self.object, parent=None
        )
        return context


class XhrWikiPageSortSubPagesSidebarView(XhrSidebarView):
    model = WikiPage
    sidebar_templates = {"sort_sub_pages"}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["model"] = "wiki_page"
        context["sub_pages"] = WikiPage.objects.visible_to(self.request.user).filter(
            parent=self.object
        )
        return context


class XhrUpdateItemSortOrderView(View):
    def post(self, request, *args, **kwargs):
        if self.kwargs.get("model") == "world":
            model = World
        else:
            model = WikiPage

        obj = model.objects.get(id=kwargs.get("pk"))

        if not obj.may_edit(request.user):
            return JsonResponse({"status": "forbidden"})

        # Only pages of the world that was checked.
        world = obj if model is World else obj.world
        for pk, order in request.POST.items():
            WikiPage.objects.filter(id=pk, world=world).update(ordering=order)

        return JsonResponse({"status": "ok"})


# A page name is at most 120 characters.
MAX_LINK_QUERY_LENGTH = 120


class XhrSearchLinksView(TemplateView):
    """The links sidebar's page list: the world's pages the user may view whose
    name contains ``q``, all of them without one."""

    template_name = "worlds/sidebar/_search_links.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        query = (self.request.GET.get("q") or "").strip()[:MAX_LINK_QUERY_LENGTH]
        pages = WikiPage.objects.visible_to(self.request.user).filter(
            world__slug=self.kwargs["world_slug"]
        )
        if query:
            pages = pages.filter(
                Q(name_de__icontains=query) | Q(name_en__icontains=query)
            )
        context["query"] = query
        context["pages"] = pages
        return context


class XhrWorldSettingsView(VisibleMixin, DetailView):
    """The authors rename, describe and illustrate a user's world and write its
    image prompt; its creator also sets its visibility and manages its members
    and invite link.

    The name goes to both languages, as an own world has one name; the
    description to the page's language, and to German while that is empty.
    Core worlds are edited in the admin. Making a public world private that
    master plots or other game masters' campaigns use shows them first; the
    form sent again with ``confirm_private`` saves it.
    """

    model = World
    template_name = "worlds/sidebar/world_settings.html"

    def get_object(self, queryset=None):
        world = super().get_object(queryset)
        if world.is_core or not world.may_edit(self.request.user):
            raise PermissionDenied
        return world

    def get_form(self, *args):
        form = OwnWorldForm(
            *args,
            initial={
                "name": self.object.name,
                "description": self.object.description_1,
                "image_prompt": self.object.image_prompt,
                "visibility": self.object.visibility,
            },
        )
        if not self.object.may_manage(self.request.user):
            del form.fields["visibility"]
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        world = self.object
        context.setdefault("form", self.get_form())
        context["may_manage"] = may_manage = world.may_manage(self.request.user)
        context["members"] = world.members.order_by("username")
        context["is_member"] = world.is_member(self.request.user)
        if may_manage:
            context["invite_url"] = self.request.build_absolute_uri(
                world.get_invite_url()
            )
        return context

    def post(self, request, *args, **kwargs):
        self.object = world = self.get_object()
        form = self.get_form(request.POST, request.FILES)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))
        visibility = form.cleaned_data.get("visibility")
        if (
            visibility == World.Visibility.PRIVATE
            and world.visibility == World.Visibility.PUBLIC
            and not request.POST.get("confirm_private")
        ):
            # Asked once: what uses the world loses it for new campaigns.
            dependents = master.world_dependents(world)
            if dependents["master_plots"] or dependents["campaigns"]:
                return self.render_to_response(
                    self.get_context_data(form=form, private_warning=dependents)
                )
        if visibility:
            world.visibility = visibility
        name = form.cleaned_data["name"]
        for lang in ("de", "en"):
            setattr(world, f"name_{lang}", name)
            setattr(world, f"brand_name_{lang}", name)
        description = form.cleaned_data["description"]
        setattr(world, f"description_1_{get_language()}", description)
        if not world.description_1_de:
            world.description_1_de = description
        if form.cleaned_data["image"]:
            world.image = form.cleaned_data["image"]
        world.image_prompt = form.cleaned_data["image_prompt"]
        world.save()
        return HttpResponseRedirect(world.get_absolute_url())


class XhrWikiLinkSuggestionsView(View):
    """Wiki pages of a world for the ``[[`` link suggestions of texts outside
    the wiki, such as character notes, as JSON.

    Only worlds the user may view, and their active pages, as only those are
    linked. Without a query the top-level
    pages; otherwise the pages whose name or short name contains it, those
    starting with it first.
    """

    limit = 8

    def get(self, request, *args, **kwargs):
        world = get_object_or_404(
            World.objects.visible_to(request.user), slug=self.kwargs["world_slug"]
        )
        pages = WikiPage.objects.filter(world=world, is_active=True).select_related(
            "parent"
        )
        query = request.GET.get("q", "").strip()
        if query:
            contains, starts = Q(), Q()
            for field in ("name", "short_name"):
                for name in get_real_fieldname_in_each_language(field):
                    contains |= Q(**{f"{name}__icontains": query})
                    starts |= Q(**{f"{name}__istartswith": query})
            name = Coalesce(
                NullIf(F(f"name_{get_language()}"), Value("")),
                F(f"name_{fallback_language()}"),
            )
            pages = pages.filter(contains).order_by(
                Case(When(starts, then=0), default=1), Lower(name)
            )
        else:
            pages = pages.get_top_level().order_by("ordering", "pk")
        return JsonResponse(
            {
                "pages": [
                    {
                        "slug": page.slug,
                        "name": page.name,
                        "label": page.get_wiki_link_text(),
                        "parent": parent.name if (parent := page.active_parent) else "",
                    }
                    for page in pages[: self.limit]
                ]
            }
        )


class XhrUploadImageView(View):
    def post(self, request, *args, **kwargs):
        wiki_page = get_object_or_404(
            WikiPage.objects.visible_to(request.user), slug=self.kwargs["slug"]
        )
        if not wiki_page.may_edit(request.user):
            raise PermissionDenied()

        kind = self.kwargs["kind"]
        if kind == "backdrop_image" and request.POST.get("clear"):
            wiki_page.backdrop_image = None
            wiki_page.backdrop_copyright = None
            wiki_page.backdrop_copyright_url = None
            wiki_page.backdrop_image_focal_x = 50
            wiki_page.backdrop_image_focal_y = 50
            wiki_page.save()
            return HttpResponseRedirect(wiki_page.get_absolute_url())

        upload = request.FILES.get("file")
        if not upload:
            return self.without_file(request, wiki_page)
        if kind == "backdrop_image":
            wiki_page.backdrop_copyright = request.POST.get("copyright")
            wiki_page.backdrop_copyright_url = request.POST.get("copyright-url")
            wiki_page.backdrop_image_focal_x = 50
            wiki_page.backdrop_image_focal_y = 50
            wiki_page.backdrop_image.save(upload.name, upload)
        elif kind == "additional_image":
            wiki_page.wikipageimage_set.create(
                image=upload,
                created_by=request.user,
                image_copyright=request.POST.get("copyright"),
                image_copyright_url=request.POST.get("copyright-url"),
                caption=request.POST.get("caption"),
            )
        else:
            wiki_page.image_copyright = request.POST.get("copyright")
            wiki_page.image_copyright_url = request.POST.get("copyright-url")
            wiki_page.save()
            wiki_page.image.save(upload.name, upload)
        request.user.profile.last_wiki_image_copyright = request.POST.get("copyright")
        request.user.profile.last_wiki_image_copyright_url = request.POST.get(
            "copyright-url"
        )
        request.user.profile.save()
        return HttpResponseRedirect(wiki_page.get_absolute_url())

    def without_file(self, request, wiki_page):
        """The images sidebar again (400), saying a file is missing; nothing is saved.

        The fetch form puts any answer that is no redirect into the sidebar.
        """
        profile = request.user.profile
        return render(
            request,
            "worlds/sidebar/images.html",
            {
                "object": wiki_page,
                "may_edit": True,
                "image_copyright_default": profile.last_wiki_image_copyright,
                "image_copyright_url_default": profile.last_wiki_image_copyright_url,
                "error_message": _("Choose an image file to upload."),
            },
            status=400,
        )


class XhrAutoTagView(View):
    def post(self, request, *args, **kwargs):
        wiki_page = get_object_or_404(
            WikiPage.objects.visible_to(request.user), id=kwargs["pk"]
        )

        def _tag_text(text: str, lang: str):
            result = []
            for word in text.split(" "):
                if word.startswith("[[") or word.startswith("{{"):
                    result.append(word)
                    continue
                try:
                    q = re.search(
                        r"([^a-zA-ZäöüÄÖÜ\-]*)([a-zA-ZäöüÄÖÜ\-]+)(.*)", word, re.DOTALL
                    )
                    if q is not None:
                        kwargs = {
                            f"short_name_{lang}__iexact": q.group(2),
                            "world": wiki_page.world,
                            # Only these get linked.
                            "is_active": True,
                        }
                        wp = WikiPage.objects.exclude(id=wiki_page.id).get(**kwargs)
                        name = getattr(wp, f"short_name_{lang}")
                        result.append(f"{q.group(1)}[[{wp.slug}|{name}]]{q.group(3)}")
                    else:
                        result.append(word)
                except WikiPage.DoesNotExist:
                    result.append(word)
            return " ".join(result)

        return JsonResponse(
            {
                "status": "ok",
                "text_de": _tag_text(request.POST["text_de"], "de"),
                "text_en": _tag_text(request.POST["text_en"], "en"),
            }
        )
