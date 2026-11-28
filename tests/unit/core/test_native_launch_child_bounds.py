"""Synthetic protocol waits end themselves, before the test parent must clean up."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from core.runtime_control.inference_startup import InferenceStartupMessage, read_message
from core.runtime_control.process_group import observe_group, terminate_observed_group
from tests.helpers.inference_startup import startup_fixture
from tests.helpers.native_launch_children import handshake_child_source, training_child_source
from tests.helpers.process_bounds import CHILD_PROCESS_BOUND_SECONDS, host_time_unit
from tests.unit.core.test_checkpoint_inference_measurement import bound_spec as bound_spec


@pytest.fixture(scope="module")
def protocol_wait_seconds() -> float:
    return host_time_unit()


@contextmanager
def owned_child(argv: list[str]) -> Iterator[subprocess.Popen[str]]:
    child = subprocess.Popen(
        [sys.executable, "-c", *argv],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        yield child
    finally:
        # Assertion/communication failures must not leave the deliberately waiting child.
        cleanup = terminate_observed_group(
            child.pid, grace_seconds=0.1, poll_seconds=0.01, child=child
        )
        child.wait(timeout=CHILD_PROCESS_BOUND_SECONDS)
        for pipe in (child.stdout, child.stderr):
            if pipe is not None:
                pipe.close()
        assert cleanup.final.status == "absent"


def test_missing_authorization_ends_the_child_without_a_parent_watchdog(
    tmp_path, bound_spec, protocol_wait_seconds
):
    startup, _, _ = startup_fixture(tmp_path, bound_spec)
    with owned_child(
        [handshake_child_source(wait_seconds=protocol_wait_seconds), str(startup.path.parent), "ok"]
    ) as child:
        stdout, stderr = child.communicate(timeout=CHILD_PROCESS_BOUND_SECONDS)
        loaded = read_message(startup.path.parent / "loaded.json", InferenceStartupMessage, 1024**2)
        assert loaded.child_pid == child.pid, "the child must reach the actual protocol first"
        assert child.returncode != 0
        assert "timed out waiting for authorization" in stderr
        assert not stdout
        assert not (startup.path.parent / "consumed.json").exists()
        assert not (startup.path.parent / "forward-marker").exists()
        assert observe_group(child.pid).status == "absent", "absence must precede cleanup"


@pytest.mark.parametrize("writer_present", [False, True], ids=["no-writer-eof", "no-token"])
def test_observation_fifo_open_and_read_are_bounded(
    tmp_path: Path, protocol_wait_seconds: float, writer_present: bool
) -> None:
    gate, marker = tmp_path / "gate", tmp_path / "forward-marker"
    os.mkfifo(gate)
    writer = os.open(gate, os.O_RDWR | os.O_NONBLOCK) if writer_present else None
    try:
        with owned_child(
            [training_child_source(wait_seconds=protocol_wait_seconds), str(marker), str(gate)]
        ) as child:
            stdout, stderr = child.communicate(timeout=CHILD_PROCESS_BOUND_SECONDS)
            assert child.returncode != 0
            # This wording comes from the read loop after a real FIFO open, not import expiry.
            assert "timed out waiting for observation barrier token" in stderr
            assert not stdout
            assert not marker.exists(), "EOF is not the required b'1' observation token"
            assert observe_group(child.pid).status == "absent"
    finally:
        if writer is not None:
            os.close(writer)
