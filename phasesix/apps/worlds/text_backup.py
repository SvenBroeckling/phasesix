"""Save the texts, images and wiki links of single objects and restore them.

Foes, entities and characters have no versions, so the commands that move a text
into the wiki write such a file first (``saved``). A file holds one record per
object: what it had ``before``, and what it had ``after`` the change if a command
made it. ``restore`` puts ``before`` back, but leaves alone what somebody has
changed since, unless told to ``overwrite`` it.

Only the names of images are saved. The daily cleanup deletes files nobody uses,
so an image that was removed from its object can be gone a night later.
"""

import json
from contextlib import contextmanager

import reversion
from django.apps import apps
from django.conf import settings
from django.db import transaction
from transmeta import get_all_translatable_fields, get_real_fieldname

VERSION = 1
KINDS = {
    "foe": "rules.Foe",
    "entity": "pantheon.Entity",
    "character": "characters.Character",
    "page": "worlds.WikiPage",
}
IMAGE_FIELDS = (
    "image",
    "image_copyright",
    "image_copyright_url",
    "image_focal_x",
    "image_focal_y",
)
#: Both name another object by its id.
LINKS = {"wiki_page_id": "worlds.WikiPage", "character_id": "characters.Character"}


def kind_of(obj):
    return next(kind for kind, label in KINDS.items() if label == obj._meta.label)


def model_of(kind):
    return apps.get_model(KINDS[kind])


def find(name):
    """The object that ``kind:slug`` or ``kind:id`` names. Raises ``ValueError``."""
    kind, _colon, key = name.partition(":")
    if kind not in KINDS or not key:
        raise ValueError(f"{name!r}: expected one of {', '.join(KINDS)}, ':' and a key")
    model = apps.get_model(KINDS[kind])
    has_slug = any(field.name == "slug" for field in model._meta.fields)
    lookup = {"slug": key} if has_slug and not key.isdigit() else {"pk": key}
    if "pk" in lookup and not key.isdigit():
        raise ValueError(f"{name!r}: this kind is named by its id")
    found = list(model.objects.filter(**lookup)[:2])
    if len(found) != 1:
        raise ValueError(f"{name!r}: {'several' if found else 'no'} such objects")
    return found[0]


def _fields(kind):
    model = apps.get_model(KINDS[kind])
    text = "text" if kind == "page" else model.shown_text_field
    names = [text]
    if text in get_all_translatable_fields(model):
        names = [get_real_fieldname(text, code) for code, _name in settings.LANGUAGES]
    links = ["character_id", "is_person"] if kind == "page" else ["wiki_page_id"]
    return [*names, *IMAGE_FIELDS, *links]


def _values(obj):
    values = {name: getattr(obj, name) for name in _fields(kind_of(obj))}
    # An empty image is NULL or "", and every save turns NULL into "".
    values["image"] = obj.image.name or ""
    return values


def _created(obj):
    return obj.created_at.isoformat()


def _has_file(obj, name):
    return bool(name) and obj.image.storage.exists(name)


def record(obj):
    """What ``obj`` has now, and what tells it apart from another object that has
    its id by chance."""
    values = _values(obj)
    linked = {}
    for name in LINKS.keys() & values.keys():
        target = getattr(obj, name.removesuffix("_id"))
        linked[name] = _created(target) if target else None
    return {
        "kind": kind_of(obj),
        "id": obj.pk,
        "name": str(obj),
        "created_at": _created(obj),
        "before": values,
        "after": None,
        "linked": linked,
        "image_file_exists": _has_file(obj, values["image"]),
    }


def write(path, records):
    """Never overwrites a file: it may be the only way back."""
    with open(path, "x", encoding="utf-8") as file:
        json.dump(
            {"version": VERSION, "records": records},
            file,
            ensure_ascii=False,
            indent=2,
        )


def read(path):
    with open(path, encoding="utf-8") as file:
        content = json.load(file)
    if not isinstance(content, dict) or content.get("version") != VERSION:
        raise ValueError("This is no file of saved texts.")
    records = content.get("records")
    if not isinstance(records, list) or not all(map(_is_record, records)):
        raise ValueError("The file is damaged. Nothing was restored.")
    return records


def _is_record(entry):
    if not isinstance(entry, dict) or entry.get("kind") not in KINDS:
        return False
    names = set(_fields(entry["kind"]))
    before, after = entry.get("before"), entry.get("after")
    return (
        isinstance(entry.get("id"), int)
        and isinstance(entry.get("name"), str)
        and isinstance(entry.get("created_at"), str)
        and isinstance(entry.get("image_file_exists"), bool)
        and isinstance(before, dict)
        and set(before) == names
        and "after" in entry
        and (after is None or (isinstance(after, dict) and set(after) == names))
        and isinstance(entry.get("linked"), dict)
        and set(entry["linked"]) == LINKS.keys() & names
    )


def lock(*objects):
    """Lock the rows of ``objects`` and bring the instances up to date."""
    for obj in objects:
        # Read with the locking query itself. A plain read after it can come from
        # cachalot, which still has the old row: the other process clears the cache
        # only after its commit, and the lock is free from the commit on. The tests
        # run without cachalot, so they can't show it.
        locking = type(obj).objects.select_for_update()
        try:
            obj.refresh_from_db(from_queryset=locking)
        except type(obj).DoesNotExist as error:
            raise ValueError(f"{obj} is gone.") from error


