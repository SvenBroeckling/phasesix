import contextlib
import copy
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import django
from cachalot.settings import cachalot_settings
from django.conf import settings
from django.db import connections
from django.test import TestCase, override_settings
from django.test.runner import (
    DiscoverRunner,
    ParallelTestSuite,
    RemoteTestResult,
    RemoteTestRunner,
)
from django.utils import translation
from django.utils.log import configure_logging
from django_libsass import SassCompiler

from phasesix import test_host
from phasesix.celery import app as celery_app
from phasesix.test_databases import TestDatabases, patch_transaction_test_case

# Also in the parallel workers, which import this module for process_setup.
patch_transaction_test_case()

# Without --parallel; Django's default is one process.
DEFAULT_PARALLEL = 12
# Guesses for test classes the durations file does not know yet.
SECONDS_PER_TEST = 0.3
SECONDS_PER_TRANSACTION_TEST = 1.0

_compiled_css = {}
_durations_log = None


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


def class_label(subsuite):
    test = next(iter(subsuite))
    return f"{type(test).__module__}.{type(test).__qualname__}"


def durations_path():
    cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(cache) / "phasesix" / "test-durations.json"


class DefaultLanguageResultMixin:
    """Every test starts, and every test class sets up, in the default
    language (``LANGUAGE_CODE``), as in a fresh process.

    The active language is per thread, and a request of the test client
    leaves the language it chose active (``LocaleMiddleware`` activates it
    and nothing deactivates it): a request with ``Accept-Language: en`` or by
    a user who reads English made the next test in the same worker run in
    English. Which test came next depended on how the classes were spread
    over the workers, so a test that reads translated names in the default
    language failed now and then in the full suite only.
    """

    def startTest(self, test):
        translation.deactivate()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        # The next class's setUpClass/setUpTestData runs before its first
        # startTest.
        translation.deactivate()


class DefaultLanguageRemoteTestResult(DefaultLanguageResultMixin, RemoteTestResult):
    pass


class TimedRemoteTestRunner(RemoteTestRunner):
    """Note how long each test class took, for the next run's order."""

    resultclass = DefaultLanguageRemoteTestResult

    def run(self, test):
        # Running a suite empties it.
        label = class_label(test)
        started = time.monotonic()
        result = super().run(test)
        if _durations_log:
            line = f"{label}\t{time.monotonic() - started:.3f}\n"
            with open(_durations_log, "a") as log:
                log.write(line)
        return result


class PhaseSixParallelTestSuite(ParallelTestSuite):
    runner_class = TimedRemoteTestRunner

    def process_setup(media_root):
        """Isolate each worker process like the main process.

        Python 3.14 starts workers with forkserver, so they do not inherit the
        settings the runner overrode and would share the Redis cache (and
        cachalot's query cache) across workers.

        Each worker gets its own MEDIA_ROOT below the runner's: the workers'
        test databases hand out the same primary keys, so tests that look
        at the files of ``table/<pk>/`` would otherwise see each other's.
        """
        global _durations_log
        # Runs before the worker's own django.setup(), which then is a no-op.
        django.setup()
        isolation_settings(tempfile.mkdtemp(dir=media_root)).enable()
        run_tasks_eagerly()
        cachalot_settings.reload()
        _durations_log = os.path.join(media_root, "durations.tsv")


