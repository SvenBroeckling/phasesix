import copy
import shutil
import tempfile

import django
from cachalot.settings import cachalot_settings
from django.conf import settings
from django.test import override_settings
from django.test.runner import DiscoverRunner, ParallelTestSuite
from django.utils.log import configure_logging
from django_libsass import SassCompiler

from phasesix.celery import app as celery_app

_compiled_css = {}


class CachedSassCompiler(SassCompiler):
    """Compile each stylesheet once per test process.

    Without compression (``DEBUG``), django-compressor compiles the theme on
    every page render and never caches class-based precompilers. The SCSS
    does not change during a test run.
    """

    def input(self, **kwargs):
        key = self.filename or self.content
        if key not in _compiled_css:
            _compiled_css[key] = super().input(**kwargs)
        return _compiled_css[key]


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
        COMPRESS_PRECOMPILERS=(
            ("text/x-scss", "phasesix.test_runner.CachedSassCompiler"),
        ),
        LOGGING=quiet_logging(),
    )


def run_tasks_eagerly():
    """Celery tasks run inline and raise their errors: no test needs a broker.
    Set on the app, which reads its configuration from the settings only once."""
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True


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
        run_tasks_eagerly()
        cachalot_settings.reload()


class PhaseSixTestRunner(DiscoverRunner):
    """Isolate test runs from the developer's uploads and Redis cache.

    Uploads go to a throwaway MEDIA_ROOT, the cache is in-memory,
    django-cachalot is off, passwords use the fast MD5 hasher and expected
    4xx responses are not logged. Cachalot reads its settings only once, so
    ``override_settings(CACHALOT_ENABLED=...)`` in a test has no effect;
    it has to be reloaded here.
    """

    parallel_test_suite = PhaseSixParallelTestSuite

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self._media_root = tempfile.mkdtemp(prefix="phasesix-test-media-")
        self._override = isolation_settings(self._media_root)
        self._override.enable()
        run_tasks_eagerly()
        cachalot_settings.reload()
        # django.setup() configured logging before the override.
        configure_logging(settings.LOGGING_CONFIG, settings.LOGGING)

    def setup_databases(self, **kwargs):
        """Clone the parallel workers' databases afresh even with ``--keepdb``.

        With ``--keepdb`` Django keeps existing clones as they are, so they
        miss the migrations applied to the kept database since. Cloning takes
        a fraction of a second; migrating takes a minute.
        """
        old_config = super().setup_databases(**kwargs)
        if self.keepdb and self.parallel > 1:
            for connection, _old_name, is_first in old_config:
                if is_first:
                    for index in range(self.parallel):
                        connection.creation.clone_test_db(
                            suffix=str(index + 1),
                            verbosity=self.verbosity,
                            keepdb=False,
                        )
        return old_config

    def build_suite(self, *args, **kwargs):
        suite = super().build_suite(*args, **kwargs)
        if isinstance(suite, ParallelTestSuite):
            suite.process_setup_args = (self._media_root,)
        return suite

    def teardown_test_environment(self, **kwargs):
        self._override.disable()
        cachalot_settings.reload()
        shutil.rmtree(self._media_root, ignore_errors=True)
        super().teardown_test_environment(**kwargs)
