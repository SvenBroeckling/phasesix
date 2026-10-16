"""The admin's import page for table props: paste links, search, upload.

It is the "Import" button on the TableProp change list (an unfold list
action). One page holds three ways in:

- **Links**: one URL or many (one per line), each recognised by its site and
  imported in one go, with a result line per link.
- **Search**: Poly Pizza (with an API key) and Poly Haven, as a thumbnail
  grid with licence and author; one click imports a result, results with a
  licence we don't allow are greyed out with the reason.
- **Upload**: drag a .glb in (Kenney, Quaternius, own work) with its licence.

The worlds of the last import are remembered per admin (session).
"""

from django import forms
from django.contrib import messages
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.rules.models import Extension
from apps.table import importmap
from apps.table.models import TableProp
from apps.table.prop_import import importer
from apps.table.prop_import.sources import SEARCHABLE

SESSION_EXTENSIONS = "table_prop_import_extensions"
MAX_LINKS = 50
LICENSE_CHOICES = [
    (code, label)
    for code, label in TableProp.LICENSE_CHOICES
    if code in TableProp.LICENSE_URLS
]


def extension_field():
    return forms.ModelMultipleChoiceField(
        label=_("Worlds and extensions"),
        queryset=Extension.objects.order_by("type", "name_de"),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text=_("Where the props are offered. Preselected: your last import."),
    )


class LinksForm(forms.Form):
    links = forms.CharField(
        label=_("Links"),
        widget=forms.Textarea(
            attrs={
                "rows": 5,
                "placeholder": "https://poly.pizza/m/…\nhttps://polyhaven.com/a/…\n"
                "https://sketchfab.com/3d-models/…\nhttps://example.org/model.glb",
            }
        ),
        help_text=_(
            "One per line: Poly Pizza, Poly Haven, Sketchfab or a link to a .glb."
        ),
    )
    license = forms.ChoiceField(
        label=_("License of direct .glb links"),
        choices=[("", "–")] + LICENSE_CHOICES,
        required=False,
        help_text=_("The sites tell their license themselves."),
    )
    extensions = extension_field()

    def clean_links(self):
        links = [
            line.strip()
            for line in self.cleaned_data["links"].splitlines()
            if line.strip()
        ]
        if len(links) > MAX_LINKS:
            raise forms.ValidationError(
                _("At most %(count)d links at once.") % {"count": MAX_LINKS}
            )
        return "\n".join(links)


class PickForm(forms.Form):
    """One click on a search result."""

    link = forms.URLField(max_length=500)


class UploadForm(forms.Form):
    file = forms.FileField(
        label=_(".glb file"),
        widget=forms.ClearableFileInput(attrs={"accept": ".glb,model/gltf-binary"}),
    )
    name = forms.CharField(
        label=_("Name"),
        max_length=80,
        required=False,
        help_text=_("Empty: from the file name."),
    )
    license = forms.ChoiceField(
        label=_("License"),
        choices=[(TableProp.LICENSE_OWN, TableProp.LICENSE_CHOICES[0][1])]
        + LICENSE_CHOICES,
    )
    author = forms.CharField(label=_("Author"), max_length=120, required=False)
    author_url = forms.URLField(label=_("Author link"), max_length=500, required=False)
    source_url = forms.URLField(
        label=_("Source link"),
        max_length=500,
        required=False,
        help_text=_("Where the pack comes from, e.g. its page on kenney.nl."),
    )
    extensions = extension_field()

    def clean(self):
        data = super().clean()
        if data.get("license") not in (
            None,
            TableProp.LICENSE_OWN,
            TableProp.LICENSE_CC0,
        ) and not data.get("author"):
            self.add_error("author", _("CC-BY licenses need the author."))
        return data


