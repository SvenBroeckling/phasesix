"""Homebrew made canon content in place, as a curator's accept does.

``promote`` keeps each object's pk, slug, campaign and author, so whatever
links it keeps working: it only stops being homebrew and joins the extensions
it is canon content of now. Empty English texts are filled by AI beforehand
(``english_translations``), in one call and outside any transaction.
"""

import logging
from dataclasses import dataclass, field

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.curators_desk.ai import translate_to_english
from apps.homebrew.models import has_lore
from apps.portal.models import user_may_use_ai

logger = logging.getLogger(__name__)

#: Child rows with texts of their own, translated with their object.
CHILD_ROWS = {"rules.foe": ("foeaction_set", "foefeature_set")}

#: Seconds the batched translation may take; the client's default is ten minutes.
TRANSLATION_TIMEOUT = 120


@dataclass
class Translations:
    """English texts for empty English fields, keyed ``"<label>:<pk>:<field>"``."""

    #: Every key that needs English -> the promoted object it belongs to.
    owners: dict = field(default_factory=dict)
    #: The English texts the AI returned, by key.
    texts: dict = field(default_factory=dict)
    #: Why nothing was translated, for the game master.
    reason: str = ""


@dataclass
class CanonReport:
    promoted: list
    #: How many English texts were filled.
    translated: int = 0
    #: Promoted objects with an English text still missing, theirs or a child row's.
    untranslated: list = field(default_factory=list)
    reason: str = ""


def _rows(obj):
    """The object and its child rows with texts (``CHILD_ROWS``)."""
    yield obj
    for accessor in CHILD_ROWS.get(obj._meta.label_lower, ()):
        yield from getattr(obj, accessor).all()


def _missing_fields(row):
    """The translated text fields of ``row`` with German but no English."""
    for name in getattr(row._meta, "translatable_fields", ()):
        english = row._meta.get_field(f"{name}_en")
        if not isinstance(english, (models.CharField, models.TextField)):
            continue
        german = getattr(row, f"{name}_de") or ""
        if german.strip() and not (getattr(row, f"{name}_en") or "").strip():
            yield name


def missing_english(objects):
    """``{key: (object, German)}`` for every empty English text of the objects."""
    missing = {}
    for obj in objects:
        for row in _rows(obj):
            for name in _missing_fields(row):
                key = f"{row._meta.label_lower}:{row.pk}:{name}"
                missing[key] = (obj, getattr(row, f"{name}_de"))
    return missing


def english_translations(objects, user):
    """Ask the AI once for every empty English text of ``objects``.

    Only for a user who may use AI. Call it outside transactions: it waits for
    the network. A failure is logged and leaves the texts empty; it never
    raises.
    """
    missing = missing_english(objects)
    translations = Translations(
        owners={key: obj for key, (obj, _de) in missing.items()}
    )
    if not missing:
        return translations
    if not user_may_use_ai(user):
        translations.reason = _("AI translation is not enabled for your account.")
        return translations
    payload = {key: german for key, (_obj, german) in missing.items()}
    try:
        answer = translate_to_english(payload, timeout=TRANSLATION_TIMEOUT)
        if not isinstance(answer, dict):
            raise ValueError("The translation is not an object")
    except Exception:
        logger.exception("Translating homebrew made canon failed keys=%s", len(payload))
        translations.reason = _("The AI translation failed.")
        return translations
    translations.texts = {
        key: text.strip()
        for key, text in answer.items()
        if key in payload and isinstance(text, str) and text.strip()
    }
    return translations


def _fill_english(key, text):
    """Write one English text, unless someone filled it meanwhile; whether it was."""
    label, pk, name = key.split(":")
    model = apps.get_model(label)
    english = f"{name}_en"
    max_length = model._meta.get_field(english).max_length
    empty = Q(**{english: ""}) | Q(**{f"{english}__isnull": True})
    return bool(
        model.objects.filter(empty, pk=pk).update(
            **{english: text[:max_length] if max_length else text}
        )
    )


def _has_extensions(obj):
    return any(m2m.name == "extensions" for m2m in obj._meta.many_to_many)


def check_variant_lineages(objects):
    """Refuse (``ValidationError``) to make a lineage's variant canon while the
    lineage stays homebrew: copies of the lineage would lose the variant.
    Fine if the lineage is among ``objects`` too."""
    objects = list(objects)
    errors = []
    for obj in objects:
        lineage = getattr(obj, "variant_of", None)
        if lineage is not None and lineage.is_homebrew and lineage not in objects:
            errors.append(
                _(
                    "“%(variant)s” is a variant of the lineage “%(lineage)s”, which "
                    "is still homebrew. Make the lineage canon first."
                )
                % {"variant": obj, "lineage": lineage}
            )
    if errors:
        raise ValidationError(errors)


def promote(objects, *, extensions, user, translations=None):
    """Make ``objects`` canon content of ``extensions`` in place.

    Each object stops being homebrew (and kept homebrew) and plot lore, and
    gains the extensions, keeping the ones it has. ``translations`` come
    from ``english_translations``; without them it asks for them first, so
    call it outside a transaction then. Returns a ``CanonReport``. Raises a
    ``ValidationError`` for a variant without its lineage
    (``check_variant_lineages``).
    """
    objects = list(objects)
    check_variant_lineages(objects)
    if translations is None:
        translations = english_translations(objects, user)
    extensions = list(extensions)
    with transaction.atomic():
        for obj in objects:
            obj.is_homebrew = False
            obj.keep_as_homebrew = False
            update_fields = ["is_homebrew", "keep_as_homebrew"]
            if has_lore(type(obj)):
                obj.homebrew_plot = None
                update_fields.append("homebrew_plot")
            obj.save(update_fields=update_fields)
            if extensions and _has_extensions(obj):
                obj.extensions.add(*extensions)
        filled = {
            key for key, text in translations.texts.items() if _fill_english(key, text)
        }
    untranslated = []
    for key, obj in translations.owners.items():
        if key not in filled and obj not in untranslated:
            untranslated.append(obj)
    return CanonReport(
        promoted=objects,
        translated=len(filled),
        untranslated=untranslated,
        reason=translations.reason,
    )
