"""Build a bubblewrap invocation; values are passed via env, never argv."""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from core.runtime_control.process_visibility import PROCESS_VISIBILITY_ENV
from core.subprocess_env import CUDA_VISIBLE_DEVICES_ENV_VAR
from tools.workspace_sandbox.gpu import passthrough
from tools.workspace_sandbox.profile import (
    NETWORK_FILES,
    SYSTEM_DIRECTORIES,
    SYSTEM_FILES,
    SandboxProfile,
    runtime_roots,
)


class SandboxUnavailable(RuntimeError):
    """The explicitly requested execution boundary cannot be established."""


def child_environment(profile: SandboxProfile, source: Mapping[str, str]) -> dict[str, str]:
    names = tuple(
        name
        for name in profile.environment_names
        if profile.cuda_visibility is None or name != CUDA_VISIBLE_DEVICES_ENV_VAR
    )
    missing = [name for name in names if not source.get(name)]
    if missing:
        raise SandboxUnavailable("export required environment variable(s): " + ", ".join(missing))
    env = {name: source[name] for name in names}
    env.update(
        {
            "HOME": "/sandbox-home",
            PROCESS_VISIBILITY_ENV: "namespace_limited",
            # getpass users (including PyTorch cache setup) need an identity
            # without exposing the host's account database.
            "USER": "siderius",
            "LOGNAME": "siderius",
            "TMPDIR": "/tmp",
            "XDG_CACHE_HOME": "/sandbox-home/cache",
            "XDG_CONFIG_HOME": "/sandbox-home/config",
            "XDG_DATA_HOME": "/sandbox-home/data",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin",
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    return profile.cuda_visibility.apply(env) if profile.cuda_visibility is not None else env


def command_prefix(profile: SandboxProfile) -> list[str]:
    if sys.platform != "linux":
        raise SandboxUnavailable("workspace sandbox requires Linux with bubblewrap")
    executable = shutil.which("bwrap")
    if executable is None:
        raise SandboxUnavailable(
            "install bubblewrap (bwrap) and enable user namespaces on this host"
        )
    args = [executable, "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL"]
    if profile.network:
        args.append("--share-net")
    args.extend(["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/sandbox-home"])
    for path in (*SYSTEM_DIRECTORIES, *SYSTEM_FILES, *(NETWORK_FILES if profile.network else ())):
        if path.exists():
            args.extend(["--ro-bind", str(path), str(path)])
    # Preserve original paths for pyvenv.cfg, editable .pth and UV Python symlinks.
    # System /bin and /lib symlinks are handled only in the known runtime list.
    for root in runtime_roots():
        args.extend(["--ro-bind", str(root), str(root)])
    args.extend(["--bind", str(profile.workspace), str(profile.workspace)])
    if profile.writer_state is not None:
        # The directory is read-only, so sandboxed code cannot unlink, rename or
        # replace the host's pre-created writer.lock or create files beside it (the
        # workspace parent is read-only too). Only the lock file itself is writable:
        # NFS/SMB emulate flock with fcntl locks, which need a writable descriptor.
        state, lock = str(profile.writer_state), str(profile.writer_state / "writer.lock")
        args.extend(["--ro-bind", state, state, "--bind", lock, lock])
    # A declared GPU node adds its provider's read-only runtime paths and present
    # companion nodes (tools.workspace_sandbox.gpu); without one the argv is unchanged.
    gpu_read_only, gpu_devices = passthrough(profile.devices)
    read_only = set(profile.read_only) | set(gpu_read_only)
    # Freeze declared task/config descendants after the writable project mount.
    for path in sorted(read_only, key=lambda p: (len(p.parts), str(p))):
        args.extend(["--ro-bind", str(path), str(path)])
    for path in (*profile.devices, *gpu_devices):
        args.extend(["--dev-bind", str(path), str(path)])
    args.extend(["--remount-ro", "/", "--chdir", str(profile.workspace)])
    return args


def build_command(profile: SandboxProfile, argv: Sequence[str]) -> tuple[list[str], dict[str, str]]:
    if not argv or not argv[0] or any("\0" in value for value in argv):
        raise ValueError("supply a nonempty command after --, without NUL characters")
    # Revalidate at use time: parsed paths may have changed since the profile was read.
    profile = SandboxProfile.model_validate(profile.model_dump())
    env = child_environment(profile, os.environ)
    return [*command_prefix(profile), "--", *argv], env
