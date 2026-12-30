"""Approved texts from a file that become the first paragraph of wiki pages.

A foe that shows its wiki page's opening has an empty text of its own. This moves
the texts of several foes at once (``move_texts_to_wiki``): the file says for each
which text is approved and which texts it was approved for, so nothing that somebody
has changed since is overwritten.

``SECTIONS`` names the kinds of objects a file may hold. Everything else here works
for any object that ``ShowsWikiPage``.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

import reversion
from django.conf import settings
from django.utils import translation
from transmeta import get_real_fieldname

from apps.worlds import text_backup
from apps.worlds.shown import (
    NO_VIEWER,
    Reader,
    opening_problem,
    page_opening,
    replace_opening,
    shown_opening,
)
from apps.worlds.wiki_page_links import linked_objects, names_of
from phasesix.transactions import atomic_without_cache

VERSION = 1
#: ``{list in the file: key and kind of its objects}`` (``text_backup.KINDS``).
SECTIONS = {"foes": "foe"}
LANGUAGES = [code for code, _name in settings.LANGUAGES]
TEXTS = {"old_foe": "at the foe", "old_opening": "at the page"}


class Skip(Exception):
    """This object keeps everything as it is; the others go on."""


# The file


def read(path):
    """The entries of the file at ``path``, all checked: ``(kind, entry)`` pairs.
    Raises ``ValueError`` with every problem of the file."""
    with open(path, encoding="utf-8") as file:
        content = json.load(file)
    if not isinstance(content, dict) or content.get("version") != VERSION:
        raise ValueError(f"This is no file of approved texts, version {VERSION}.")
    problems = _keys(content, {"version"}, SECTIONS, "The file")
    entries, seen = [], set()
    for section, kind in SECTIONS.items():
        rows = content.get(section, [])
        if not isinstance(rows, list):
            problems.append(f"{section} is no list.")
            continue
        for number, entry in enumerate(rows, 1):
            where = f"{section}, number {number}"
            if isinstance(entry, dict) and isinstance(entry.get(kind), str):
                where += f" ({entry[kind]})"
            found = _entry_problems(entry, kind, where)
            if not found and (kind, entry[kind]) in seen:
                found = [f"{where}: it is in the file twice."]
            if not found:
                seen.add((kind, entry[kind]))
                entries.append((kind, entry))
            problems += found
    if not entries and not problems:
        problems = ["The file is empty."]
    if problems:
        raise ValueError("\n".join(["The file can't be used:", *problems]))
    return entries


def _keys(value, needed, optional, where):
    """What is wrong with the keys of ``value``."""
    if not isinstance(value, dict):
        return [f"{where} is no object."]
    problems = [f"{where}: {key} is missing." for key in sorted(needed - value.keys())]
    unknown = sorted(value.keys() - needed - set(optional))
    return problems + [f"{where}: {key} is unknown." for key in unknown]


def _entry_problems(entry, kind, where):
    names = [kind, "page", "world"]
    problems = _keys(entry, {*names, *LANGUAGES}, (), where)
    if problems:
        return problems
    for name in names:
        if not isinstance(entry[name], str) or not entry[name].strip():
            problems.append(f"{where}: {name} is no slug.")
    for language in LANGUAGES:
        texts, here = entry[language], f"{where}, {language}"
        found = _keys(texts, {*TEXTS, "new"}, (), here)
        if not found:
            found = [
                f"{here}: {name} is no text."
                for name in TEXTS
                if not isinstance(texts[name], str)
            ]
            new = texts["new"]
            if new is not None:
                problem = (
                    opening_problem(new) if isinstance(new, str) else "it is no text"
                )
                if problem:
                    found.append(f"{here}: new can't be used, {problem}.")
        problems += found
    return problems


# The changes


@dataclass
class Change:
    """What one entry changes, or the reason why it changes nothing."""

    label: str
    obj: object = None
    page: object = None
    #: ``[(language, old at the object, old opening, new opening)]``
    texts: list = field(default_factory=list)
    #: ``{field: value}`` of the object and of its page.
    obj_values: dict = field(default_factory=dict)
    page_values: dict = field(default_factory=dict)
    #: The others who show the page's opening, by name.
    also_shown: str = ""
    skipped: str = ""
    #: The new texts are there already, or the file has none.
    done: bool = False


def move(entries, path, elsewhere=(), dry_run=False):
    """Make the approved texts the openings of the pages and empty them at the
    objects. Returns a ``Change`` per entry; the state before goes to the new file
    ``path``. ``elsewhere`` names (by slug) the objects that may be changed although
    they belong to more than the page's world."""
    if Path(path).exists():
        raise FileExistsError(f"{path} exists already.")
    with atomic_without_cache():
        found = _lock(entries)
        changes = []
        for (kind, entry), obj in zip(entries, found, strict=True):
            change = Change(f"{kind} {entry[kind]}")
            changes.append(change)
            try:
                _plan(change, kind, entry, obj, elsewhere)
            except Skip as reason:
                change.skipped = str(reason)
        todo = [change for change in changes if not change.done and not change.skipped]
        if todo and not dry_run:
            _apply(todo, path)
    return changes


