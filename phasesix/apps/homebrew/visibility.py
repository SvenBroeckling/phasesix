"""Which of a campaign's homebrew its players see.

A campaign's game master sees all of its homebrew. Everyone else (players,
visitors of a public campaign, holders of an invite link, the game master's
own player preview) sees an object of a campaign if one of these holds:

- it is canon (``is_homebrew=False``),
- or it is homebrew of the campaign (not of another campaign, character or
  master plot) and

  - a player brewed it: ``homebrew_character`` is a player character of
    the campaign (see below). Homebrew of an NPC is the game master's and
    counts like any other they made,
  - or the game master shows it (``visible_to_players``),
  - or it is a foe a scene of the campaign's plot shows: a visible
    ``PlotElementFoe`` link, the rule of the Dramaturgy tab
    (``apps.plots.visibility.PlotContent``). A visible link shows its
    element at least by title, so a hidden element does not hide the foe,
  - or a player character of the campaign holds it
    (``Campaign.player_characters``), through any
    relation of ``apps.plots.canon.NPC_RELATIONS`` (gear, spells,
    templates, a contact's occupation, quirks, languages, pets, lineage,
    entity, ...). NPCs do not count, archived player characters do.

A player character is a character with the campaign and no plot, the same
for brewing and holding. The last two reasons are derived in the query
(``Exists`` subqueries), never stored, so hiding a scene link or taking an
item away hides the object again unless the flag shows it. Every function
here costs one query for a whole queryset, none per object.

Child rows that are homebrew themselves (a foe's actions, a book's chapters)
carry a flag too (adopted ones start hidden), but are shown with their
parent: judge the parent, not the rows.

``Campaign.clone`` copies the plot without adopting it, so the clone's plot
links the source campaign's homebrew foes. Those are no homebrew of the
clone: the clone's homebrew never lists them, whatever its scenes show (its
Dramaturgy tab shows them by their links, as before). A scene of the clone
does not reveal them in the source campaign either, since only the
campaign's own plot counts.

Every function here needs a campaign: ``None`` raises ``ValueError``
instead of matching campaign-less rows (``homebrew_campaign IS NULL``),
so a caller's mistake cannot widen a listing.
"""

from django.contrib.auth.models import AnonymousUser
from django.db import models
from django.db.models import Case, Exists, OuterRef, Q, Value, When
from django.utils.translation import gettext_lazy as _


class ShownBecause(models.TextChoices):
    """Why players see an object, most telling reason first. The labels are
    sentences for the line below "Players see it" on the game master's
    Homebrew tab."""

    CANON = "canon", _("It is canon content.")
    PLAYER_BREWED = "player_brewed", _("A player brewed it.")
    FLAG = "flag", _("You show it to them.")
    SCENE = "scene", _("A scene shows it.")
    HELD = "held", _("A player character holds it.")


def has_player_visibility(model):
    """Whether ``model`` has the ``visible_to_players`` flag (``Plot`` does not)."""
    return any(
        field.name == "visible_to_players" for field in model._meta.concrete_fields
    )


def _require_campaign(campaign):
    if campaign is None:
        raise ValueError("Visibility for players needs a campaign")


def sees_campaign_secrets(campaign, user=None, *, request=None, as_player=False):
    """Whether the viewer sees ``campaign``'s hidden homebrew: its game master.

    Pass either ``user`` or ``request`` (then the viewer is ``request.user``
    and ``?as_player=1`` asks for the player preview,
    ``apps.plots.visibility.is_player_preview``); both at once raise
    ``ValueError``. No user (``None``) sees no secrets. ``as_player`` (the
    game master's player preview) always answers False.
    """
    _require_campaign(campaign)
    if request is not None:
        from apps.plots.visibility import is_player_preview

        if user is not None:
            raise ValueError("Pass the user or the request, not both")
        user = request.user
        as_player = as_player or is_player_preview(request, campaign)
    if as_player or user is None:
        return False
    return campaign.may_edit(user)


def _own_q(model, campaign):
    from apps.homebrew.models import has_lore

    _require_campaign(campaign)
    q = Q(is_homebrew=True, homebrew_campaign=campaign)
    if has_lore(model):
        q &= Q(homebrew_plot__isnull=True)
    return q


