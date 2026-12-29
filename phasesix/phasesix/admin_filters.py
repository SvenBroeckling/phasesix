"""Admin list filters shared by the content apps."""

from django.contrib import admin
from django.db.models import Q, Value
from django.db.models.functions import Coalesce, Length
from django.utils.translation import gettext_lazy as _


class ShortValueListFilter(admin.SimpleListFilter):
    title = _("Short or no value")
    parameter_name = "short_value"
    field_name = "field"

    def lookups(self, request, model_admin):
        return [
            ("yes", _("Yes")),
            ("no", _("No")),
        ]

    def queryset(self, request, queryset):
        qs = queryset.annotate(
            de_length=Coalesce(Length(f"{self.field_name}_de"), Value(0))
        ).annotate(en_length=Coalesce(Length(f"{self.field_name}_en"), Value(0)))
        if self.value() == "yes":
            return qs.filter(Q(de_length__lte=10) | Q(en_length__lte=10))
        if self.value() == "no":
            return qs.filter(Q(de_length__gt=10) & Q(en_length__gt=10))
        return queryset


class ShortDescriptionListFilter(ShortValueListFilter):
    title = _("Short or no description")
    parameter_name = "short_description"
    field_name = "description"


class FoeDescriptionListFilter(ShortValueListFilter):
    """Tells the short descriptions that are missing from those the foe takes
    from its wiki page (``apps.worlds.shown``)."""

    title = _("Short or no short description")
    parameter_name = "short_short_description"
    field_name = "short_description"

    def lookups(self, request, model_admin):
        return [
            *super().lookups(request, model_admin),
            ("inherited", _("Taken from the wiki page")),
        ]

    def queryset(self, request, queryset):
        inherited, missing = Q(), Q()
        for lang in ("de", "en"):
            own, text = f"{self.field_name}_{lang}", f"wiki_page__text_{lang}"
            from_page = Q(
                Q(**{f"{own}__isnull": True}) | Q(**{f"{own}__regex": r"^\s*$"}),
                wiki_page__is_active=True,
                **{f"{text}__regex": r"\S"},
            )
            inherited |= from_page
            missing |= Q(**{f"{lang}_length__lte": 10}) & ~from_page
        if self.value() == "inherited":
            return queryset.filter(inherited)
        short = super().queryset(request, queryset)
        return short.filter(missing) if self.value() == "yes" else short


class ShortRulesListFilter(ShortValueListFilter):
    title = _("Short or no description")
    parameter_name = "short_rules"
    field_name = "rules"
