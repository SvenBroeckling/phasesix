"""Approved texts from a file that become the first paragraph of wiki pages.

A foe or an entity that shows its wiki page's opening has an empty text of its own.
This moves the texts of several at once (``move_texts_to_wiki``): the file says for
each which text is approved and which texts it was approved for, so nothing that
somebody has changed since is overwritten.

``compare`` gives such a file to start from (``list_entity_openings``): where an
object has the same text as its page, the opening is already in it as the new text,
and moving that only empties the object's own field.

``SECTIONS`` names the kinds of objects a file may hold. Everything else here works
for any object that ``ShowsWikiPage``.
"""

import json
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import reversion
from django.conf import settings
from transmeta import get_real_fieldname

from apps.worlds import text_backup
from apps.worlds.shown import (
    NO_VIEWER,
    Reader,
    excerpt,
    opening_problem,
    page_opening,
    replace_opening,
    shown_opening,
    shown_texts,
)
from apps.worlds.wiki_page_links import linked_objects, names_of
from phasesix.transactions import atomic_without_cache
from phasesix.utils import WIKI_LINK_RE, plain_text, strip_wiki_tags

VERSION = 1
#: ``{list in the file: key and kind of its objects}`` (``text_backup.KINDS``).
SECTIONS = {"foes": "foe", "entities": "entity"}
#: What names an object in the file. Entities have no slug.
KEYS = {"foe": ("slug", str), "entity": ("pk", int)}
LANGUAGES = [code for code, _name in settings.LANGUAGES]
#: What ``compare`` found, in the file only for its readers.
NOTES = {"status", "share"}
#: From this share of its words on, a text counts as contained in the opening.
CONTAINED = 0.8


class Skip(Exception):
    """This object keeps everything as it is; the others go on."""


def _old_texts(kind):
    """``{key in the file: where that text is}``."""
    return {f"old_{kind}": f"at the {kind}", "old_opening": "at the page"}


