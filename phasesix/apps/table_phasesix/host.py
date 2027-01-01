"""``PhaseSixHost``: PhaseSix as the host of the Taflor table (Taflor SPEC §5.8, §12.2).

``TABLE_HOST`` names it. What it answers so far:

- Roles (§4.3): a campaign's GM (``may_edit``) is the table's GM, owners of its player
  characters are players, anyone (anonymous visitors too) watches a publicly visible
  campaign. A master plot's editors are its GMs; it has no players or viewers. Campaign plots
  and orphan clones of a plot (no campaign tables) give nobody a role, as before the switch.
  ``recheck_role`` is ``role_for``, which reads the scope fresh (``bridge.scope_of``);
  ``controls`` adds nothing.
- Capabilities (§6.4): master tables drop ``players``, ``combat`` and ``view-pull``.
- ``table_created``: a campaign table a user creates gets its starting layout
  (``defaults.seed_default_table``); a master table starts empty.
- Props: those of the campaign's or plot's world, epoch, extensions and the core
  (``props.props_for``).
- ``extend_object`` merges the parts of ``EXTENDERS`` (the token and plot item parts of
  the providers) into ``meta.phasesix``.
- The page config (``page-config/v1.json``): the way back to the campaign or the master plot
  and the skin (the GM's choice for the game, else the request's brand's,
  ``brand.game_skin``) for everyone; the user's own characters and the sheet and panel URLs
  for the GM and the players. The master table opens locked for its GM, with a link to its
  preview. ``SheetProvider`` is not implemented: the sheets go through ``host.sheets``,
  PhaseSix pages on the table's origin (``views.panels``; Taflor docs/reference/host.md).
- Token sources (``providers.tokens.PhaseSixTokens``): characters, NPCs, pets, vehicles,
  adventure and world foes, with their mirrored keys and data-key policies; the tokens
  follow their sources through ``signals.tokens``.
- Libraries (§8.6): the table's plot (``providers.adventure``: plot elements, their texts,
  pictures and scene foes, and keeping a picture as a handout or location) and its world's
  wiki (``providers.world``), for every campaign and plot table.
- Dice (§8.5): the ``phasesix`` dice system (``dice_system.PhaseSixDice``) at every table,
  the campaign's rolls as the roll log of its tables (``roll_log.CampaignRollLog``, and with
  it the capability ``rolls``), and every roll by hand where the campaign rolls with real
  dice (``manual_rolls``).
- The table page (``views.pages``): a master plot's table is not shown at ``/table/<id>/``.
  Its staff edit it on the curators desk (``curators_desk:master_table``, the core's view
  at a host address), whoever may read the plot's chronicle looks at its preview
  (``table:preview``), and everyone else is denied there (``table_page_redirect``). The
  page's head gets PhaseSix's favicon (``page_head``). A denied visitor's way back is the
  start page, under a label that names neither the table nor its campaign or plot
  (``denied_links``, Taflor SPEC §5.8).

Taflor's management pages (``/table/manage/``, Taflor 0.9): instance admins (superusers)
see every screen, the GM of a campaign or master plot the screens of its game
(``led_game_ids``, the games whose tables give them the GM role), with the way back to the
campaign or master plot (``game_url``). PhaseSix makes its games itself (``bridge.game_for``),
so the screens offer no "New game" (no ``manage_create_game``), and export and import stay
off (``game_transfer``, the core's ``"none"``).

The plugin lock is the core's: every bundled plugin (``sea-pack`` included) is on in every
game until its GM switches one off on the management pages, except ``phasesix``,
``skin-phasesix``, ``dystopia-pack`` and ``kanuba``, which ``TABLE_PLUGINS`` requires and
locks. ``TABLE_PLUGINS`` allows no installs, so ``dystopia-pack`` and ``kanuba`` ship with
PhaseSix (``plugins/``).
"""

import functools
from importlib import import_module

from django.db.models import Q
from django.templatetags.static import static
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from taflor_server.host import (
    ROLE_DENIED,
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    DefaultHost,
    Member,
)

from apps.table_links.models import GameLink
from apps.table_phasesix import (
    brand,
    bridge,
    defaults,
    dice_system,
    hints,
    props,
    roll_log,
    wiki_text,
)
from apps.table_phasesix.providers import adventure, world
from apps.worlds.shown import NO_VIEWER, Reader, shown_image_owner