def _lock(entries):
    """The locked objects of ``entries`` (None for one that doesn't exist), each with
    its locked page as ``wiki_page``."""
    found = {}
    for kind in SECTIONS.values():
        model = text_backup.model_of(kind)
        slugs = [entry[kind] for name, entry in entries if name == kind]
        rows = model.objects.select_for_update().filter(slug__in=slugs).order_by("pk")
        found |= {(kind, obj.slug): obj for obj in rows}
    page_ids = {obj.wiki_page_id for obj in found.values()} - {None}
    rows = text_backup.model_of("page").objects.select_for_update()
    pages = {page.pk: page for page in rows.filter(pk__in=page_ids).order_by("pk")}
    for obj in found.values():
        if obj.wiki_page_id is not None:
            obj.wiki_page = pages[obj.wiki_page_id]
    return [found.get((kind, entry[kind])) for kind, entry in entries]


def _plan(change, kind, entry, obj, elsewhere):
    """Fill ``change``, or raise ``Skip``. Nothing is saved, and the instances are as
    before afterwards."""
    if obj is None:
        raise Skip(f"there is no such {kind}")
    page = obj.wiki_page
    change.obj, change.page = obj, page
    change.label = f"{kind} {entry[kind]} ({obj.pk})"
    if page is None:
        raise Skip("it has no wiki page")
    change.label += f", page {page.slug} ({page.pk})"
    if page.slug != entry["page"]:
        raise Skip(f"its wiki page is {page.slug}, not {entry['page']}")
    if page.world.slug != entry["world"]:
        raise Skip(f"its page is in the world {page.world.slug}, not {entry['world']}")
    if not Reader(NO_VIEWER).may_read(page):
        raise Skip("not everyone can read its wiki page")
    if obj.is_homebrew:
        raise Skip("it is homebrew")
    if entry[kind] not in elsewhere:
        others = obj.extensions.exclude(pk=page.world.extension_id)
        if others:
            raise Skip(f"it also belongs to {', '.join(map(str, others))}")

    differing = []
    for language in LANGUAGES:
        obj_field, page_field = _fields(obj, language)
        texts = entry[language]
        own = getattr(obj, obj_field) or ""
        opening = page_opening(getattr(page, page_field))
        new = texts["new"]
        if new is not None:
            new = _normal(new)
            if not own.strip() and _normal(opening) == new:
                # As it is after this command.
                continue
            change.texts.append((language, own, opening, new))
        for name, now in (("old_foe", own), ("old_opening", opening)):
            if _normal(now) != _normal(texts[name]):
                differing.append(
                    f"{language}, the text {TEXTS[name]} is another one:\n"
                    f"      in the file: {texts[name].strip() or '(empty)'}\n"
                    f"      now:         {now.strip() or '(empty)'}"
                )
    if differing:
        raise Skip("\n    ".join(differing))
    if not change.texts:
        change.done = True
        return

    for language, own, _opening, new in change.texts:
        obj_field, page_field = _fields(obj, language)
        try:
            change.page_values[page_field] = replace_opening(
                getattr(page, page_field), new
            )
        except ValueError as error:
            raise Skip(f"{language}: {error}") from error
        if own:
            change.obj_values[obj_field] = ""
    _check_shown(change)
    # The pages of other objects are only names here, characters just a number.
    others = [other for group in linked_objects([page]) for other in group]
    change.also_shown = names_of([other for other in others if other != obj])


def _check_shown(change):
    """Raise ``Skip`` unless everybody will see each new text at the object, and in
    the other languages what they see now."""
    before = _shown(change.obj)
    old = [
        (target, {name: getattr(target, name) for name in values})
        for target, values in _targets(change)
    ]
    for target, values in _targets(change):
        _set(target, values)
    after = _shown(change.obj)
    for target, values in old:
        _set(target, values)
    new = {
        language: shown_opening(text).linked for language, _o, _p, text in change.texts
    }
    for language in LANGUAGES:
        expected = new.get(language, before[language])
        if after[language] != expected:
            raise Skip(
                f"{language}: it would show another text\n"
                f"      expected: {expected or '(empty)'}\n"
                f"      instead:  {after[language] or '(empty)'}"
            )


def _apply(changes, path):
    targets = {}
    for change in changes:
        targets[change.obj] = targets[change.page] = None
    with text_backup.saved(path, *targets):
        for change in changes:
            with reversion.create_revision():
                for target, values in _targets(change):
                    if values:
                        _set(target, values)
                        target.save(update_fields=[*values, "modified_at"])
                reversion.set_comment(f"Approved opening, moved from {change.label}.")


def _targets(change):
    return ((change.page, change.page_values), (change.obj, change.obj_values))


def _set(target, values):
    for name, value in values.items():
        setattr(target, name, value)


def _fields(obj, language):
    return (
        get_real_fieldname(obj.shown_text_field, language),
        get_real_fieldname("text", language),
    )


def _shown(obj):
    texts = {}
    for language in LANGUAGES:
        with translation.override(language):
            texts[language] = obj.shown_text(NO_VIEWER).linked
    return texts


def _normal(text):
    """Line endings and the whitespace around a text don't count."""
    return "\n".join(text.splitlines()).strip()
