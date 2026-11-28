"""Supervised generated-pytest child (issue #984): one witness per outcome class.

Real tiny pytest children (no Torch, no LLM): the defect class is process
supervision itself, which a mocked launcher cannot exhibit.
"""

from __future__ import annotations

import os
import signal
import time
from contextlib import suppress
from pathlib import Path

import pytest

import agent.skills.generated_pytest as generated_pytest
from agent.skills.generated_pytest import LEFTOVER_WARNING, PytestLimit, run_generated_pytest
from core.runtime_control.observed_subprocess import (
    ProcessLifecycle,
    ProcessSupervisionError,
    observe_process_lifecycle,
)
from tests.helpers.process_bounds import CHILD_PROCESS_BOUND_SECONDS


def _pid_gone_or_zombie(pid: int, *, within: float = 5.0) -> bool:
    until = time.monotonic() + within
    while time.monotonic() < until:
        stat = f"/proc/{pid}/stat"
        if not os.path.exists(stat):
            return True
        with open(stat) as handle:
            if handle.read().rsplit(")", 1)[1].split()[0] == "Z":
                return True
        time.sleep(0.05)
    return False


#: Written after pytest restores its fd capture, so it reaches the child's real stderr.
STDERR_MARKER = "stderr-witness-984"
_STDERR_AT_EXIT = (
    f"import atexit, sys\natexit.register(lambda: sys.stderr.write({STDERR_MARKER!r} + '\\n'))\n"
)


def _spawn_sleeper(pid_file, *, inherit_pipes: bool, reap_on_term: bool = False) -> str:
    redirect = "" if inherit_pipes else ", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL"
    reaper = (
        (
            "import signal\n"
            "def reap_descendant(signum, frame):\n"
            f"    p.wait(timeout={CHILD_PROCESS_BOUND_SECONDS!r})\n"
            "    sys.exit(0)\n"
            "signal.signal(signal.SIGTERM, reap_descendant)\n"
        )
        if reap_on_term
        else ""
    )
    return (
        "import subprocess, sys\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']"
        f"{redirect})\n" + reaper + f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
    )


_TIMEOUT_CASES = [
    ("caller_declared", "pytest exceeded 8 seconds"),
    ("worker_budget", "pytest exceeded the remaining worker budget (8 s)"),
]


@pytest.mark.parametrize(("source", "message"), _TIMEOUT_CASES)
def test_declared_timeout_includes_pytest_startup(tmp_path, source, message):
    """Expiry before/during precollection cannot assume a test-module descendant exists."""
    pid_file = tmp_path / "sleeper.pid"
    # Optional phase evidence: a slower interpreter may expire before this hook runs.
    startup_file = tmp_path / "startup_entered"
    (tmp_path / "conftest.py").write_text(
        "import threading\n"
        f"open({str(startup_file)!r}, 'w').write('precollection')\n"
        f"threading.Event().wait({CHILD_PROCESS_BOUND_SECONDS!r})\n"
    )
    test_file = tmp_path / "test_hang.py"
    test_file.write_text(_spawn_sleeper(pid_file, inherit_pipes=True))
    seen: list[ProcessLifecycle] = []
    started = time.monotonic()
    with observe_process_lifecycle(seen.append):
        passed, output = run_generated_pytest(
            str(test_file), dict(os.environ), limit=PytestLimit(seconds=8.0, source=source)
        )
    assert 8.0 <= time.monotonic() - started < CHILD_PROCESS_BOUND_SECONDS
    assert passed is False
    assert output.startswith(message + "\n")
    assert not pid_file.exists(), "precollection must prevent the descendant from being spawned"
    (lifecycle,) = seen
    assert lifecycle.stop_reason == "watchdog_deadline"
    assert lifecycle.owned_pgid == lifecycle.child_pid
    assert lifecycle.child_reaped
    assert lifecycle.group_cleanup is not None
    assert lifecycle.group_cleanup.final.status == "absent"


class _WaitForDescendant:
    """Only the cleanup witness waits for its subject; elapsed-time tests use no observer."""

    def __init__(self, pid_file: Path):
        self.pid_file = pid_file
        self.child_pid: int | None = None
        self.descendant_pid: int | None = None

    def capture_baseline(self) -> None:
        pass

    def start(self, child_pid: int) -> None:
        self.child_pid = child_pid
        until = time.monotonic() + CHILD_PROCESS_BOUND_SECONDS
        while not self.pid_file.exists() or not self.pid_file.read_text():
            assert time.monotonic() < until, "pytest did not publish descendant readiness"
            time.sleep(0.01)
        self.descendant_pid = int(self.pid_file.read_text())
        assert os.getpgid(self.descendant_pid) == child_pid

    def stop(self, *, child_pid: int, failed: bool) -> None:
        pass


