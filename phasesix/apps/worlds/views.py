import re

import reversion
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Case, F, Q, Value, When
from django.db.models.functions import Coalesce, Lower, NullIf
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse_lazy
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, TemplateView
from transmeta import fallback_language, get_real_fieldname_in_each_language

from apps.characters.models import Character
from apps.plots.chronicle import Chronicle, world_chronicles
from apps.worlds.forms import OwnWorldForm, WikiPageForm, WikiPageTextForm
from apps.worlds.models import WikiPage, World
from apps.worlds.wiki_links import WikiLinks


class WorldListView(ListView):
    model = World
    template_name = "worlds/world_list.html"

    def get_queryset(self):
        return World.objects.core()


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
        context["chronicles"] = world_chronicles(self.object, self.request.user)
        return context


class ChronicleDetailView(DetailView):
    """A master plot of the world, told safe for players (see ``Chronicle``)."""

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
        context["chronicle"] = Chronicle(self.object)
        context["wiki_links"] = WikiLinks(self.world)
        context["may_edit_plot"] = self.object.may_edit(self.request.user)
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
    template_name = "worlds/modals/create_wiki_page.html"
    model = WikiPage
    form_class = WikiPageForm

    def get_success_url(self):
        world = get_object_or_404(World, id=self.kwargs["world_pk"])
        return reverse_lazy(
            "worlds:wiki_page",
            kwargs={"world_slug": world.slug, "slug": self.object.slug},
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["world"] = get_object_or_404(World, id=self.kwargs["world_pk"])
        if "parent_pk" in self.kwargs:
            context["parent"] = get_object_or_404(WikiPage, id=self.kwargs["parent_pk"])
        return context

    def form_valid(self, form):
        world = get_object_or_404(World, id=self.kwargs["world_pk"])
        if not world.may_edit(self.request.user):
            messages.error(
                self.request, _("You do not have permission to edit this world.")
            )
            return HttpResponseRedirect(world.get_absolute_url())

        parent = None
        if "parent_pk" in self.kwargs:
            parent = get_object_or_404(WikiPage, id=self.kwargs["parent_pk"])

        self.object = form.save(commit=False)
        self.object.created_by = self.request.user
        self.object.world = world
        self.object.parent = parent
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class XhrSidebarView(VisibleMixin, DetailView):
    model = WikiPage
    slug_field = "slug"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            context["may_edit"] = self.object.may_edit(self.request.user)
        except AttributeError:
            context["may_edit"] = False
        context["image_copyright_default"] = (
            self.request.user.profile.last_wiki_image_copyright
        )
        context["image_copyright_url_default"] = (
            self.request.user.profile.last_wiki_image_copyright_url
        )
        return context

    def get_template_names(self):
        return ["worlds/sidebar/" + self.kwargs["sidebar_template"] + ".html"]


class XhrWorldSortSubPagesSidebarView(XhrSidebarView):
    model = World

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["model"] = "world"
        context["sub_pages"] = WikiPage.objects.filter(world=self.object, parent=None)
        return context


class XhrWikiPageSortSubPagesSidebarView(XhrSidebarView):
    model = WikiPage

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["model"] = "wiki_page"
        context["sub_pages"] = WikiPage.objects.filter(parent=self.object)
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


class XhrSearchLinksView(TemplateView):
    template_name = "worlds/sidebar/_search_links.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["query"] = self.request.GET.get("q")
        context["pages"] = (
            WikiPage.objects.visible_to(self.request.user)
            .filter(world__slug=self.kwargs["world_slug"])
            .filter(
                Q(name_de__icontains=context["query"])
                | Q(name_en__icontains=context["query"])
            )
        )
        return context


class XhrWorldSettingsView(VisibleMixin, DetailView):
    """The game master renames, describes and illustrates their own world.

    The name goes to both languages, as an own world has one name; the
    description to the page's language, and to German while that is empty.
    Core worlds are edited in the admin.
    """

    model = World
    template_name = "worlds/sidebar/world_settings.html"

    def get_object(self, queryset=None):
        world = super().get_object(queryset)
        if world.is_core or not world.may_edit(self.request.user):
            raise PermissionDenied
        return world

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault(
            "form",
            OwnWorldForm(
                initial={
                    "name": self.object.name,
                    "description": self.object.description_1,
                }
            ),
        )
        return context

    def post(self, request, *args, **kwargs):
        self.object = world = self.get_object()
        form = OwnWorldForm(request.POST, request.FILES)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))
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
                        "parent": page.parent.name if page.parent else "",
                    }
                    for page in pages[: self.limit]
                ]
            }
        )


class XhrUploadImageView(View):
    def post(self, request, *args, **kwargs):
        wiki_page = get_object_or_404(WikiPage, slug=self.kwargs["slug"])
        if not wiki_page.may_edit(request.user):
            raise PermissionDenied()

        if self.kwargs["kind"] == "additional_image":
            wiki_page.wikipageimage_set.create(
                image=request.FILES.get("file"),
                created_by=request.user,
                image_copyright=request.POST.get("copyright"),
                image_copyright_url=request.POST.get("copyright-url"),
                caption=request.POST.get("caption"),
            )
        else:
            wiki_page.image_copyright = request.POST.get("copyright")
            wiki_page.image_copyright_url = request.POST.get("copyright-url")
            wiki_page.save()
            wiki_page.image.save(
                request.FILES.get("file").name, request.FILES.get("file")
            )
        request.user.profile.last_wiki_image_copyright = request.POST.get("copyright")
        request.user.profile.last_wiki_image_copyright_url = request.POST.get(
            "copyright-url"
        )
        request.user.profile.save()
        return HttpResponseRedirect(wiki_page.get_absolute_url())


class XhrAdditionalImagesView(TemplateView):
    template_name = "worlds/sidebar/_additional_images.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["object"] = get_object_or_404(
            WikiPage.objects.visible_to(self.request.user), slug=self.kwargs["slug"]
        )
        return context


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