class SearchForm(forms.Form):
    site = forms.ChoiceField(label=_("Site"), required=False)
    q = forms.CharField(label=_("Search"), max_length=100, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["site"].choices = [
            (site.key, site.label) for site in SEARCHABLE if site.available()
        ]


def remembered_extensions(request):
    ids = request.session.get(SESSION_EXTENSIONS)
    if ids is None:
        return list(Extension.objects.filter(type="w"))
    return list(Extension.objects.filter(pk__in=ids))


def remember_extensions(request, extensions):
    request.session[SESSION_EXTENSIONS] = [extension.pk for extension in extensions]


def import_page(model_admin, request):
    initial_extensions = remembered_extensions(request)
    links_form = LinksForm(initial={"extensions": initial_extensions})
    upload_form = UploadForm(
        initial={"extensions": initial_extensions, "license": TableProp.LICENSE_CC0}
    )
    search_form = SearchForm(request.GET or None)
    results = []

    if request.method == "POST":
        what = request.POST.get("what")
        if what == "links":
            links_form = LinksForm(request.POST)
            if links_form.is_valid():
                extensions = (
                    list(links_form.cleaned_data["extensions"]) or initial_extensions
                )
                remember_extensions(request, extensions)
                results = importer.import_links(
                    links_form.cleaned_data["links"],
                    extensions=extensions,
                    license=links_form.cleaned_data["license"] or None,
                )
        elif what == "pick":
            form = PickForm(request.POST)
            if form.is_valid():
                results = [
                    importer.import_link(
                        form.cleaned_data["link"], extensions=initial_extensions
                    )
                ]
        elif what == "upload":
            upload_form = UploadForm(request.POST, request.FILES)
            if upload_form.is_valid():
                data = upload_form.cleaned_data
                extensions = list(data["extensions"]) or initial_extensions
                remember_extensions(request, extensions)
                results = [
                    importer.import_upload(
                        data["file"],
                        data["name"],
                        data["license"],
                        author=data["author"],
                        author_url=data["author_url"],
                        source_url=data["source_url"],
                        extensions=extensions,
                    )
                ]
        report(request, results)
        # Only one result: straight to the new prop, to look at and activate it.
        if len(results) == 1 and results[0].ok and what != "pick":
            return redirect(
                reverse("admin:table_tableprop_change", args=[results[0].prop.pk])
            )

    search_results, search_error = [], ""
    if (
        search_form.is_bound
        and search_form.is_valid()
        and search_form.cleaned_data["q"]
    ):
        search_results, search_error = importer.search(
            search_form.cleaned_data["site"], search_form.cleaned_data["q"]
        )
    imported = set(
        TableProp.objects.filter(
            source_url__in=[r.source_url for r in search_results]
        ).values_list("source_url", flat=True)
    )
    context = {
        **model_admin.admin_site.each_context(request),
        "opts": model_admin.model._meta,
        "title": _("Import table props"),
        "links_form": links_form,
        "upload_form": upload_form,
        "search_form": search_form,
        "search_results": search_results,
        "search_error": search_error,
        "imported": imported,
        "results": results,
        "searchable": [site for site in SEARCHABLE if site.available()],
        "missing_keys": [site.label for site in SEARCHABLE if not site.available()],
        "stylesheet": importmap.asset_url("table/admin/prop-admin.css"),
        "script": importmap.asset_url("table/admin/prop-import.js"),
        "changelist_url": reverse("admin:table_tableprop_changelist"),
    }
    return TemplateResponse(request, "admin/table/tableprop/import.html", context)


def report(request, results):
    ok = [result for result in results if result.ok]
    failed = [result for result in results if not result.ok]
    created = sum(result.created for result in ok)
    if created:
        messages.success(
            request,
            _(
                "%(count)d new props imported; they stay inactive until you activate them."
            )
            % {"count": created},
        )
    if len(ok) > created:
        messages.success(
            request,
            _("%(count)d props updated from their source (your edits were kept).")
            % {"count": len(ok) - created},
        )
    for result in failed:
        messages.error(request, f"{result.link}: {result.error}")
