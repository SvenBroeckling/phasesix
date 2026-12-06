"""Helpers moved unchanged from the retired ``apps.table`` tests: the foe blocks and roll
buttons of a page (``FoeBlocks``, ``DiceRolls``) and a fully equipped foe (``equip_foe``)."""

from html.parser import HTMLParser


class DiceRolls(HTMLParser):
    """The ``data-dice-*`` attributes and the classes of every ``.dice-roll``
    element of a page."""

    def __init__(self, html):
        super().__init__()
        self.rolls = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "dice-roll" in (attrs.get("class") or "").split():
            self.rolls.append(
                {
                    k: v
                    for k, v in attrs.items()
                    if k.startswith("data-dice-") or k == "class"
                }
            )


VOID_TAGS = {
    "area",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "wbr",
}


class FoeBlocks(HTMLParser):
    """What the shared foe blocks (F5) put on a page:

    - ``badges``: the classes of each ``.foe-badge`` (role and tier);
    - ``motives``: how many ``.foe-motives`` there are;
    - ``features``: the kind of each feature, by its ``.foe-feature-kind`` tag;
    - ``protection``: per ``data-protection-type`` row, its ready and spent tokens;
    - ``rolls_in_features``: roll elements inside a ``.foe-features`` section;
    - ``controls``: the spend and restore buttons of the protection, as
      (class, URL, id) per button, "Restore all" included.
    """

    def __init__(self, html):
        super().__init__()
        self.badges, self.features = [], []
        self.motives, self.rolls_in_features = 0, 0
        self.protection = {}
        self.controls = []
        self.stack = []
        self.feed(html)

    def inside(self, cls):
        return any(cls in classes for classes in self.stack)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if "foe-badge" in classes:
            self.badges.append(classes)
        if "foe-motives" in classes:
            self.motives += 1
        if "foe-feature-kind" in classes:
            self.features.append(next(c[3:] for c in classes if c.startswith("is-")))
        if self.inside("foe-features") and (
            "dice-roll" in classes or "data-action-trigger-url" in attrs
        ):
            self.rolls_in_features += 1
        if "data-protection-type" in attrs:
            self.row = attrs["data-protection-type"]
            self.protection[self.row] = [0, 0]
        if self.inside("foe-protection") and "data-action-trigger-url" in attrs:
            self.controls.append(
                (
                    " ".join(classes) + (" disabled" if "disabled" in attrs else ""),
                    attrs["data-action-trigger-url"],
                    attrs.get("id"),
                )
            )
        if "fw-bold" in classes and self.inside("foe-protection-tokens"):
            self.protection[self.row]["opacity-50" in classes] += 1
        if tag not in VOID_TAGS:
            self.stack.append(classes)

    def handle_endtag(self, tag):
        if tag not in VOID_TAGS and self.stack:
            self.stack.pop()


def equip_foe(foe):
    """Role, tier, motives, a feature of each kind and two kinds of protection
    (Normal 2, Fire 1); returns the two protection types."""
    from apps.armory.models import ProtectionType
    from apps.rules.models import FoeFeature, FoeProtection

    foe.role, foe.tier = "bruiser", 3
    foe.motives_and_tactics_de = foe.motives_and_tactics_en = "Guards the crypt."
    foe.save()
    for kind in ("passive", "action", "reaction"):
        FoeFeature.objects.create(
            foe=foe,
            kind=kind,
            name_de=kind,
            name_en=kind,
            description_de="Text",
            description_en="Text",
        )
    normal = ProtectionType.objects.create(name_de="Normal", letter_de="N")
    fire = ProtectionType.objects.create(name_de="Feuer", letter_de="F")
    FoeProtection.objects.create(foe=foe, protection_type=normal, value=2)
    FoeProtection.objects.create(foe=foe, protection_type=fire, value=1)
    return normal, fire
