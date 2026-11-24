"""What a test run takes from the machine: the CPU to itself, at full speed.

Test runs wait for each other. Two suites side by side on the same cores each take
about twice as long, and both finish later than one after the other.

While tests run, the power profile is ``performance``: in ``power-saver`` the
cores stay below 1 GHz and the suite takes 3.5 times as long. The runner holds
the profile through power-profiles-daemon (``powerprofilesctl launch``) and
sets the previous one again afterwards. ``PHASESIX_TEST_POWER_PROFILE=off``
leaves the profile alone.
"""

import contextlib
import fcntl
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROFILE = "performance"
HOLD_REASON = "PhaseSix test run"


def _lock_path():
    return Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / (
        "phasesix-tests.lock"
    )


@contextlib.contextmanager
def one_run_at_a_time(log):
    """Wait until no other test run on this machine is running."""
    with open(_lock_path(), "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.seek(0)
            holder = lock.read().strip() or "another test run"
            log(f"Waiting for {holder} to finish...")
            started = time.monotonic()
            fcntl.flock(lock, fcntl.LOCK_EX)
            log(f"Waited {time.monotonic() - started:.0f}s for the other test run.")
        lock.seek(0)
        lock.truncate()
        lock.write(f"the test run of pid {os.getpid()} in {os.getcwd()}")
        lock.flush()
        yield


def _system_env():
    """The environment without the virtualenv: powerprofilesctl is a script for
    the system's Python (``#!/usr/bin/env python3``), which has its modules."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"}
    }
    env["PATH"] = os.pathsep.join(
        entry
        for entry in env.get("PATH", "").split(os.pathsep)
        if not entry.startswith(sys.prefix)
    )
    return env


def _ctl(exe, *args):
    return subprocess.run(
        [exe, *args], capture_output=True, text=True, timeout=10, env=_system_env()
    ).stdout.strip()


@contextlib.contextmanager
def performance_profile(log):
    """Hold the ``performance`` power profile while the block runs."""
    exe = shutil.which("powerprofilesctl")
    if os.environ.get("PHASESIX_TEST_POWER_PROFILE", "on") == "off" or not exe:
        yield
        return
    try:
        before = _ctl(exe, "get")
    except (OSError, subprocess.SubprocessError):
        before = ""
    if not before or before == PROFILE:
        yield
        return
    # The hold lasts as long as `launch` runs its command: cat, which ends
    # when we close its stdin or this process dies.
    hold = subprocess.Popen(
        [exe, "launch", "-p", PROFILE, "-r", HOLD_REASON, "--", "cat"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=_system_env(),
    )
    for _ in range(20):
        if _ctl(exe, "get") == PROFILE or hold.poll() is not None:
            break
        time.sleep(0.1)
    log(f"Power profile {PROFILE} for the test run (was {before}).")
    try:
        yield
    finally:
        hold.stdin.close()
        try:
            hold.wait(timeout=10)
        except subprocess.TimeoutExpired:
            hold.kill()
        # Releasing the hold sometimes falls back to "balanced". Another
        # program's hold keeps its profile.
        try:
            if _ctl(exe, "get") != before and "Hold:" not in _ctl(exe, "list-holds"):
                _ctl(exe, "set", before)
        except (OSError, subprocess.SubprocessError):
            pass