def _scene_exists(model, campaign):
    """``Exists`` of a visible scene link of the foe in ``campaign``'s plot."""
    from apps.plots.models import PlotElementFoe
    from apps.rules.models import Foe

    if model is not Foe:
        return None
    # The links players see on the Dramaturgy tab (PlotContent._links).
    return Exists(
        PlotElementFoe.objects.filter(
            foe=OuterRef("pk"), is_visible=True, plotelement__plot__campaign=campaign
        )
    )


def holding_relations(model):
    """``(row model, character lookup, object field)`` of every relation of
    ``NPC_RELATIONS`` through which a character holds objects of ``model``.

    The character lookup is ``None`` for a field of ``Character`` itself
    (lineage, entity).
    """
    from apps.characters.models import Character
    from apps.plots.canon import NPC_RELATIONS

    relations = []
    for path in NPC_RELATIONS:
        first, _sep, name = path.partition("__")
        if not name:
            if Character._meta.get_field(first).related_model is model:
                relations.append((Character, None, first))
            continue
        relation = Character._meta.get_field(first)
        row_model = relation.related_model
        if row_model._meta.get_field(name).related_model is model:
            relations.append((row_model, relation.field.name, name))
    return relations


def _held_exists(model, campaign):
    """``Exists`` of a player character of ``campaign`` holding the object, or None."""
    held = None
    for row_model, owner, name in holding_relations(model):
        prefix = f"{owner}__" if owner else ""
        exists = Exists(
            row_model._base_manager.filter(
                **{
                    f"{prefix}campaign": campaign,
                    f"{prefix}plot__isnull": True,
                    name: OuterRef("pk"),
                }
            )
        )
        held = exists if held is None else held | exists
    return held


def _require_flag(model):
    if not has_player_visibility(model):
        raise TypeError(f"{model._meta.label} has no visibility for players")


def _player_brewed_q(campaign):
    """Brewed for a player character of ``campaign``, not for an NPC."""
    return Q(
        homebrew_character__campaign=campaign, homebrew_character__plot__isnull=True
    )


def players_see_q(model, campaign):
    """The rule of this module for objects of ``model``, as one condition."""
    _require_flag(model)
    own = _own_q(model, campaign)
    reasons = _player_brewed_q(campaign) | Q(visible_to_players=True)
    for derived in (_scene_exists(model, campaign), _held_exists(model, campaign)):
        if derived is not None:
            reasons |= Q(derived)
    return Q(is_homebrew=False) | (own & reasons)


def campaigns_seen_by_q(model, user, campaigns):
    """The homebrew of ``campaigns`` as ``user`` sees it, as one condition.

    Everything of the campaigns ``user`` runs (``sees_campaign_secrets``),
    what players see (``players_see_q``) of the others; no canon content.
    For listings across several campaigns, such as the MCP's (one query for
    the campaigns, then one condition per campaign the user plays in).
    """
    _require_flag(model)
    run = []
    q = Q(pk__in=[])
    if isinstance(campaigns, models.QuerySet):
        # may_edit compares the game master: no query per campaign.
        campaigns = campaigns.select_related("created_by")
    for campaign in campaigns:
        if sees_campaign_secrets(campaign, user):
            run.append(campaign.pk)
        else:
            q |= Q(is_homebrew=True) & players_see_q(model, campaign)
    if run:
        own = Q(is_homebrew=True, homebrew_campaign__in=run)
        if any(field.name == "homebrew_plot" for field in model._meta.concrete_fields):
            own &= Q(homebrew_plot__isnull=True)
        q |= own
    return q


def shown_to_players(queryset, campaign):
    """The objects of ``queryset`` that ``campaign``'s players see. Safe for
    player-facing code; for querysets of any homebrew model."""
    return queryset.filter(players_see_q(queryset.model, campaign))


