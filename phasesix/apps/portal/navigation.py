"""Which section of the main navigation (``_main_nav.html``) a page belongs to.

The main navigation shows on every page, so each of its items is marked on
every page of its section, list and detail pages alike. ``MAIN_NAV_SECTIONS``
is the one place that says which pages those are: by the app of the page's
URL (``ResolverMatch.app_name``, which keeps a whole app together however its
URLs grow) or, where an app's pages belong to different sections, by single
URL names (``"<app_name>:<url_name>"``, or the bare name outside any app).
The template asks with ``{% main_nav_active "<section>" as active %}``.

A page belongs to at most one section; pages of no section (campaigns,
character sheets, the curators' desk, ...) mark no item.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Section:
    #: Every page of these apps belongs to the section.
    apps: frozenset = field(default_factory=frozenset)
    #: Single pages: ``"<app_name>:<url_name>"``, or a bare name without an app.
    url_names: frozenset = field(default_factory=frozenset)


MAIN_NAV_SECTIONS = {
    "home": Section(url_names=frozenset({"index"})),
    # A brand site's "World" and the generic site's "Worlds": every world page,
    # the list, the wiki and the chronicles included.
    "worlds": Section(apps=frozenset({"worlds"})),
    "rules": Section(apps=frozenset({"rulebook"})),
    # Material: the tabs of armory/_tabs.html with their detail pages.
    "material": Section(
        apps=frozenset({"rules", "armory", "magic", "body_modifications"}),
        url_names=frozenset({"plots:library", "plots:library_plot"}),
    ),
    "forum": Section(apps=frozenset({"forum"})),
    # Shown to visitors who are not logged in.
    "create_character": Section(
        url_names=frozenset(
            {
                "characters:create_character",
                "characters:create_character_epoch",
                "characters:create_character_extensions",
                "characters:create_character_data",
                "characters:create_character_info",
                "characters:create_character_constructed",
            }
        )
    ),
    "search": Section(apps=frozenset({"search"})),
    # Shown to visitors who are not logged in.
    "sign_up": Section(
        url_names=frozenset(
            {
                "django_registration_register",
                "django_registration_complete",
                "django_registration_disallowed",
                "django_registration_activate",
                "django_registration_activation_complete",
            }
        )
    ),
    # The user menu: the user's own profile and account pages.
    "account": Section(
        url_names=frozenset(
            {"portal:profile", "password_change", "password_change_done"}
        )
    ),
}


def main_nav_section(request):
    """The key of ``MAIN_NAV_SECTIONS`` the requested page belongs to, or None."""
    match = getattr(request, "resolver_match", None)
    if match is None or match.url_name is None:
        return None
    app_name = match.app_name
    url_name = f"{app_name}:{match.url_name}" if app_name else match.url_name
    for key, section in MAIN_NAV_SECTIONS.items():
        if app_name in section.apps or url_name in section.url_names:
            if url_name == "portal:profile" and not is_own_profile(request, match):
                return None
            return key
    return None


def is_own_profile(request, match):
    """Whether a profile page shows the viewer's own profile: other users'
    profiles belong to no section."""
    user = request.user
    return user.is_authenticated and match.kwargs.get("slug") == user.profile.slug