HOST_ID = bridge.PROVIDER_ID

#: The parts of ``extend_object``, as ``"module.function"`` paths, each
#: ``(obj, for_gm) -> dict``. A module that doesn't exist yet is skipped.
EXTENDERS = (
    "apps.table_phasesix.providers.tokens.extend_object",
    "apps.table_phasesix.providers.adventure.extend_object",
)


def _extenders():
    found = []
    for path in EXTENDERS:
        module, _sep, name = path.rpartition(".")
        try:
            found.append(getattr(import_module(module), name))
        except ModuleNotFoundError as error:
            if error.name is None or not module.startswith(error.name):
                raise
    return found


#: What master tables leave out (Taflor SPEC §12.2).
MASTER_DROPS = frozenset({"players", "combat", "view-pull"})

#: Thumbnail sizes of the "my character" badge and the private portrait viewer.
TOKEN_IMAGE_GEOMETRY = "256x256"
SHOWCASE_IMAGE_GEOMETRY = "1600x1600"

#: A sample token id for the URL templates of the panels that take one.
ANY_UUID = "00000000-0000-0000-0000-000000000000"


def _authenticated(user):
    return user is not None and user.is_authenticated


def scope_role(scope, user):
    """The role of ``user`` at a table of ``scope`` (a ``bridge.Scope``)."""
    campaign = scope.campaign
    if campaign is not None:
        if _authenticated(user) and campaign.may_edit(user):
            return ROLE_GM
        if campaign.is_player(user):
            return ROLE_PLAYER
        if campaign.visibility == campaign.Visibility.PUBLIC:
            return ROLE_VIEWER
        return ROLE_DENIED
    if scope.is_master and _authenticated(user) and scope.plot.may_edit(user):
        return ROLE_GM
    return ROLE_DENIED


def may_preview(scope, user):
    """Whether ``user`` may look at a master plot's table in the read-only preview: whoever
    may read the plot's chronicle (``Plot.objects.available_to``). Campaign tables have no
    preview."""
    from django.contrib.auth.models import AnonymousUser

    from apps.plots.models import Plot

    if not scope.is_master:
        return False
    return (
        Plot.objects.available_to(user or AnonymousUser())
        .filter(pk=scope.plot.pk)
        .exists()
    )


def master_plot_url(plot):
    """The master plot's editor on the curators desk, else the desk itself."""
    try:
        return reverse("curators_desk:master_plot", kwargs={"pk": plot.pk})
    except NoReverseMatch:
        return reverse("curators_desk:dashboard")


def master_table_url(plot, table):
    """Where staff edit a master plot's table: its page on the curators desk
    (``curators_desk:master_table``), so the URL says where they are."""
    return reverse(
        "curators_desk:master_table", kwargs={"pk": plot.pk, "table_pk": table.pk}
    )


def preview_url(table):
    """The read-only preview of a master plot's table (``views.pages``)."""
    return reverse("table:preview", kwargs={"pk": table.pk})


def id_template(name, sample):
    """The URL of ``name`` with ``{id}`` for its ``pk``, for the page config's sheets."""
    return reverse(f"table:{name}", kwargs={"pk": sample}).replace(
        f"/{sample}/", "/{id}/"
    )


def token_image_url(obj, reader=NO_VIEWER):
    """Thumbnail URL of the image the record shows (its own or, for ``reader``, that of
    its wiki page: ``apps.worlds.shown``), or None without one."""
    owner = shown_image_owner(obj, reader)
    return None if owner is None else owner.get_image_url(geometry=TOKEN_IMAGE_GEOMETRY)


def showcase_image_url(obj, reader=NO_VIEWER):
    """URL of the whole image the record shows (uncropped, at most 1600 px), or None."""
    from sorl.thumbnail import get_thumbnail

    owner = shown_image_owner(obj, reader)
    if owner is None:
        return None
    return get_thumbnail(
        owner.image, SHOWCASE_IMAGE_GEOMETRY, upscale=False, quality=90
    ).url


