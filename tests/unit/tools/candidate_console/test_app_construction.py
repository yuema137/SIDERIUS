"""One app snapshot without weakening standalone configuration or app freshness."""

from collections import Counter
from pathlib import Path

import pytest

from tests.unit.tools.candidate_console.test_settings_page import _client, _load
from tests.unit.tools.candidate_console.test_setups import (
    _create,
)
from tests.unit.tools.candidate_console.test_setups import (
    settings_workspace as settings_workspace,
)
from tests.unit.tools.candidate_console.test_setups import (
    workspace as workspace,
)
from tools.candidate_console.app import create_app
from tools.candidate_console.config import validate_config
from tools.candidate_console.config_errors import MissingConfigFile
from tools.candidate_console.service import CandidateConsole
from tools.candidate_console.setups import SetupStore
from tools.workflow_authoring.models import Project
from tools.workflow_authoring.templates import render_shape
from workflows.definition import ReusableTaskReferences


def _legacy_config(resolved, root: Path):
    project_root = root / "legacy"
    recovery = project_root / "recovery"
    recovery.mkdir(parents=True, mode=0o700)
    task = resolved.config.tasks[0]
    source = project_root / "workflow.py"
    source.write_text(
        render_shape(
            None, ReusableTaskReferences(manifest=task.task_manifest, data_root=task.data_root)
        )
    )
    project = Project(
        project_id="legacy",
        project_root=project_root,
        source_file=source,
        recovery_directory=recovery,
    )
    return resolved.config.model_copy(
        update={"editor_projects": (project,), "runnable_editor_projects": (project.project_id,)}
    )


def test_app_checks_each_legacy_and_registry_project_once(workspace, monkeypatch):
    """The former service constructor repeated legacy checks after app's fresh load."""
    from tools.candidate_console import service, setups

    assert _create(_client(_load(workspace))).status_code == 201
    resolved = _load(workspace)
    config = _legacy_config(resolved, workspace.parent)
    checks, stores, host_calls = [], [], []
    check = setups.check_setup_project
    load = SetupStore.load
    host = service.host_scheduling

    def checked(project, config):
        checks.append(project.project_id)
        return check(project, config)

    def loaded(cls, config, root, policy=None):
        result = load(config, root, policy)
        stores.append((root, policy, result))
        return result

    def scheduled(config):
        host_calls.append(config)
        return host(config)

    monkeypatch.setattr(setups, "check_setup_project", checked)
    monkeypatch.setattr(SetupStore, "load", classmethod(loaded))
    monkeypatch.setattr(service, "host_scheduling", scheduled)
    app = create_app(config, resolved.settings)
    console = app.state.console
    assert Counter(checks) == {"legacy": 1, "my-setup": 1}
    assert len(stores) == 1
    assert stores[0][:2] == (workspace, resolved.settings.setups_policy)
    assert console.setup_store is stores[0][2]
    assert console.setup_store.creatable
    assert console.setup_store._sha256 is not None
    assert {p.project_id for p in console.setups.projects()} == {"legacy", "my-setup"}
    assert host_calls == [console.config]


def test_app_without_settings_keeps_legacy_only_checks(workspace, monkeypatch):
    """The settings-free public entry must still validate once without a workspace."""
    from tools.candidate_console import setups

    config = _legacy_config(_load(workspace), workspace.parent)
    checked = []
    check = setups.check_setup_project

    def observe(project, config):
        checked.append(project.project_id)
        return check(project, config)

    monkeypatch.setattr(setups, "check_setup_project", observe)
    console = create_app(config).state.console
    assert checked == ["legacy"]
    assert console.setup_store.workspace is None
    assert not console.setup_store.creatable


@pytest.mark.parametrize("surface", ["config", "service", "provided", "app"])
def test_all_public_construction_paths_still_refuse_bad_legacy_source(
    workspace, monkeypatch, surface
):
    """A provided store or the private app path must not skip real path validation."""
    from tools.candidate_console import service

    resolved = _load(workspace)
    config = _legacy_config(resolved, workspace.parent)
    config.editor_projects[0].source_file.unlink()
    supplied = SetupStore(workspace, resolved.settings.setups_policy)
    monkeypatch.setattr(
        service, "host_scheduling", lambda _: pytest.fail("host read before validation")
    )
    with pytest.raises(MissingConfigFile, match=r"source file .* is missing"):
        if surface == "config":
            validate_config(config)
        elif surface == "service":
            CandidateConsole(config)
        elif surface == "provided":
            CandidateConsole(config, supplied)
        else:
            create_app(config, resolved.settings)


def test_public_service_retains_provided_store_after_real_validation(workspace):
    """The existing code-call API keeps caller store identity, policy and live entries."""
    assert _create(_client(_load(workspace))).status_code == 201
    resolved = _load(workspace)
    config = _legacy_config(resolved, workspace.parent)
    supplied = SetupStore.load(config, workspace, resolved.settings.setups_policy)
    console = CandidateConsole(config, supplied)
    assert console.config == validate_config(config)
    assert console.setup_store is supplied
    assert console.setup_store.creatable
    assert {p.project_id for p in console.setups.projects()} == {"legacy", "my-setup"}


def test_app_keeps_setup_workspace_separate_from_resource_scope(workspace):
    """App's resource validation remains legacy-context; its registry uses workspace."""
    from tools.candidate_console.settings_file import SettingsInvalid

    resolved = _load(workspace)
    task = resolved.config.tasks[0]
    task = task.model_copy(
        update={"task_read_only": (*task.task_read_only, str(workspace / "library"))}
    )
    config = resolved.config.model_copy(update={"tasks": (task, *resolved.config.tasks[1:])})
    with pytest.raises(SettingsInvalid, match="overlaps a protected console path"):
        validate_config(config, workspace=workspace)
    app = create_app(config, resolved.settings)
    assert app.state.console.setup_store.workspace == workspace
    assert app.state.console.setup_store.policy == resolved.settings.setups_policy
    assert app.state.console.config.tasks[0].task_read_only == task.task_read_only


def test_app_multifault_checks_roots_before_legacy_source(workspace, monkeypatch):
    """Fixed config-first order intentionally differs from old app's setup-first order."""
    from tools.candidate_console import service

    resolved = _load(workspace)
    config = _legacy_config(resolved, workspace.parent)
    config.editor_projects[0].source_file.unlink()
    config = config.model_copy(
        update={
            "operation_store": config.operation_store.model_copy(
                update={"preparation_roots": (str(workspace / "missing-outputs"),)}
            )
        }
    )
    monkeypatch.setattr(
        service, "host_scheduling", lambda _: pytest.fail("host read before validation")
    )
    with pytest.raises(ValueError, match="configured output roots must exist"):
        create_app(config, resolved.settings)
