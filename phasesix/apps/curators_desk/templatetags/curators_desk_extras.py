from django.db.models import QuerySet
from django.template import Library
from django.urls import reverse

register = Library()


@register.filter
def model_name(value: QuerySet):
    return value.model.__name__


@register.simple_tag
def admin_url_for_qs_model(value: QuerySet, pk: int):
    pattern = (
        f"admin:{value.model._meta.app_label}_{value.model.__name__.lower()}_change"
    )
    return reverse(pattern, args=[pk])
