"""/healthz for the container health check.

``HealthCheckMiddleware`` sits first in ``MIDDLEWARE`` and answers
``/healthz`` itself, before the world lookup (a DB query on every request),
sessions, locale, CSRF and templates run, and without validating the Host
header, so ``curl http://localhost:4444/healthz`` inside the container works
whatever ``ALLOWED_HOSTS`` says. It answers only requests that did not come
through the proxy (Traefik always sets X-Forwarded-For): from outside,
``/healthz`` is an ordinary 404, so nobody can make the replicas open
connections with it or learn which backend is down. It answers 200 "ok", or 503 naming the failed
part ("db: fail, cache: ok"). A second line names the release and the commit
("version: 0.5.0 (1a2b3c4d)", see ``phasesix.version``). It never raises, and the 503 is marked as logged
so django.request neither logs it nor mails the admins; the failure goes to the
container log through the ``phasesix.healthcheck`` logger instead.

Each check opens its own short-lived connection with a few seconds' timeout,
so a hanging database or Redis fails the check instead of blocking it, and the
app's own connections keep their settings. The statement timeout is set inside
the check's transaction, not in the startup packet: pgbouncer refuses startup
parameters it does not track. The Redis check writes a key, because a Redis in
MISCONF (failed background save) still answers PING but refuses writes.
"""

import logging

import redis
from django.core.cache import caches
from django.core.cache.backends.redis import RedisCache
from django.db import connections
from django.http import HttpResponse

from phasesix.version import commit, version

HEALTH_PATH = "/healthz"
TIMEOUT_SECONDS = 3
REDIS_KEY = "phasesix:healthcheck"

logger = logging.getLogger("phasesix.healthcheck")


def check_db():
    connection = connections["default"]
    params = connection.get_connection_params()
    params["connect_timeout"] = TIMEOUT_SECONDS
    with connection.Database.connect(**params) as db, db.transaction():
        # SET LOCAL ends with the transaction, also under pgbouncer's
        # transaction pooling.
        db.execute(f"SET LOCAL statement_timeout = '{TIMEOUT_SECONDS}s'")
        db.execute("SELECT 1")


def check_cache(cache=None):
    cache = caches["default"] if cache is None else cache
    if isinstance(cache, RedisCache):
        client = redis.Redis.from_url(
            cache._servers[0],
            socket_connect_timeout=TIMEOUT_SECONDS,
            socket_timeout=TIMEOUT_SECONDS,
        )
        try:
            client.set(REDIS_KEY, "ok", ex=10)
        finally:
            client.close()
    else:
        # Other backends (the tests' in-memory cache) get a round trip.
        cache.set("healthcheck", "ok", 10)
        if cache.get("healthcheck") != "ok":
            raise RuntimeError("cache round trip returned another value")


CHECKS = (("db", check_db), ("cache", check_cache))


def version_line():
    line = f"\nversion: {version()}"
    if commit():
        line += f" ({commit()[:8]})"
    return line


def health_response():
    failed = []
    for name, check in CHECKS:
        try:
            check()
        except Exception:
            logger.warning("Health check %s failed", name, exc_info=True)
            failed.append(name)

    if failed:
        body = ", ".join(
            f"{name}: {'fail' if name in failed else 'ok'}" for name, _ in CHECKS
        )
        response = HttpResponse(
            body + version_line(), status=503, content_type="text/plain"
        )
        # BaseHandler skips log_response() for responses already logged, so the
        # 503 reaches neither django.request nor mail_admins.
        response._has_been_logged = True
    else:
        response = HttpResponse("ok" + version_line(), content_type="text/plain")
    response["Cache-Control"] = "no-store"
    return response


class HealthCheckMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            request.path_info == HEALTH_PATH
            and "HTTP_X_FORWARDED_FOR" not in request.META
        ):
            return health_response()
        return self.get_response(request)