class PhaseSixTestRunner(DiscoverRunner):
    """Isolate test runs from the developer's uploads and Redis cache, and run
    them as fast as the machine allows.

    Uploads go to a throwaway MEDIA_ROOT, the cache is in-memory,
    django-cachalot is off, passwords use the fast MD5 hasher and expected
    4xx responses are not logged. Cachalot reads its settings only once, so
    ``override_settings(CACHALOT_ENABLED=...)`` in a test has no effect;
    it has to be reloaded here.

    Test databases are clones of a migrated template and kept between runs
    (``phasesix.test_databases``), so ``--keepdb`` is always on. Runs wait
    for each other and hold the performance power profile
    (``phasesix.test_host``). Without ``--parallel`` the tests run in
    ``DEFAULT_PARALLEL`` processes, the slowest test classes first.
    """

    parallel_test_suite = PhaseSixParallelTestSuite

    def __init__(self, *args, parallel=0, **kwargs):
        if not parallel and not (kwargs.get("pdb") or kwargs.get("debug_mode")):
            parallel = DEFAULT_PARALLEL
        super().__init__(*args, parallel=parallel, **kwargs)
        self.keepdb = True
        self._host = contextlib.ExitStack()

    def setup_test_environment(self, **kwargs):
        self._host.enter_context(test_host.one_run_at_a_time(self.log))
        self._host.enter_context(test_host.performance_profile(self.log))
        super().setup_test_environment(**kwargs)
        self._media_root = tempfile.mkdtemp(prefix="phasesix-test-media-")
        self._override = isolation_settings(self._media_root)
        self._override.enable()
        run_tasks_eagerly()
        cachalot_settings.reload()
        # django.setup() configured logging before the override.
        configure_logging(settings.LOGGING_CONFIG, settings.LOGGING)

    def get_resultclass(self):
        """The result class of a run in this process (without ``--parallel``
        or with ``--parallel 1``), starting each test in the default language."""
        base = super().get_resultclass() or unittest.TextTestResult
        return type(base.__name__, (DefaultLanguageResultMixin, base), {})

    def setup_databases(self, **kwargs):
        self._test_databases = TestDatabases(connections["default"], self.log)
        with self.time_keeper.timed("Preparing the test databases"):
            self._test_databases.prepare(self.parallel, self.verbosity)
        return super().setup_databases(**kwargs)

    def run_suite(self, suite, **kwargs):
        result = super().run_suite(suite, **kwargs)
        # An interrupted run may leave rows behind (a TransactionTestCase that
        # did not get to its flush): its databases are cloned again next time.
        self._suite_finished = not getattr(result, "shouldStop", False)
        return result

    def teardown_databases(self, old_config, **kwargs):
        super().teardown_databases(old_config, **kwargs)
        if getattr(self, "_suite_finished", False):
            self._test_databases.finish(self.parallel)

    def build_suite(self, *args, **kwargs):
        suite = super().build_suite(*args, **kwargs)
        if isinstance(suite, ParallelTestSuite):
            suite.process_setup_args = (self._media_root,)
            if not (self.reverse or self.shuffle is not False):
                self._slowest_first(suite)
        return suite

    def _slowest_first(self, suite):
        """Start the slowest test classes first, so no worker ends alone with one."""
        try:
            known = json.loads(durations_path().read_text())
        except (OSError, ValueError):
            known = {}

        def expected(subsuite):
            label = class_label(subsuite)
            if label in known:
                return known[label]
            per_test = (
                SECONDS_PER_TEST
                if isinstance(next(iter(subsuite)), TestCase)
                else SECONDS_PER_TRANSACTION_TEST
            )
            return per_test * subsuite.countTestCases()

        suite.subsuites.sort(key=expected, reverse=True)

    def _save_durations(self):
        log = Path(self._media_root, "durations.tsv")
        if not log.exists():
            return
        path = durations_path()
        try:
            known = json.loads(path.read_text())
        except (OSError, ValueError):
            known = {}
        for line in log.read_text().splitlines():
            label, seconds = line.split("\t")
            known[label] = float(seconds)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".tmp")
        partial.write_text(json.dumps(known, indent=0, sort_keys=True))
        partial.replace(path)

    def teardown_test_environment(self, **kwargs):
        self._override.disable()
        cachalot_settings.reload()
        self._save_durations()
        shutil.rmtree(self._media_root, ignore_errors=True)
        super().teardown_test_environment(**kwargs)
        self._host.close()