def with_player_visibility(queryset, campaign):
    """``queryset`` with what ``campaign``'s players see of each object.

    Annotates ``revealed_in_scene`` (a visible scene link, foes only),
    ``held_by_player_character``, ``shown_because`` (the first
    ``ShownBecause`` that holds, None if players do not see it) and
    ``shown_to_players``. Filters nothing, so it is for the game master's
    listing of everything; ``is_shown_to_players`` reads the annotations
    without a query.
    """
    model = queryset.model
    _require_flag(model)
    own = _own_q(model, campaign)
    scene = _scene_exists(model, campaign)
    held = _held_exists(model, campaign)
    false = Value(False, output_field=models.BooleanField())
    queryset = queryset.annotate(
        revealed_in_scene=false if scene is None else scene,
        held_by_player_character=false if held is None else held,
        player_visibility_campaign_pk=Value(
            getattr(campaign, "pk", campaign), output_field=models.IntegerField()
        ),
    )
    return queryset.annotate(
        shown_because=Case(
            When(is_homebrew=False, then=Value(ShownBecause.CANON.value)),
            When(
                own & _player_brewed_q(campaign),
                then=Value(ShownBecause.PLAYER_BREWED.value),
            ),
            When(own & Q(visible_to_players=True), then=Value(ShownBecause.FLAG.value)),
            When(own & Q(revealed_in_scene=True), then=Value(ShownBecause.SCENE.value)),
            When(
                own & Q(held_by_player_character=True),
                then=Value(ShownBecause.HELD.value),
            ),
            default=Value(None),
            output_field=models.CharField(),
        ),
    ).annotate(
        shown_to_players=models.ExpressionWrapper(
            Q(shown_because__isnull=False), output_field=models.BooleanField()
        )
    )


def shown_to_players_because(obj, campaign):
    """Why ``campaign``'s players see ``obj`` (a ``ShownBecause``), or None.

    No query when ``obj`` comes from ``with_player_visibility`` for the same
    campaign or decides it itself (canon, another owner's, flagged and not
    brewed for a character, or brewed for a character loaded with it,
    ``select_related("homebrew_character")``); one query otherwise.
    """
    model = type(obj)
    _require_flag(model)
    _require_campaign(campaign)
    campaign_pk = getattr(campaign, "pk", campaign)
    if not obj.is_homebrew:
        return ShownBecause.CANON
    if obj.homebrew_campaign_id != campaign_pk or getattr(
        obj, "homebrew_plot_id", None
    ):
        return None
    if obj.__dict__.get("player_visibility_campaign_pk") == campaign_pk:
        reason = obj.shown_because
        return None if reason is None else ShownBecause(reason)
    needs_query = False
    if obj.homebrew_character_id:
        if model.homebrew_character.is_cached(obj):
            character = obj.homebrew_character
            if character.campaign_id == campaign_pk and character.plot_id is None:
                return ShownBecause.PLAYER_BREWED
        else:
            needs_query = True
    if obj.visible_to_players and not needs_query:
        return ShownBecause.FLAG
    if (
        not needs_query
        and _scene_exists(model, campaign) is None
        and not holding_relations(model)
    ):
        return None
    else:
        reason = (
            with_player_visibility(model._base_manager.filter(pk=obj.pk), campaign)
            .values_list("shown_because", flat=True)
            .first()
        )
    return None if reason is None else ShownBecause(reason)


def adopted_copies(model):
    """Campaign homebrew of ``model`` copied from plot lore when the campaign
    adopted a master, brewed for no character: what the data migration
    ``homebrew.0002_hide_adopted_copies`` hides. Copies whose lore original
    was deleted cannot be told from hand-made homebrew and are not in it."""
    return model._base_manager.filter(
        is_homebrew=True,
        homebrew_campaign__isnull=False,
        homebrew_character__isnull=True,
        homebrew_plot__isnull=True,
        copied_from__homebrew_plot__isnull=False,
    )


def runs_campaign_of(obj, user):
    """Whether ``user`` is the game master of the campaign whose homebrew
    ``obj`` is: whose switch ``visible_to_players`` is."""
    return bool(
        obj.is_homebrew
        and obj.homebrew_campaign_id
        and not getattr(obj, "homebrew_plot_id", None)
        and obj.homebrew_campaign.may_edit(user)
    )


