"""PhaseSix's release version and the commit it was built from.

The one source of the version is ``version`` in ``pyproject.toml`` (RELEASING.md).
The project is a virtual uv project, never installed into the venv, so
``importlib.metadata`` doesn't know it; the file is read once instead. The
image has it at ``/app/pyproject.toml`` (``COPY phasesix/ /app/``), next to
``git_commit_hash.txt``, which the Dockerfile writes from the build argument.
A checkout without that file has no commit.
"""

import functools
import logging
import tomllib
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)


@functools.cache
def version():
    """The release, or ``"unknown"``: the footer and /healthz must never fail on it."""
    try:
        with open(Path(settings.BASE_DIR) / "pyproject.toml", "rb") as f:
            return str(tomllib.load(f)["project"]["version"])
    except Exception:
        logger.warning("Can't read the version from pyproject.toml", exc_info=True)
        return "unknown"


@functools.cache
def commit():
    """The full commit hash of the image's build, or ``""`` outside the image."""
    try:
        return (Path(settings.BASE_DIR) / "git_commit_hash.txt").read_text().strip()
    except OSError:
        return ""


def version_context(request):
    return {"phasesix_version": version(), "phasesix_commit": commit()[:8]}