@contextmanager
def saved(path, *objects):
    """Save ``objects`` to ``path`` around a change to them, all or nothing: if the
    file can't be written, the change doesn't happen either. The objects are locked
    and read again first, so nobody's edit falls between the file and the change."""
    with transaction.atomic():
        lock(*objects)
        records = [record(obj) for obj in objects]
        yield
        for entry, obj in zip(records, objects, strict=True):
            entry["after"] = _values(type(obj).objects.get(pk=obj.pk))
        write(path, records)


def shorten(value):
    if value is None or value == "":
        return "empty"
    if not isinstance(value, str):
        return str(value)
    value = " ".join(value.split())
    return f'"{value[:60]}…" ({len(value)} characters)' if len(value) > 60 else value


def only(records, names):
    """The ``records`` of the objects that ``names`` (as for ``find``) name."""
    chosen = []
    for name in names:
        key = (name.partition(":")[0], find(name).pk)
        found = [entry for entry in records if (entry["kind"], entry["id"]) == key]
        if not found:
            raise ValueError(f"{name!r} is not in the file")
        chosen += [entry for entry in found if entry not in chosen]
    return chosen


def other_halves(records, chosen):
    """The objects of ``records`` that aren't ``chosen`` but are linked to one that
    is: the page of an object, or the objects of a page."""

    def links(entry):
        if entry["kind"] == "page":
            return {(entry["kind"], entry["id"])}
        states = (entry["before"], entry["after"] or {})
        return {("page", state.get("wiki_page_id")) for state in states}

    linked = set().union(*map(links, chosen))
    # Two objects of one page are no halves of each other.
    pages = {entry["id"] for entry in chosen if entry["kind"] == "page"}
    found = []
    for entry in records:
        if entry in chosen or not links(entry) & linked:
            continue
        if entry["kind"] != "page" and not links(entry) & {("page", p) for p in pages}:
            continue
        obj = model_of(entry["kind"]).objects.filter(pk=entry["id"]).first()
        if obj is not None and _created(obj) == entry["created_at"]:
            found.append(obj)
    return found


def restore(records, overwrite=False, dry_run=False):
    """Put ``before`` back. Returns ``(changes, skipped)``, two lists of lines. A
    page's new original is deleted if it had none before."""
    changes, skipped = [], []
    # A page takes back its original only after that one has its page again.
    records = sorted(records, key=lambda entry: entry["kind"] == "page")
    with transaction.atomic(), reversion.create_revision():
        for entry in records:
            _restore(entry, overwrite, dry_run, changes, skipped)
        reversion.set_comment("Restored saved texts.")
    return changes, skipped


def _restore(entry, overwrite, dry_run, changes, skipped):
    model = apps.get_model(KINDS[entry["kind"]])
    label = f"{entry['kind']} {entry['id']} ({entry['name']})"
    obj = model.objects.select_for_update().filter(pk=entry["id"]).first()
    if obj is None or _created(obj) != entry["created_at"]:
        skipped.append(f"{label}: {'gone' if obj is None else 'another object'}")
        return
    now, before, after = _values(obj), entry["before"], entry["after"]
    restored = []
    image_reason = original_reason = None
    for name, old in before.items():
        if now[name] == old:
            continue
        reason = None
        if not overwrite and after is None:
            reason = "changed since it was saved"
        elif not overwrite and now[name] != after[name]:
            reason = "changed again after the command"
        elif name in LINKS and old is not None:
            target = apps.get_model(LINKS[name]).objects.filter(pk=old).first()
            if target is None or _created(target) != entry["linked"][name]:
                reason = "what it linked to is gone"
            elif name == "character_id" and not (
                target.is_original and target.wiki_page_id == obj.pk
            ):
                reason = "the old original is a character of its own now"
        elif name == "image" and entry["image_file_exists"]:
            reason = None if _has_file(obj, old) else "the file of the image is gone"
        if name == "image":
            image_reason = reason
        elif name in IMAGE_FIELDS:
            # Copyright and focal point belong to the image.
            reason = reason or image_reason
        elif name == "character_id":
            original_reason = reason
        elif name == "is_person":
            # The page of a person who has an original now is a person's page.
            reason = reason or original_reason
        if reason:
            skipped.append(f"{label}, {name}: {reason}, now {shorten(now[name])}")
            continue
        restored.append(name)
        line = f"{label}, {name}: {shorten(now[name])} becomes {shorten(old)}"
        if name == "character_id" and now[name] is not None:
            line += f"; the original {obj.character} is deleted"
        changes.append(line)
    if dry_run or not restored:
        return
    for name in restored:
        setattr(obj, name, before[name])
    if "wiki_page_id" in restored:
        # Unlinking would write the page's text into the fields that were empty.
        obj.stored_wiki_page_id = None
    if "character_id" in restored:
        character = obj.character
        obj.character_id = now["character_id"]
        fields = [name for name in restored if name != "character_id"]
        obj.save(update_fields=[*fields, "modified_at"])
        obj.set_original(character)
        return
    obj.save(update_fields=[*restored, "modified_at"])
