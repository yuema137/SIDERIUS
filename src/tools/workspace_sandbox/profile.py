"""Explicit filesystem, network and environment declarations for one caller."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.gpu_devices import gpu_provider
from core.layout import checkout_root, package_root
from core.native_writer.models import WriterRefusal
from core.native_writer.state import WriterState, state_directory
from core.runtime_control.process_visibility import PROCESS_VISIBILITY_ENV
from tools.workspace_sandbox.visibility import CudaVisibility

# These are Linux runtime locations, not scientific or hardware policy.
SYSTEM_DIRECTORIES = tuple(Path(p) for p in ("/usr", "/bin", "/sbin", "/lib", "/lib64"))
SYSTEM_FILES = tuple(Path(p) for p in ("/etc/ld.so.cache", "/etc/localtime"))
NETWORK_FILES = tuple(
    Path(p) for p in ("/etc/resolv.conf", "/etc/hosts", "/etc/nsswitch.conf", "/etc/ssl/certs")
)
_RESERVED_ENV = {
    PROCESS_VISIBILITY_ENV,
    "HOME",
    "USER",
    "LOGNAME",
    "LNAME",
    "USERNAME",
    "PATH",
    "TMPDIR",
    "XDG_CACHE_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "LANG",
    "LC_ALL",
    "BASH_ENV",
    "ENV",
    "GCONV_PATH",
    "LOCPATH",
}


def runtime_roots() -> tuple[Path, ...]:
    """The exact active environment, base Python and editable/package source."""
    return tuple(
        sorted(
            {
                Path(sys.prefix).resolve(),
                Path(sys.base_prefix).resolve(),
                # venv may target UV's version alias, distinct from base_prefix.
                Path(getattr(sys, "_base_executable", None) or sys.executable).parent.parent,
                (checkout_root() or package_root()).resolve(),
            }
        )
    )


def _canonical_path(path: Path) -> Path:
    if not path.is_absolute() or path != path.resolve():
        raise ValueError("use a canonical absolute path without symlink aliases or '..'")
    if not path.exists():
        raise ValueError(f"declared path does not exist: {path}")
    return path


class SandboxProfile(BaseModel):
    """No credentials, scientific defaults or shell fragments are stored here."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    workspace: Path
    # The native writer's private control directory beside ``workspace``, bound
    # read-only except its pre-created lock file. Only the exact derived path is
    # accepted.
    writer_state: Path | None = None
    read_only: tuple[Path, ...] = ()
    network: bool
    devices: tuple[Path, ...] = ()
    environment_names: tuple[str, ...] = ()
    cuda_visibility: CudaVisibility | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    timeout_seconds: float = Field(gt=0, allow_inf_nan=False)

    @field_validator("workspace")
    @classmethod
    def workspace_directory(cls, path: Path) -> Path:
        path = _canonical_path(path)
        if not path.is_dir():
            raise ValueError("workspace must be an existing directory")
        return path

    @field_validator("read_only")
    @classmethod
    def read_only_paths(cls, paths: tuple[Path, ...]) -> tuple[Path, ...]:
        for path in paths:
            _canonical_path(path)
            if not (path.is_dir() or path.is_file()):
                raise ValueError("read-only inputs must be regular files or directories")
        return paths

    @field_validator("devices")
    @classmethod
    def device_paths(cls, paths: tuple[Path, ...]) -> tuple[Path, ...]:
        for path in paths:
            provider = gpu_provider(path)
            if provider is not None and not path.exists():
                raise ValueError(
                    f"GPU device {path} is not present on this machine, so the run cannot "
                    f"use that GPU; list only the {provider.node_display} nodes this machine "
                    f"has ({provider.listing_command}) or run on the machine that has it"
                )
            _canonical_path(path)
            if not path.is_relative_to("/dev") or not path.is_char_device():
                raise ValueError("devices must be explicit character-device paths under /dev")
        return paths

    @field_validator("environment_names")
    @classmethod
    def environment_keys(cls, names: tuple[str, ...]) -> tuple[str, ...]:
        for name in names:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                raise ValueError("environment_names must contain variable names only")
            if name in _RESERVED_ENV or name.startswith(("LD_", "PYTHON")):
                raise ValueError(f"environment variable is reserved by the sandbox: {name}")
        if len(set(names)) != len(names):
            raise ValueError("environment_names contains duplicates")
        return names

    @model_validator(mode="after")
    def mount_boundaries(self) -> SandboxProfile:
        validate_mount_boundaries(self.workspace, self.read_only)
        if self.writer_state is not None:
            validate_writer_state(self.workspace, self.writer_state, self.read_only)
        return self


def validate_writer_state(workspace: Path, path: Path, read_only: tuple[Path, ...]) -> None:
    """Accept only the prepared private writer directory derived from ``workspace``.

    The directory is bound read-only and its ``writer.lock`` is bound on top, so
    the lock must already exist: a sandboxed entry cannot create it.
    """
    if path != state_directory(workspace):
        raise ValueError("writer_state must be the workspace's native writer control directory")
    try:
        # Same no-follow owner/mode checks as the writer: 0700 directory and a
        # private single-link regular lock file.
        state = WriterState(workspace, create=False)
        try:
            os.close(state.open_lock(create=False))
        finally:
            state.close()
    except (OSError, WriterRefusal) as error:
        raise ValueError(
            f"writer_state is not a prepared private directory with its lock: {path}"
        ) from error
    for item in read_only:
        if item.is_relative_to(path) or path.is_relative_to(item):
            raise ValueError(f"read-only path overlaps the writer state directory: {item}")


def validate_mount_boundaries(workspace: Path, read_only: tuple[Path, ...]) -> None:
    """Check mount relationships without requiring a future workspace to exist."""
    control_roots = tuple(Path(p) for p in ("/proc", "/dev", "/sandbox-home"))
    for path in (workspace, *read_only):
        if path in (Path("/"), Path("/tmp"), Path("/etc"), Path("/home")):
            raise ValueError(f"declare a specific project/resource path, not {path}")
        if any(path.is_relative_to(root) for root in control_roots):
            raise ValueError(f"path conflicts with sandbox control mounts: {path}")
    if workspace.is_relative_to("/sys"):
        raise ValueError("workspace cannot overlap read-only hardware metadata")
    for root in (*runtime_roots(), *SYSTEM_DIRECTORIES, Path("/etc")):
        if workspace.is_relative_to(root) or root.is_relative_to(workspace):
            raise ValueError(f"workspace overlaps the protected runtime: {root}")
    for path in read_only:
        if workspace.is_relative_to(path):
            raise ValueError("workspace cannot be inside or equal to a read-only root")
