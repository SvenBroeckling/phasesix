import copy
import re
import shutil
import tempfile

import django
from cachalot.settings import cachalot_settings
from django.conf import settings
from django.db import connections
from django.test import override_settings
from django.test.runner import DiscoverRunner, ParallelTestSuite
from django.utils.log import configure_logging


def quiet_logging():
    """``LOGGING`` without the 4xx warnings the tests provoke; server errors
    still show."""
    config = copy.deepcopy(settings.LOGGING)
    config["loggers"]["django.request"]["level"] = "ERROR"
    return config


def isolation_settings(media_root):
    return override_settings(
        MEDIA_ROOT=media_root,
        CACHES={
            "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
        },
        CACHALOT_ENABLED=False,
        # Hashing passwords with the default PBKDF2 slows every create_user().
        PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
        # Compiling the SCSS themes takes seconds in every test process, and
        # no test looks at the CSS: render the plain <link> tags instead.
        COMPRESS_PRECOMPILERS=(),
        LOGGING=quiet_logging(),
    )


def drop_parallel_clones():
    """Drop the parallel test databases ``test_<name>_<n>``.

    With ``--keepdb`` Django reuses existing clones as they are, so they lack
    the migrations added since they were cloned. Cloning takes a fraction of
    a second; every run clones the migrated test database afresh instead.
    """
    for connection in connections.all():
        if connection.vendor != "postgresql":
            continue
        name = connection.creation._get_test_db_name()
        with connection.creation._nodb_cursor() as cursor:
            cursor.execute(
                "SELECT datname FROM pg_database WHERE datname ~ %s",
                [f"^{re.escape(name)}_[0-9]+$"],
            )
            for (clone,) in cursor.fetchall():
                cursor.execute(f"DROP DATABASE {connection.ops.quote_name(clone)}")


class PhaseSixParallelTestSuite(ParallelTestSuite):
    def process_setup(media_root):
        """Isolate each worker process like the main process.

        Python 3.14 starts workers with forkserver, so they do not inherit the
        settings the runner overrode and would share the Redis cache (and
        cachalot's query cache) across workers.

        Each worker gets its own MEDIA_ROOT below the runner's: the workers'
        test databases hand out the same primary keys, so tests that look
        at the files of ``table/<pk>/`` would otherwise see each other's.
        """
        # Runs before the worker's own django.setup(), which then is a no-op.
        django.setup()
        isolation_settings(tempfile.mkdtemp(dir=media_root)).enable()
        cachalot_settings.reload()


class PhaseSixTestRunner(DiscoverRunner):
    """Isolate test runs from the developer's uploads and Redis cache.

    Uploads go to a throwaway MEDIA_ROOT, the cache is in-memory,
    django-cachalot is off, passwords use the fast MD5 hasher, the SCSS themes
    are not compiled and expected 4xx responses are not logged. With
    ``--keepdb --parallel`` the clones are made afresh on every run. Cachalot reads its settings only once, so
    ``override_settings(CACHALOT_ENABLED=...)`` in a test has no effect;
    it has to be reloaded here.
    """

    parallel_test_suite = PhaseSixParallelTestSuite

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self._media_root = tempfile.mkdtemp(prefix="phasesix-test-media-")
        self._override = isolation_settings(self._media_root)
        self._override.enable()
        cachalot_settings.reload()
        # django.setup() configured logging before the override.
        configure_logging(settings.LOGGING_CONFIG, settings.LOGGING)

    def build_suite(self, *args, **kwargs):
        suite = super().build_suite(*args, **kwargs)
        if isinstance(suite, ParallelTestSuite):
            suite.process_setup_args = (self._media_root,)
        return suite

    def setup_databases(self, **kwargs):
        if self.keepdb and self.parallel > 1:
            drop_parallel_clones()
        return super().setup_databases(**kwargs)

    def teardown_test_environment(self, **kwargs):
        self._override.disable()
        cachalot_settings.reload()
        shutil.rmtree(self._media_root, ignore_errors=True)
        super().teardown_test_environment(**kwargs)