def runs_character_campaign_of(obj, user):
    """Whether ``user`` is the game master of the campaign that the character
    plays in whose own homebrew ``obj`` is (``homebrew_character``, no
    campaign of its own): the campaign the character plays in, or for a plot
    NPC the campaign of its plot (``Character.pc_or_npc_campaign``), with
    the same notion of running it as ``runs_campaign_of``. A character in no
    campaign has no game master."""
    if not (
        obj.is_homebrew
        and obj.homebrew_character_id
        and not obj.homebrew_campaign_id
        and not getattr(obj, "homebrew_plot_id", None)
    ):
        return False
    campaign = obj.homebrew_character.pc_or_npc_campaign
    return campaign is not None and campaign.may_edit(user)


def run_characters_homebrew_q(user):
    """A ``Q`` on a homebrew model with ``homebrew_plot`` (foes, items) for
    the rows ``runs_character_campaign_of`` answers True for: a character's
    own homebrew (no campaign or master of its own) whose character plays in
    a campaign ``user`` runs, or is an NPC of such a campaign's plot. Running
    a campaign is ``Campaign.may_edit``: having created it."""
    if user is None or not user.is_authenticated:
        return Q(pk__in=[])
    return Q(
        is_homebrew=True,
        homebrew_campaign__isnull=True,
        homebrew_plot__isnull=True,
    ) & (
        Q(homebrew_character__campaign__created_by=user)
        | Q(
            homebrew_character__campaign__isnull=True,
            homebrew_character__plot__campaign__created_by=user,
        )
    )


def may_write_homebrew(obj, user):
    """Whether ``user`` may change the rules object ``obj`` (a foe, an item,
    a weapon, ...), its child rows and its image through the MCP.

    Canon is a superuser's alone: a curator who accepts homebrew keeps its
    ``created_by``, and core content stays as reviewed. Plot lore belongs to
    its master plot, so whoever may edit the master changes it. Other
    homebrew as on the site: the game master of its campaign
    (``campaigns.views.CampaignHomebrewMixin``) and staff (the curators
    desk); its creator only while they may still edit the character it was
    made for.
    """
    if user.is_superuser:
        return True
    if not obj.is_homebrew:
        return False
    if obj.is_lore:
        return obj.homebrew_plot.may_edit(user)
    if user.is_staff:
        return True
    campaign = obj.homebrew_campaign
    if campaign is not None and campaign.may_edit(user):
        return True
    character = obj.homebrew_character
    return (
        obj.created_by_id == user.pk
        and character is not None
        and character.may_edit(user)
    )


def may_write_foe(foe, user):
    """Whether ``user`` may change ``foe`` in the site's sense of who reads
    its motives (:func:`shows_motives`): its creator (or a superuser) for
    homebrew, a superuser alone for core foes, whoever may edit the master
    plot for its plot lore. The MCP edits foes by :func:`may_write_homebrew`."""
    if foe.is_lore and foe.homebrew_plot.may_edit(user):
        return True
    return foe.may_edit(user) and (foe.is_homebrew or user.is_superuser)


def shows_motives(foe, user, editable=None):
    """Whether ``user`` reads ``foe``'s motives and tactics.

    A canon foe's are public. Homebrew's are a secret like hidden homebrew
    (``sees_campaign_secrets``): only who may write the foe (``editable``,
    its ``may_write_foe``: its creator, a master's editors for plot lore, a
    superuser) reads them, and the game master of the campaign whose
    homebrew it is (``runs_campaign_of``), or of the campaign the character
    plays in whose own homebrew it is (``runs_character_campaign_of``).
    Other players never do, not even of a foe a scene shows them or one
    they keep as a companion, and neither do visitors. ``user`` may be None
    or anonymous.

    A list of cards loads what the rule asks with the foes
    (``FoeObject.prefetch_cards``), so it costs no query per card.
    """
    if not foe.is_homebrew:
        return True
    if user is None:
        user = AnonymousUser()
    if editable is None:
        editable = may_write_foe(foe, user)
    return bool(
        editable or runs_campaign_of(foe, user) or runs_character_campaign_of(foe, user)
    )
