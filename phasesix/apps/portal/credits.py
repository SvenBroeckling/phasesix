"""Whether the site credits a user as the creator of something ("Made by …").

Every credit on the site asks ``shows_credit`` (in templates through the filter
``credited`` of ``portal_extras``): the homebrew and material cards
(``homebrew/_made_by_label.html``), the world cards and the world page's authors,
and a character's "by …". A user whose profile has ``hide_credits`` is never
named there. Ownership, permissions and places where the name is functional
(forum posts, a campaign's game master, invitations, the curators' desk) do not
ask it.
"""

from django.core.exceptions import ObjectDoesNotExist


def shows_credit(user):
    """Whether ``user`` is named as a creator. No creator (``None``, or the
    empty string a template passes for an object without ``created_by``) is not.

    Reads ``user.profile``: on a list, load it with the creator
    (``select_related("created_by__profile")``), as the cards' links need it
    anyway.
    """
    if not user:
        return False
    try:
        return not user.profile.hide_credits
    except ObjectDoesNotExist:
        return True


def credited_users(users):
    """``users`` without those who hide their credits, in their order."""
    return [user for user in users if shows_credit(user)]
