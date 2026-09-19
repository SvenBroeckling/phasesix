import shutil
import tempfile

from cachalot.settings import cachalot_settings
from django.test import override_settings
from django.test.runner import DiscoverRunner


class PhaseSixTestRunner(DiscoverRunner):
    """Isolate test runs from the developer's uploads and Redis cache.

    Uploads go to a throwaway MEDIA_ROOT, the cache is in-memory, and
    django-cachalot is off. Cachalot reads its settings only once, so
    ``override_settings(CACHALOT_ENABLED=...)`` in a test has no effect;
    it has to be reloaded here.
    """

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self._media_root = tempfile.mkdtemp(prefix="phasesix-test-media-")
        self._override = override_settings(
            MEDIA_ROOT=self._media_root,
            CACHES={
                "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
            },
            CACHALOT_ENABLED=False,
        )
        self._override.enable()
        cachalot_settings.reload()

    def teardown_test_environment(self, **kwargs):
        self._override.disable()
        cachalot_settings.reload()
        shutil.rmtree(self._media_root, ignore_errors=True)
        super().teardown_test_environment(**kwargs)
