"""Directory-policy extraction: real caller forms and unchanged read-only data scope."""

import os
import runpy
import sys
from pathlib import Path

import pytest

from tools.candidate_console import workspace
from tools.candidate_console.config import load_console


@pytest.mark.parametrize(
    "mode,expected", [(0o700, "present"), (0o755, "present"), (0o770, "not_owner")]
)
def test_readiness_root_uses_directory_policy(tmp_path, mode, expected):
    config = workspace.init_workspace(str(tmp_path))
    resolved = load_console(str(config))
    root = config.parent.parent
    root.chmod(mode)
    try:
        ready = workspace.workspace_readiness(resolved)
    finally:
        root.chmod(0o700)
    assert ready is not None and ready.workspace_status == expected
    assert ready.ready == (expected == "present")


def test_readiness_refuses_foreign_root_and_uid_precedes_mode(tmp_path, monkeypatch):
    config = workspace.init_workspace(str(tmp_path))
    resolved = load_console(str(config))
    root = config.parent.parent
    root.chmod(0o770)
    identity = root.stat()
    original = os.fstat

    def foreign(descriptor):
        metadata = original(descriptor)
        if (metadata.st_dev, metadata.st_ino) == (identity.st_dev, identity.st_ino):
            fields = list(metadata)
            fields[4] = os.getuid() + 1
            return os.stat_result(fields)
        return metadata

    monkeypatch.setattr(os, "fstat", foreign)
    try:
        ready = workspace.workspace_readiness(resolved)
        with workspace._open_directory(root) as descriptor:
            assert workspace.directory_ownership_issue(os.fstat(descriptor)) == "foreign_owner"
    finally:
        root.chmod(0o700)
    assert ready is not None and ready.workspace_status == "not_owner" and not ready.ready


def test_readiness_refuses_an_owned_child_with_shared_write(tmp_path):
    config = workspace.init_workspace(str(tmp_path))
    resolved = load_console(str(config))
    child = config.parent.parent / "projects"
    child.chmod(0o770)
    try:
        ready = workspace.workspace_readiness(resolved)
    finally:
        child.chmod(0o700)
    assert ready is not None and ready.workspace_status == "present" and not ready.ready
    assert {entry.name: entry.status for entry in ready.entries}["projects"] == "not_owner"


@pytest.mark.parametrize("consumer", ["owned", "status", "child", "parent", "fetch"])
def test_each_consumer_uses_the_shared_policy(tmp_path, monkeypatch, consumer):
    """A changed policy reaches each bool/status/refusal seam, not an unused helper."""
    root = tmp_path / "safe"
    root.mkdir(mode=0o700)
    (root / "child").mkdir(mode=0o700)
    monkeypatch.setattr(workspace, "directory_ownership_issue", lambda metadata: "shared_write")
    with workspace._open_directory(root) as descriptor:
        if consumer == "owned":
            assert not workspace._owned(descriptor)
        elif consumer == "status":
            assert workspace._status(descriptor, "child") == "not_owner"
            assert workspace._status(descriptor, "child", owned=False) == "present"
        elif consumer == "child":
            with pytest.raises(workspace.WorkspaceRefused, match="group/other write"):
                workspace.ensure_owned_directory(descriptor, "child", "child")
        elif consumer == "parent":
            with pytest.raises(workspace.WorkspaceRefused, match="writable by group or others"):
                workspace._require_private_parent(descriptor, root)
        else:
            # Load the actual script without running its CLI; preserve its process globals.
            # Fresh bundle subprocess tests separately exercise the bootstrap/shadow boundary.
            monkeypatch.setattr(sys, "path", list(sys.path))
            monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
            script = Path(__file__).resolve().parents[4] / "examples/console_bundle/fetch_data.py"
            module = runpy.run_path(str(script))
            with pytest.raises(module["FetchRefused"], match="owned by you and not writable"):
                module["_refuse_unsafe"](descriptor, "workspace")
