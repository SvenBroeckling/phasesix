"""Transactions that decide something from rows another request may just have changed."""

from contextlib import contextmanager

from cachalot.api import cachalot_disabled
from django.db import transaction


@contextmanager
def atomic_without_cache():
    """``transaction.atomic()`` whose queries all go to the database.

    For a block that locks a row (``select_for_update``) and then reads other rows
    with plain queries. A locked read never comes from django-cachalot's cache, but
    the plain ones do, and the other process clears the cache only after its COMMIT,
    which has already released the lock: they could still give the old rows. The
    tests run without cachalot, so they don't show it.

    Only reading and filling the cache is off. Writes still clear it on commit.
    """
    error = None
    with cachalot_disabled():
        # cachalot_disabled() has no ``finally``: an exception passing through it
        # would leave the cache off for the rest of the thread.
        try:
            with transaction.atomic():
                yield
        except BaseException as raised:
            error = raised
    if error is not None:
        raise error
