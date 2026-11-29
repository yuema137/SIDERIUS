"""Only audited directory-owner guidance crosses these two HTTP refusal boundaries."""

import os
import stat
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from tests.unit.tools.candidate_console.test_settings_export import _export, exported
from tests.unit.tools.candidate_console.test_settings_page import _client, _load
from tests.unit.tools.candidate_console.test_settings_page import workspace as settings_workspace
from tests.unit.tools.candidate_console.test_setups import _create
from tests.unit.tools.candidate_console.test_setups import workspace as setup_workspace
from tools.candidate_console import workspace as workspace_owner

SECRET = "private-directory-cause-sentinel"


def _route(request, adapter: str) -> tuple[Path, str, Callable[[], httpx.Response]]:
    if adapter == "setup":
        root = request.getfixturevalue("setup_workspace")
        api = _client(_load(root))
        return root, "projects", lambda: _create(api)
    root, source = request.getfixturevalue("exported")
    api = _client(_load(root))
    return root, "exported_configs", lambda: _export(api, source)


def _refused_target(root: Path, name: str, cause: str, monkeypatch) -> tuple[Path, list[int]]:
    target = root / name
    if target.exists():
        target.rmdir()
    if cause == "type":
        target.write_bytes(b"existing file remains unchanged")
    else:
        target.mkdir(mode=0o770)
        target.chmod(0o770)
    metadata = target.stat()
    real_fstat = os.fstat
    opened = []

    def observe(descriptor):
        value = real_fstat(descriptor)
        if (value.st_dev, value.st_ino) == (metadata.st_dev, metadata.st_ino):
            opened.append(descriptor)
            if cause == "owner":
                fields = list(value)
                fields[4] = os.getuid() + 1  # Metadata substitution, not an actual chown.
                return os.stat_result(fields)
        return value

    monkeypatch.setattr(os, "fstat", observe)
    return target, opened


@pytest.mark.parametrize("adapter", ["setup", "export"])
@pytest.mark.parametrize("cause", ["mode", "owner", "type"])
def test_directory_refusal_http_preserves_owned_cause(request, monkeypatch, adapter, cause):
    root, name, submit = _route(request, adapter)
    target, opened = _refused_target(root, name, cause, monkeypatch)
    before = target.stat()
    registry = root / "settings/experiment_setups.json"
    registry_before = registry.read_bytes() if registry.exists() else None
    response = submit()
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "unavailable"
    expected = {
        "mode": f"{name} must not have group/other write permissions",
        "owner": f"{name} is owned by uid {os.getuid() + 1}, not you; choose a folder you own",
        "type": f"{name} must be a directory, not a symlink or file",
    }[cause]
    assert error["message"] == expected + ("; nothing was created" if adapter == "setup" else "")
    assert "chmod" not in response.text and str(root) not in response.text
    assert stat.S_IMODE(target.stat().st_mode) == stat.S_IMODE(before.st_mode)
    assert (registry.read_bytes() if registry.exists() else None) == registry_before
    if cause == "type":
        assert target.read_bytes() == b"existing file remains unchanged"
    else:
        assert list(target.iterdir()) == []
        assert opened  # The actual opened inode reached the shared ownership owner.
        for descriptor in opened:
            with pytest.raises(OSError):
                os.fstat(descriptor)  # Refusal closed the actual child, not an unrelated FD.


@pytest.mark.parametrize("adapter", ["setup", "export"])
def test_directory_refusal_never_renders_nested_cause(request, monkeypatch, adapter):
    root, name, submit = _route(request, adapter)
    _refused_target(root, name, "mode", monkeypatch)
    original = workspace_owner.ensure_owned_directory

    def nested(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except workspace_owner.WorkspaceRefused as error:
            raise error from ValueError(SECRET)

    monkeypatch.setattr(workspace_owner, "ensure_owned_directory", nested)
    response = submit()
    assert response.status_code == 409
    assert (
        f"{name} must not have group/other write permissions" in response.json()["error"]["message"]
    )
    assert SECRET not in response.text and "ValueError" not in response.text


@pytest.mark.parametrize(
    "adapter,kind", [("setup", OSError), ("export", OSError), ("export", ValueError)]
)
def test_untrusted_directory_errors_remain_private(request, monkeypatch, adapter, kind):
    root, name, submit = _route(request, adapter)

    def fail(*args, **kwargs):
        raise kind(SECRET)

    monkeypatch.setattr(workspace_owner, "ensure_owned_directory", fail)
    response = submit()
    assert response.status_code == 409 and response.json()["error"]["code"] == "unavailable"
    assert SECRET not in response.text and kind.__name__ not in response.text
    assert response.json()["error"]["message"] == (
        "projects/ is unavailable, linked or not yours; nothing was created"
        if adapter == "setup"
        else "exported_configs is unavailable, linked or not yours"
    )
    assert not (root / name / ("my-setup" if adapter == "setup" else "my-export")).exists()


def test_setup_materialize_does_not_reclassify_other_value_errors(setup_workspace, monkeypatch):
    from tools.candidate_console.setups import _materialize

    registry = _client(_load(setup_workspace)).app.state.console.setups

    def fail(*args, **kwargs):
        raise ValueError(SECRET)

    monkeypatch.setattr(workspace_owner, "ensure_owned_directory", fail)
    with pytest.raises(ValueError, match=SECRET):
        _materialize(setup_workspace, "unused", registry, b"unused source")
    assert list((setup_workspace / "projects").iterdir()) == []
