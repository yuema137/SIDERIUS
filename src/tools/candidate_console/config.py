"""Validate inert operator resources without composing tasks or constructing clients."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from core.runtime_control.budget_intake import HostBudgetFileError, load_host_budget_file
from tools.candidate_operations.host_ledger import HostScheduling, ledger_directory
from tools.candidate_operations.models import OperationFailure

from .config_errors import MissingConfigFile
from .error_messages import console_error_message
from .files import canonical, config_bytes, credential_values, require_owner_only_file, token
from .models import ConsoleConfig
from .settings_models import ExperimentSetupsPolicy, ResolvedConsole

if TYPE_CHECKING:
    from .setups import SetupStore


@dataclass(frozen=True)
class _ConsoleConstruction:
    config: ConsoleConfig
    setup_store: SetupStore


def validate_config(
    config: ConsoleConfig, *, workspace: Path | None = None, credential_metadata_only: bool = False
) -> ConsoleConfig:
    """Validate inert facts; ``workspace`` adds its settings and library to protected paths."""
    return _validated_construction(
        config,
        resource_workspace=workspace,
        setup_workspace=workspace,
        credential_metadata_only=credential_metadata_only,
    ).config


def _validated_construction(
    config: ConsoleConfig,
    *,
    resource_workspace: Path | None = None,
    setup_workspace: Path | None = None,
    setup_policy: ExperimentSetupsPolicy | None = None,
    credential_metadata_only: bool = False,
) -> _ConsoleConstruction:
    """Validate one construction and retain the exact setup snapshot it checked."""
    from tools.candidate_prepare.admission import validate_read_only_exclusion

    from .package_mounts import check_package_mounts
    from .settings_file import SettingsInvalid, protected_paths
    from .setups import SetupStore

    config = ConsoleConfig.model_validate_json(config.model_dump_json())
    store = config.operation_store
    canonical(store.state_root)
    for root in (*store.preparation_roots, *store.candidate_roots):
        if not canonical(root).is_dir():
            raise ValueError("configured output roots must exist")
    # Every experiment setup (legacy editor_projects and registry entries) is read
    # through the one registry; an ID collision or unknown task fails here.
    setup_store = SetupStore.load(config, setup_workspace, setup_policy)
    for task in config.tasks:
        for root, allowed in (
            (task.preparation_root, store.preparation_roots),
            (task.candidate_root, store.candidate_roots),
        ):
            path = canonical(root)
            if not path.is_dir() or not any(
                path.is_relative_to(Path(parent)) for parent in allowed
            ):
                raise ValueError("task output root is outside operation store roots")
        if task.reusable_runs_root is not None:
            path = canonical(task.reusable_runs_root)
            state = canonical(store.state_root)
            if (
                not path.is_dir()
                or any(
                    not any(path.is_relative_to(canonical(parent)) for parent in roots)
                    for roots in (store.preparation_roots, store.candidate_roots)
                )
                or path.is_relative_to(state)
                or state.is_relative_to(path)
            ):
                raise ValueError(
                    "reusable runs root must be separate from state and within both output scopes"
                )
        if not canonical(task.data_root).is_dir():
            raise ValueError("configured data root must exist")
        protected = protected_paths(config, resource_workspace)
        for label, paths in (
            (f"data folder for task {task.task_id}", (task.data_root,)),
            (f"read-only dependency of task {task.task_id}", task.task_read_only),
        ):
            try:
                validate_read_only_exclusion(tuple(map(Path, paths)), protected)
            except ValueError:
                raise SettingsInvalid(f"{label} overlaps a protected console path") from None
        for field in ("task_manifest", "llm_config_file"):
            name = getattr(task, field)
            path = canonical(name)
            if not path.exists():
                raise MissingConfigFile(f"task {task.task_id}", field, name)
            if not path.is_file():
                raise ValueError("configured resource must be a file")
        for name in task.task_read_only:
            if not canonical(name).exists():
                raise ValueError("configured dependency must exist")
        # Every file the manifest references must be visible inside the run sandbox.
        check_package_mounts(task)
    for choice in config.native_chain_choices:
        request = choice.request
        for path in (request.capture_path, request.envelope, *request.read_only, *request.devices):
            canonical(path)
    candidate_roots = tuple(canonical(root) for root in store.candidate_roots)
    for example in config.recorded_examples:
        workspace = canonical(example.workspace)
        if not workspace.is_dir() or not any(
            workspace != root and workspace.is_relative_to(root) for root in candidate_roots
        ):
            raise ValueError("recorded example workspace must be inside a candidate root")
    token(config.auth_token_file)
    if config.credential_file is not None:
        # Validate private file facts and JSON/dotenv shape, without selecting/printing values.
        if credential_metadata_only:
            require_owner_only_file(config.credential_file)
        else:
            credential_values(config.credential_file)
    return _ConsoleConstruction(config, setup_store)


def host_scheduling(config: ConsoleConfig) -> HostScheduling | None:
    """Load the configured host ledger once (B3-4c); ``None`` keeps every launch serial.

    The directory must already exist with owned mode 0700 (``ledger_directory``);
    the budget file must be a canonical absolute path like the ledger root and is
    read only through ``load_host_budget_file``. Either failure stops the console
    from starting rather than launching unbudgeted.
    """
    selection = config.host_ledger
    if selection is None:
        return None
    try:
        ledger_directory(selection.ledger_root)
        # Canonical like the ledger root: never resolved against the console's cwd.
        budget = load_host_budget_file(canonical(selection.budget_file))
    except (OperationFailure, HostBudgetFileError) as error:
        raise ValueError(
            f"configured host ledger is unusable: {console_error_message(error)} "
            "Check host_ledger.ledger_root and host_ledger.budget_file."
        ) from None
    return HostScheduling(ledger_root=selection.ledger_root, budget=budget)


def load_config(path: str) -> ConsoleConfig:
    return validate_config(ConsoleConfig.model_validate_json(config_bytes(path)))


def load_console(path: str, *, credential_metadata_only: bool = False) -> ResolvedConsole:
    """Resolve and validate; init checks credential metadata without reading values."""
    from .workspace import resolve_console

    resolved = resolve_console(config_bytes(path))
    context = replace(resolved.settings, console_path=canonical(path))
    return validate_resolved(
        ResolvedConsole(resolved.config, context), credential_metadata_only=credential_metadata_only
    )


def validate_resolved(
    resolved: ResolvedConsole, *, credential_metadata_only: bool = False
) -> ResolvedConsole:
    """``validate_config`` with workspace protection, then settings certification."""
    from .settings_file import validate_settings

    config = validate_config(
        resolved.config,
        workspace=resolved.settings.workspace_root,
        credential_metadata_only=credential_metadata_only,
    )
    resolved = ResolvedConsole(config, resolved.settings)
    validate_settings(resolved)
    return resolved
