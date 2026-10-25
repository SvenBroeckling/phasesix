from functools import reduce
from operator import or_

from django import apps
from django.db import models
from django.db.models import Case, Count, F, Q, Value, When
from django.db.models.functions import Coalesce, Length
from django.db.models.lookups import LessThan

from apps.homebrew.models import HomebrewModel

# Translation statuses of one translated field; an empty status means nothing to do.
MISSING_DE = "missing_de"
MISSING_EN = "missing_en"
SHORT_EN = "short_en"
TRANSLATION_ISSUES = (MISSING_DE, MISSING_EN, SHORT_EN)

# An English text shorter than this share of the German one is probably incomplete.
SHORT_EN_PERCENT = 50


def get_all_models():
    return apps.apps.get_models()


def get_homebrew_models():
    return [model for model in get_all_models() if HomebrewModel in model.__mro__]


def get_models_with_translations():
    """Models with at least one field translated by transmeta."""
    return [
        model
        for model in get_all_models()
        if getattr(model._meta, "translatable_fields", None)
    ]


def get_homebrew_model(model_name):
    for model in get_homebrew_models():
        if model.__name__ == model_name:
            return model
    return None


def _length_name(field, language):
    return f"translation_{field}_{language}_length"


def _status_name(field):
    return f"translation_{field}_status"


def translation_field_label(model, field):
    """The field's verbose name without the language suffix transmeta adds."""
    verbose_name = model._meta.get_field(f"{field}_de").verbose_name
    return getattr(verbose_name, "proxy", verbose_name)


def with_translation_status(queryset):
    """
    Annotate the German and English text length and a status for every translated field:
    a text in one language only is missing in the other, and an English text shorter than
    SHORT_EN_PERCENT of the German one is suspiciously short. Empty in both languages is fine.
    Files are only checked for presence.
    """
    model = queryset.model
    lengths, statuses = {}, {}
    for field in model._meta.translatable_fields:
        de, en = _length_name(field, "de"), _length_name(field, "en")
        lengths[de] = Coalesce(Length(f"{field}_de"), 0)
        lengths[en] = Coalesce(Length(f"{field}_en"), 0)
        whens = [
            When(Q(**{f"{de}__gt": 0, en: 0}), then=Value(MISSING_EN)),
            When(Q(**{de: 0, f"{en}__gt": 0}), then=Value(MISSING_DE)),
        ]
        if not isinstance(model._meta.get_field(f"{field}_de"), models.FileField):
            whens.append(
                When(
                    LessThan(F(en) * 100, F(de) * SHORT_EN_PERCENT),
                    then=Value(SHORT_EN),
                )
            )
        statuses[_status_name(field)] = Case(
            *whens, default=Value(""), output_field=models.CharField()
        )
    return queryset.annotate(**lengths).annotate(**statuses)


def open_translations_q(model):
    """Matches objects of a with_translation_status() queryset with any issue."""
    return reduce(
        or_,
        (
            Q(**{f"{_status_name(field)}__in": TRANSLATION_ISSUES})
            for field in model._meta.translatable_fields
        ),
    )


def translation_counts(model):
    """The number of objects and of objects with translation issues, in one query."""
    return with_translation_status(model.objects.all()).aggregate(
        total=Count("pk"), open=Count("pk", filter=open_translations_q(model))
    )


def translation_issues(obj):
    """The issues of an object from a with_translation_status() queryset."""
    issues = []
    for field in obj._meta.translatable_fields:
        status = getattr(obj, _status_name(field))
        if not status:
            continue
        issue = {"field": translation_field_label(type(obj), field), "status": status}
        if status == SHORT_EN:
            issue["percent"] = round(
                getattr(obj, _length_name(field, "en"))
                * 100
                / getattr(obj, _length_name(field, "de"))
            )
        issues.append(issue)
    return issues