@pytest.fixture
def established_hanging_group(tmp_path, monkeypatch):
    """Keep actual supervision, but establish the cleanup subject before its first poll."""
    pid_file = tmp_path / "sleeper.pid"
    test_file = tmp_path / "test_hang.py"
    test_file.write_text(
        _spawn_sleeper(pid_file, inherit_pipes=True, reap_on_term=True)
        + f"import threading\ndef test_hangs():\n    threading.Event().wait({CHILD_PROCESS_BOUND_SECONDS!r})\n"
    )
    observer = _WaitForDescendant(pid_file)
    supervise = generated_pytest.supervise_subprocess

    def supervise_after_readiness(*args, **kwargs):
        return supervise(*args, **kwargs, observer=observer)

    monkeypatch.setattr(generated_pytest, "supervise_subprocess", supervise_after_readiness)
    try:
        yield test_file, observer
    finally:
        # Failure/mutation cleanup runs after assertions, never supplies their evidence.
        if observer.child_pid is not None:
            with suppress(ProcessLookupError):
                os.killpg(observer.child_pid, signal.SIGKILL)
            with suppress(ChildProcessError):
                os.waitpid(observer.child_pid, os.WNOHANG)


@pytest.mark.parametrize(("source", "message"), _TIMEOUT_CASES)
def test_declared_timeout_cleans_an_established_hanging_group(
    established_hanging_group, source, message
):
    """Readiness makes descendant cleanup independent of interpreter/pytest startup speed.

    The observer pauses monitoring until spawn evidence exists. This witness covers
    cleanup after establishment; the separate startup test covers the real 8-second boundary.
    """
    test_file, observer = established_hanging_group
    seen: list[ProcessLifecycle] = []
    with observe_process_lifecycle(seen.append):
        passed, output = run_generated_pytest(
            str(test_file), dict(os.environ), limit=PytestLimit(seconds=8.0, source=source)
        )
    assert passed is False
    assert output.startswith(message + "\n")
    assert observer.descendant_pid is not None, "cleanup requires a witnessed descendant"
    assert _pid_gone_or_zombie(observer.descendant_pid)
    (lifecycle,) = seen
    assert lifecycle.child_pid == lifecycle.owned_pgid == observer.child_pid
    assert lifecycle.stop_reason == "watchdog_deadline"
    assert lifecycle.child_reaped
    assert lifecycle.group_cleanup is not None
    assert lifecycle.group_cleanup.term is not None
    assert lifecycle.group_cleanup.term.status == "delivered"
    assert lifecycle.group_cleanup.final.status == "absent"


def test_nonzero_exit_fails_the_check_with_pytest_output(tmp_path):
    """Fails if a non-zero pytest exit escapes as CalledProcessError or loses output."""
    test_file = tmp_path / "test_fail.py"
    test_file.write_text(_STDERR_AT_EXIT + "def test_broken():\n    assert 1 == 2\n")
    passed, output = run_generated_pytest(
        str(test_file), dict(os.environ), limit=PytestLimit(seconds=60.0)
    )
    assert passed is False
    assert "1 failed" in output and "assert 1 == 2" in output
    assert STDERR_MARKER in output


def test_undeclared_limit_runs_unbounded_but_in_an_owned_group(tmp_path):
    """Fails if an undeclared limit is replaced by a guessed cap or loses group ownership."""
    test_file = tmp_path / "test_ok.py"
    test_file.write_text(_STDERR_AT_EXIT + "import time\ndef test_ok():\n    time.sleep(1.5)\n")
    seen: list[ProcessLifecycle] = []
    with observe_process_lifecycle(seen.append):
        passed, output = run_generated_pytest(str(test_file), dict(os.environ))
    assert passed is True and "1 passed" in output
    assert STDERR_MARKER in output
    (lifecycle,) = seen
    assert lifecycle.owned_pgid == lifecycle.child_pid
    assert lifecycle.stop_reason is None


def test_terminated_leftovers_keep_a_pass_with_output_and_warning(tmp_path):
    """Fails if leftovers flip a pass, drop the pytest output, or are not terminated."""
    pid_file = tmp_path / "daemon.pid"
    test_file = tmp_path / "test_leftover.py"
    test_file.write_text(
        _spawn_sleeper(pid_file, inherit_pipes=False) + "def test_ok():\n    pass\n"
    )
    try:
        passed, output = run_generated_pytest(
            str(test_file), dict(os.environ), limit=PytestLimit(seconds=60.0)
        )
    except ProcessSupervisionError as error:
        # A terminated grandchild left as a zombie is not certified absent;
        # that uncertainty must propagate rather than be called a pass.
        assert error.lifecycle.group_cleanup is not None
        assert error.lifecycle.group_cleanup.final.status != "absent"
        pytest.skip("host reaper left the terminated grandchild as a zombie")
    assert passed is True
    assert "1 passed" in output
    assert output.rstrip().endswith(LEFTOVER_WARNING)
    assert _pid_gone_or_zombie(int(pid_file.read_text()))