def name_of(kind, entry):
    """As ``text_backup.find`` takes it."""
    return f"{kind}:{entry[kind]}"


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
            if isinstance(entry, dict) and isinstance(entry.get(kind), str | int):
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
    slugs = ["page", "world"]
    keys = {kind, *slugs, *LANGUAGES}
    if kind == "entity":
        # An id tells its readers nothing.
        keys.add("name")
    problems = _keys(entry, keys, (), where)
    if problems:
        return problems
    key, key_type = KEYS[kind]
    if type(entry[kind]) is not key_type or not entry[kind]:
        problems.append(f"{where}: {kind} is no {'slug' if key == 'slug' else 'id'}.")
    for name in slugs:
        if not isinstance(entry[name], str) or not entry[name].strip():
            problems.append(f"{where}: {name} is no slug.")
    old_texts = _old_texts(kind)
    for language in LANGUAGES:
        texts, here = entry[language], f"{where}, {language}"
        found = _keys(texts, {*old_texts, "new"}, NOTES, here)
        if not found:
            found = [
                f"{here}: {name} is no text."
                for name in old_texts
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
    kind: str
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
    ``path``. ``elsewhere`` names (``name_of``) the objects that may be changed
    although they belong to more than the page's world."""
    if Path(path).exists():
        raise FileExistsError(f"{path} exists already.")
    with atomic_without_cache():
        found = _lock(entries)
        changes = []
        for (kind, entry), obj in zip(entries, found, strict=True):
            change = Change(f"{kind} {entry[kind]}", kind)
            changes.append(change)
            try:
                _plan(change, kind, entry, obj, elsewhere)
            except Skip as reason:
                change.skipped = str(reason)
        _skip_disagreeing(entries, changes)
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
        key, _type = KEYS[kind]
        keys = [entry[kind] for name, entry in entries if name == kind]
        rows = model.objects.select_for_update().filter(**{f"{key}__in": keys})
        found |= {(kind, getattr(obj, key)): obj for obj in rows.order_by("pk")}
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
    change.label = f"{obj} ({kind} {obj.pk})" if kind == "entity" else change.label
    if kind == "foe":
        change.label += f" ({obj.pk})"
    if page is None:
        raise Skip("it has no wiki page")
    change.label += f", page {page.slug} ({page.pk})"
    if page.slug != entry["page"]:
        raise Skip(f"its wiki page is {page.slug}, not {entry['page']}")
    if page.world.slug != entry["world"]:
        raise Skip(f"its page is in the world {page.world.slug}, not {entry['world']}")
    if kind == "entity" and entry["name"] != obj.name_de:
        raise Skip(f"its name is {obj.name_de}, not {entry['name']}")
    if problem := _never_moved(obj):
        raise Skip(problem)
    others = _elsewhere(obj)
    if others and name_of(kind, entry) not in elsewhere:
        raise Skip(f"it also belongs to {', '.join(others)}")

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
        for name, now in zip(_old_texts(kind), (own, opening), strict=True):
            if _normal(now) != _normal(texts[name]):
                differing.append(
                    f"{language}, the text {_old_texts(kind)[name]} is another one:\n"
                    f"      in the file: {texts[name].strip() or '(empty)'}\n"
                    f"      now:         {now.strip() or '(empty)'}"
                )
    if differing:
        raise Skip("\n    ".join(differing))
    if not change.texts:
        change.done = True
        return

    for language, own, opening, new in change.texts:
        obj_field, page_field = _fields(obj, language)
        if new != _normal(opening):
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


def _never_moved(obj):
    """Why no option can move the text of ``obj``, or ""."""
    if not Reader(NO_VIEWER).may_read(obj.wiki_page):
        return "not everyone can read its wiki page"
    return "it is homebrew" if obj.is_homebrew else ""


def _elsewhere(obj):
    """The names of what ``obj`` belongs to besides the world of its page."""
    world = obj.wiki_page.world
    return [str(ext) for ext in obj.extensions.exclude(pk=world.extension_id)]


def _skip_disagreeing(entries, changes):
    """Objects that share a page are changed together or not at all: the page has
    one opening, and each of them was approved with its own ``new``, or without one
    if nothing should change."""
    sharing = defaultdict(list)
    for (_kind, entry), change in zip(entries, changes, strict=True):
        if change.page is not None:
            sharing[change.page.pk].append((entry, change))
    for group in sharing.values():
        if len(group) == 1:
            continue
        reasons = []
        for language in LANGUAGES:
            _obj_field, page_field = _fields(group[0][1].obj, language)
            opening = page_opening(getattr(group[0][1].page, page_field))
            wanted = {
                _normal(opening if (new := entry[language]["new"]) is None else new)
                for entry, _change in group
            }
            if len(wanted) > 1:
                reasons.append(f"{language}, they have different new openings")
        reasons += [
            f"{change.label} is left as it is"
            for _entry, change in group
            if change.skipped
        ]
        for _entry, change in group:
            if reasons and not change.skipped:
                others = [c.label for _e, c in group if c is not change]
                change.skipped = (
                    f"it shares its page with {', '.join(others)}: {'. '.join(reasons)}"
                )
                change.done = False


def _check_shown(change):
    """Raise ``Skip`` unless everybody will see each new text at the object, and in
    the other languages what they see now."""
    before = shown_texts(change.obj)
    old = [
        (target, {name: getattr(target, name) for name in values})
        for target, values in _targets(change)
    ]
    for target, values in _targets(change):
        _set(target, values)
    after = shown_texts(change.obj)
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
        for target, values in _targets(change):
            if values:
                targets[target] = None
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


def _normal(text):
    """Line endings and the whitespace around a text don't count."""
    return "\n".join(text.splitlines()).strip()


# The comparison


@dataclass
class Compared:
    """An object with a wiki page. ``entry`` is for the file, None if the object has
    no text to move or can't be moved."""

    obj: object
    #: ``{language: (status, share of its words in the opening or None)}``
    statuses: dict
    entry: dict | None
    #: What the reader should know about it.
    notes: list


def compare(kind):
    """A ``Compared`` for every object of ``kind`` with a wiki page. A status is one
    of "same", "contained", "different" and "empty" (no text of its own)."""
    model = text_backup.model_of(kind)
    objects = list(
        model.objects.exclude(wiki_page=None)
        .select_related("wiki_page__world")
        .order_by("wiki_page__world__slug", "pk")
    )
    names = defaultdict(list)
    for obj in objects:
        names[obj.wiki_page_id].append(str(obj))
    return [_compared(kind, obj, names[obj.wiki_page_id]) for obj in objects]


def _compared(kind, obj, sharing):
    page = obj.wiki_page
    entry = {kind: getattr(obj, KEYS[kind][0])}
    if kind == "entity":
        entry["name"] = obj.name_de
    entry |= {"page": page.slug, "world": page.world.slug}
    statuses, notes = {}, []
    for language in LANGUAGES:
        obj_field, page_field = _fields(obj, language)
        own = getattr(obj, obj_field) or ""
        opening = page_opening(getattr(page, page_field))
        status, share = _status(own, opening)
        new = None
        if status == "same":
            if problem := opening_problem(opening):
                notes.append(f"{language}: the same, but the opening stays, {problem}")
            else:
                new = opening
                if " ".join(own.split()) != excerpt(opening).linked:
                    notes.append(f"{language}: the page adds links")
        statuses[language] = (status, share)
        entry[language] = {
            "status": status,
            **({} if share is None else {"share": share}),
            f"old_{kind}": own,
            "old_opening": opening,
            "new": new,
        }
    problem = _never_moved(obj)
    if problem:
        notes.append(f"can't be moved, {problem}")
    if others := _elsewhere(obj):
        notes.append(f"also belongs to {', '.join(others)}")
    if len(sharing) > 1:
        notes.append(f"one page for {', '.join(sharing)}")
    if problem or all(status == "empty" for status, _share in statuses.values()):
        entry = None
    return Compared(obj, statuses, entry, notes)


def _status(own, opening):
    """How a text of an object compares to the opening of its page: the words count,
    and "same" also needs all of its links there."""
    words = strip_wiki_tags(own).split()
    if not words:
        return "empty", None
    if words == excerpt(opening).plain.split() and _links(own) <= _links(opening):
        return "same", None
    matcher = SequenceMatcher(None, words, plain_text(opening).split(), autojunk=False)
    found = sum(block.size for block in matcher.get_matching_blocks()) / len(words)
    # Rounded down, or a single other word in a long text would read as 100.
    share = int(found * 100)
    return ("contained" if found > CONTAINED else "different"), share


def _links(text):
    return {slug.strip() for slug, _label in WIKI_LINK_RE.findall(text)}


def write(path, kind, compared):
    """The entries of ``compared`` as a new file for ``read``."""
    section = next(name for name, value in SECTIONS.items() if value == kind)
    entries = [row.entry for row in compared if row.entry is not None]
    with open(path, "x", encoding="utf-8") as file:
        json.dump(
            {"version": VERSION, section: entries}, file, ensure_ascii=False, indent=2
        )
    return len(entries)
