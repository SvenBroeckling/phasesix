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


class ShortShortDescriptionListFilter(ShortValueListFilter):
    title = _("Short or no short description")
    parameter_name = "short_short_description"
    field_name = "short_description"


class ShortRulesListFilter(ShortValueListFilter):
    title = _("Short or no description")
    parameter_name = "short_rules"
    field_name = "rules"