class PhaseSixHost(DefaultHost):
    id = HOST_ID

    # -- identity and roles ------------------------------------------------

    def role_for(self, table, user):
        # Roles read the scope afresh (``bridge.scope_of``): a changed campaign takes
        # effect at the next check, not after the table instance's scope expires.
        return scope_role(bridge.scope_of(table, fresh=True), user)

    def gm_user_ids(self, table):
        """A campaign's creator; a master plot's table names none (its GMs are the
        plot's staff), as before the switch."""
        campaign = bridge.scope_of(table).campaign
        if campaign is not None and campaign.created_by_id:
            return [campaign.created_by_id]
        return []

    def members(self, table):
        """The GM and the owners of the campaign's player characters, named
        ``user (character, ...)`` for ``controlled_by``."""
        campaign = bridge.scope_of(table).campaign
        if campaign is None:
            return []
        members = []
        if campaign.created_by is not None:
            gm = campaign.created_by
            members.append(Member(gm.pk, gm.get_username(), ROLE_GM))
        characters = (
            campaign.character_set.exclude(created_by=None)
            .exclude(created_by_id=campaign.created_by_id)
            .select_related("created_by")
            .order_by("created_by__username", "name")
        )
        players = {}
        for character in characters:
            user = character.created_by
            players.setdefault(user.pk, (user, []))[1].append(character.name)
        for user_id, (user, names) in players.items():
            name = f"{user.get_username()} ({', '.join(names)})"
            members.append(Member(user_id, name, ROLE_PLAYER))
        return members

    def display_name(self, user, table=None):
        """At a table, the name ``members`` gives: ``user (character, ...)`` for a
        player of the campaign, else the username, as without a table (Taflor 1.1.0).
        The table instance keeps the names (``bridge.table_memo``), so a document
        that names many controllers costs the members' queries once."""
        username = user.get_username()
        if table is None:
            return username
        memo = bridge.table_memo(table, "display_names")
        if "names" not in memo:
            memo["names"] = {
                member.user_id: member.name for member in self.members(table)
            }
        return memo["names"].get(user.pk) or username

    # -- the management pages (Taflor 0.9) ---------------------------------------

    def led_game_ids(self, user):
        """The games ``user`` is GM of, as ``scope_role`` has it: those of the campaigns
        they created and, for staff, those of the master plots. A campaign's plot copy
        and an orphan clone give nobody a role, so nobody leads their games."""
        if not _authenticated(user):
            return []
        leads = Q(campaign__created_by=user)
        if user.is_staff:
            leads |= Q(
                plot__isnull=False,
                plot__campaign__isnull=True,
                plot__cloned_from__isnull=True,
            )
        return list(GameLink.objects.filter(leads).values_list("game_id", flat=True))

    def game_url(self, request, game):
        """The way back from a game's management screens: its campaign, or the master
        plot on the curators desk. None for a game without a link or a plot copy's."""
        scope = bridge.scope_of_game(game.pk)
        if scope.campaign is not None:
            return scope.campaign.get_absolute_url()
        if scope.is_master:
            return master_plot_url(scope.plot)
        return None

    # -- what a table offers ---------------------------------------------------

    def token_providers(self, table):
        from apps.table_phasesix.providers.tokens import PhaseSixTokens

        return [PhaseSixTokens()]

    def table_capabilities(self, table):
        capabilities = set(super().table_capabilities(table))
        if bridge.scope_of(table).is_master:
            capabilities -= MASTER_DROPS
        return capabilities

    def table_props(self, table, props_queryset):
        return props.props_for(bridge.scope_of(table), props_queryset)

    def extend_object(self, obj, for_gm):
        meta = {}
        for extend in _extenders():
            meta.update(extend(obj, for_gm))
        return meta

    def note_text(self, table, obj, text, for_gm):
        """Wiki links in a note or GM info as links to the pages of the table's world
        (Taflor 1.1.0, SPEC §5.8): shown only, ``data.text`` keeps them as typed. The
        same for both roles (``world.note_link_world``): PhaseSix has no wiki pages for
        the GM alone. The world is looked up only for a text with links."""
        return wiki_text.linked_wiki_text(
            text, functools.partial(world.note_link_world, table)
        )

    # -- libraries (SW5) ------------------------------------------------------------

    def library_providers(self, table):
        if not bridge.scope_of(table).exists:
            return []
        return [adventure.AdventureLibrary(), world.WorldLibrary()]

    # -- dice (SW6) ----------------------------------------------------------------

    def dice_system(self, table):
        return dice_system.PhaseSixDice(bridge.scope_of(table).campaign)

    def roll_log(self, table):
        campaign = bridge.scope_of(table).campaign
        return None if campaign is None else roll_log.CampaignRollLog(campaign)

    def manual_rolls(self, table):
        # Read afresh (Taflor host.md): the GM may switch to real dice mid-session.
        campaign = bridge.scope_of(table).campaign
        if campaign is not None:
            campaign.refresh_from_db(fields=["roll_on_site"])
        return dice_system.manual_rolls(campaign)

    # -- lifecycle (SW11) ----------------------------------------------------------

    def table_created(self, table, user):
        defaults.seed_default_table(table, user)

    # -- pages -------------------------------------------------------------------

    def page_config(self, request, table):
        scope = bridge.scope_of(table)
        role = scope_role(scope, request.user)
        identity = {}
        if scope.campaign is not None:
            identity["backUrl"] = scope.campaign.get_absolute_url()
            identity["backLabel"] = str(scope.campaign)
        elif role == ROLE_DENIED or scope.plot is None:
            # Someone denied a master plot's table learns nothing about the plot.
            identity["backUrl"] = reverse("plots:library")
            identity["backLabel"] = _("Plots")
        else:
            identity["backUrl"] = master_plot_url(scope.plot)
            identity["backLabel"] = str(scope.plot)
        if scope.is_master and role == ROLE_GM:
            identity["me"] = {"locked": True}
            # The preview's way back leads to the chronicle, as for every visitor;
            # "Open master table" there is the way back here.
            if may_preview(scope, request.user):
                identity["links"] = [
                    {"url": preview_url(table), "label": pgettext("table", "Preview")}
                ]
        host = {"theme": {"skin": brand.game_skin(request, table.game)}}
        if role in (ROLE_GM, ROLE_PLAYER):
            # The user's characters and the sheets go to the GM and the players only
            # (Taflor docs/reference/host.md, "Page config").
            identity["myActors"] = self.my_actors(scope, request.user)
            host["sheets"] = {
                "character": id_template("character_panel", 1),
                "foe": id_template("foe_panel", ANY_UUID),
                "pet": id_template("pet_panel", ANY_UUID),
                "vehicle": id_template("vehicle_panel", ANY_UUID),
                # The panels are PhaseSix pages on the table's own origin.
                "origins": [],
            }
        return {"identity": identity, "host": host}

    def empty_hints(self, request, table, role):
        """What the GM's empty pickers say and link (``hints``, Taflor 1.1.0)."""
        return hints.empty_hints(request, table, role)

    def table_page_redirect(self, request, table, role):
        """A master plot's table: its staff to the curators desk, whoever may read the
        plot's chronicle to the preview. Everyone else is denied at ``/table/<id>/``, and
        a campaign's table shows there."""
        scope = bridge.scope_of(table)
        if not scope.is_master:
            return None
        if role == ROLE_GM:
            return master_table_url(scope.plot, table)
        if may_preview(scope, request.user):
            return preview_url(table)
        return None

    def denied_links(self, request, table):
        """The way back for a visitor ``role_for`` denies: the start page, the same for
        every table. Anyone who opens a table's address reads it, so it names nothing of
        the table, its campaign or its plot (Taflor SPEC §5.8)."""
        return {"backUrl": reverse("index"), "backLabel": _("To the start page")}

    def page_head(self, request, table):
        """PhaseSix's favicon and the site's Font Awesome (its webfont build, as
        ``base.html`` loads it) on the table page: the status effects on tokens are its
        icons (the phasesix plugin's ``overlays.js``)."""
        return [
            {
                "rel": "stylesheet",
                "href": static("vendor/fontawesome/css/all.min.css"),
            },
            {
                "rel": "icon",
                "href": static("favicon/favicon-32x32.png"),
                "type": "image/png",
                "sizes": "32x32",
            },
        ]

    def my_actors(self, scope, user):
        """The user's own characters of the campaign (none at a master table)."""
        if scope.campaign is None:
            return []
        characters = (
            scope.campaign.character_set.filter(created_by=user)
            .select_related("wiki_page__world")
            .order_by("name")
        )
        reader = Reader(NO_VIEWER, campaign=scope.campaign)
        return [
            {
                "id": character.pk,
                "name": character.name,
                "image_url": token_image_url(character, reader),
                "full_image_url": showcase_image_url(character, reader),
            }
            for character in characters
        ]
