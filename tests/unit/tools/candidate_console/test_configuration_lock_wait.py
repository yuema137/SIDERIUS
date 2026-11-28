"""Real configuration holders cause bounded busy without bypassing CAS or exclusion."""

import select
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.helpers.process_bounds import CHILD_PROCESS_BOUND_SECONDS, host_time_unit
from tests.unit.tools.candidate_console.test_settings_page import _client, _load, workspace
from tools.candidate_console import configuration_lock
from tools.candidate_console.add_task import AddTaskBusy, AddTaskRefused, TaskPlan, publish_task
from tools.candidate_console.settings_library import LibraryUpload
from tools.candidate_console.settings_service import ConsoleSettings, SettingsRefusal
from tools.candidate_console.settings_views import SettingsWrite
from tools.candidate_console.setups import registry_path

_HOLDER = """
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
print('held', flush=True)
sys.stdin.readline()
os.close(fd)
"""


@contextmanager
def _file_holder(path: Path) -> Iterator[None]:
    sibling = path.with_name("." + path.name + ".lock")
    process = subprocess.Popen(
        [sys.executable, "-c", _HOLDER, str(sibling)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        assert select.select([process.stdout], [], [], CHILD_PROCESS_BOUND_SECONDS)[0]
        assert process.stdout.readline().strip() == "held"
        yield
    finally:
        try:
            _, error = process.communicate("release\n", timeout=CHILD_PROCESS_BOUND_SECONDS)
            assert process.returncode == 0, error
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


def _attempt(call):
    done, outcomes = threading.Event(), []

    def run():
        try:
            outcomes.append(call())
        except BaseException as error:
            outcomes.append(error)
        finally:
            done.set()

    thread = threading.Thread(target=run)
    thread.start()
    return thread, done, outcomes


@pytest.fixture(scope="module")
def wait_unit():
    return host_time_unit()


@pytest.fixture(autouse=True)
def short_wait_policy(monkeypatch, wait_unit):
    monkeypatch.setattr(configuration_lock, "WAIT_SECONDS", wait_unit)


def _request(resolved):
    context = resolved.settings
    return SettingsWrite(expected_sha256=context.settings_sha256, settings=context.settings)


@pytest.mark.parametrize("writer", ["settings", "setup", "add_task"])
def test_live_file_holder_busy_preserves_target_then_fresh_cas_succeeds(
    writer, workspace, wait_unit
):
    """Holding the lock through the refusal prevents a false success due to a release race."""
    resolved = _load(workspace)
    api = _client(resolved)
    if writer == "settings":
        path = workspace / "settings/global_settings.json"
        body = _request(resolved).model_dump(mode="json")

        def call():
            return api.put("/api/settings", json=body)
    elif writer == "setup":
        path = registry_path(workspace)

        def call():
            return api.post("/api/tasks/synthetic/setups", json={"label": "Busy"})
    else:
        path = workspace / "settings/console.json"
        old = path.read_bytes()
        plan = TaskPlan(path, old, {}, old + b"\n", workspace)

        def call():
            return publish_task(plan)

    original = path.read_bytes() if path.exists() else None
    projects = set((workspace / "projects").iterdir())
    with _file_holder(path):
        inode = path.with_name("." + path.name + ".lock").stat().st_ino
        thread, done, outcomes = _attempt(call)
        completed_while_held = done.wait(4 * wait_unit)
        during = path.read_bytes() if path.exists() else None
        during_projects = set((workspace / "projects").iterdir())
    thread.join(CHILD_PROCESS_BOUND_SECONDS)
    assert not thread.is_alive()
    assert completed_while_held, "writer did not return while the cooperating holder remained live"
    assert during == original and during_projects == projects
    assert path.with_name("." + path.name + ".lock").stat().st_ino == inode
    result = outcomes[0]
    if writer == "add_task":
        assert isinstance(result, AddTaskBusy) and result.code == "configuration_busy"
        # A released predecessor changed the bytes: old CAS must still refuse.
        path.write_bytes(old + b" ")
        with pytest.raises(AddTaskRefused, match="changed since"):
            publish_task(plan)
        publish_task(TaskPlan(path, path.read_bytes(), {}, old + b"\n", workspace))
        assert path.read_bytes() == old + b"\n"
    else:
        assert result.status_code == 409, result.text
        assert result.json()["error"]["code"] == "configuration_busy"
        assert "retry" in result.json()["error"]["message"]
        accepted = call()
        assert accepted.status_code == (200 if writer == "settings" else 201), accepted.text


@pytest.mark.parametrize("operation", ["write", "upload", "entries"])
def test_other_thread_is_bounded_and_busy_projection_is_typed(operation, workspace, wait_unit):
    resolved = _load(workspace)
    api = _client(resolved)
    settings = ConsoleSettings(resolved.config, resolved.settings)
    if operation == "entries":
        lock = api.app.state.console.setup_store._lock

        def call():
            return api.get("/api/tasks/synthetic/setups")
    elif operation == "upload":
        lock = settings._lock

        def call():
            return settings.upload(
                LibraryUpload(kind="advice", label="Busy", content='{"propose":"x"}')
            )
    else:
        lock = settings._lock

        def call():
            return settings.write(_request(resolved))

    # Main and contender are distinct threads even for the reentrant setup lock.
    with lock:
        thread, done, outcomes = _attempt(call)
        completed_while_held = done.wait(4 * wait_unit)
    thread.join(CHILD_PROCESS_BOUND_SECONDS)
    assert not thread.is_alive() and completed_while_held
    result = outcomes[0]
    if operation == "entries":
        assert result.status_code == 409, result.text
        assert result.json()["error"]["code"] == "configuration_busy"
    else:
        assert isinstance(result, SettingsRefusal)
        assert (result.status, result.code) == (409, "configuration_busy")


def test_settings_thread_and_file_waits_share_one_admission_budget(
    workspace, monkeypatch, wait_unit
):
    """A thread wait consumes the very same deadline later passed to actual flock."""
    import tools.candidate_console.files as files
    import tools.candidate_console.settings_service as service

    monkeypatch.setattr(configuration_lock, "WAIT_SECONDS", 4 * wait_unit)
    resolved = _load(workspace)
    settings = ConsoleSettings(resolved.config, resolved.settings)
    path = workspace / "settings/global_settings.json"
    entering_thread = threading.Event()
    observed = {}
    real_thread, real_file = service.thread_lock, files.acquire_file_lock

    @contextmanager
    def thread_wait(lock, *, deadline=None):
        observed["thread_deadline"] = deadline
        entering_thread.set()
        with real_thread(lock, deadline=deadline):
            yield

    def file_wait(descriptor, *, deadline):
        observed["file_deadline"] = deadline
        observed["remaining_at_file"] = deadline - time.monotonic()
        return real_file(descriptor, deadline=deadline)

    monkeypatch.setattr(service, "thread_lock", thread_wait)
    monkeypatch.setattr(files, "acquire_file_lock", file_wait)
    original = path.read_bytes()
    with _file_holder(path):
        with settings._lock:
            thread, done, outcomes = _attempt(lambda: settings.write(_request(resolved)))
            assert entering_thread.wait(CHILD_PROCESS_BOUND_SECONDS)
            # Controlled contention, not a readiness guess: the contender has
            # announced its deadline and cannot acquire this held thread lock.
            assert not done.wait(wait_unit)
        completed_while_held = done.wait(6 * wait_unit)
        during = path.read_bytes()
    thread.join(CHILD_PROCESS_BOUND_SECONDS)
    assert not thread.is_alive() and completed_while_held
    assert isinstance(outcomes[0], SettingsRefusal) and outcomes[0].code == "configuration_busy"
    assert observed["thread_deadline"] == observed["file_deadline"]
    assert 0 < observed["remaining_at_file"] < 3.5 * wait_unit
    assert during == original


def test_add_task_cli_reports_busy_as_retryable_refusal(workspace, monkeypatch, capsys, wait_unit):
    from tools.candidate_console import add_task

    path = workspace / "settings/console.json"
    original = path.read_bytes()
    plan = TaskPlan(path, original, {}, original + b"\n", workspace)
    # Planning is independent of publication; drive the actual CLI error mapping
    # and real publisher under a separate live process's stable lock.
    monkeypatch.setattr(add_task, "plan_task", lambda request: plan)
    with _file_holder(path):
        thread, done, outcomes = _attempt(
            lambda: add_task.run_command(["--config", str(path), "--manifest", "unused.json"])
        )
        completed_while_held = done.wait(4 * wait_unit)
        during = path.read_bytes()
    thread.join(CHILD_PROCESS_BOUND_SECONDS)
    assert not thread.is_alive() and completed_while_held
    assert outcomes == [(2, None)]
    error = capsys.readouterr().err
    assert "add-task refused" in error and "configuration is busy" in error and "retry" in error
    assert "could not be written" not in error
    assert during == original
