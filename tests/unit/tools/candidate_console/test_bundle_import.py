"""``add-task --from-bundle``: verified copy, task registration and the first setup."""

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from uuid import uuid4

import pytest

from tools.candidate_console.config import load_console
from tools.candidate_console.reusable_preparation import NewRunSelection, ReusablePreparation
from tools.candidate_console.service import CandidateConsole
from tools.candidate_console.setups import SetupStore
from tools.candidate_console.workspace import init_workspace
from tools.release.build_example_bundle import build
from tools.workflow_authoring.templates import render_shape
from workflows.definition import ReusableTaskReferences

SETUP_ID = "quickstart-research-loop"


def _main(monkeypatch, capsys, *argv):
    from tools.candidate_console.__main__ import main

    monkeypatch.setattr(sys, "argv", ["candidate_console", *argv])
    code = main()
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.fixture(scope="module")
def bundle_zip(tmp_path_factory) -> Path:
    return build(tmp_path_factory.mktemp("zip"), "0.0.0")


@pytest.fixture
def bundle(bundle_zip, tmp_path) -> Path:
    """The release zip unpacked as a user would."""
    with zipfile.ZipFile(bundle_zip) as archive:
        archive.extractall(tmp_path / "download")
    (top,) = (tmp_path / "download").iterdir()
    return top


@pytest.fixture
def workspace(tmp_path) -> tuple[Path, Path]:
    parent = tmp_path / "project"
    parent.mkdir(mode=0o700)
    config = init_workspace(str(parent))
    return config.parent.parent, config


def _fetch(bundle: Path, root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(bundle / "fetch_data.py"), "--workspace", str(root)],
        capture_output=True,
        text=True,
        timeout=120,
    )


def _import(monkeypatch, capsys, config: Path, bundle: Path, *extra):
    return _main(
        monkeypatch,
        capsys,
        "add-task",
        "--config",
        str(config),
        "--from-bundle",
        str(bundle),
        *extra,
    )


def test_from_bundle_registers_the_task_and_creates_the_setup_and_check_passes(
    bundle, workspace, monkeypatch, capsys
):
    """Defect: the imported package, its task entry or its first setup is incomplete.

    Fails if fetch_data does not write private hash-checked shards into
    ``data/quickstart``, if the package is not copied privately to
    ``tasks/quickstart``, if the task entry does not point at it with the
    bundle's label, if no registry setup bound to the task is created from the
    descriptor's template through the template owner, or if the follow-up check
    (exit 0 of the command) fails.
    """
    root, config = workspace
    fetched = _fetch(bundle, root)
    assert fetched.returncode == 0, fetched.stderr
    data = root / "data" / "quickstart"
    assert stat.S_IMODE(data.stat().st_mode) == 0o700
    shards = sorted(data.iterdir())
    assert [p.name for p in shards] == [f"shard_{i:04d}.csv" for i in range(4)]
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in shards)
    assert not list(bundle.rglob("__pycache__"))  # the verified bundle stays unchanged

    code, out, err = _import(monkeypatch, capsys, config, bundle)
    assert code == 0, err
    assert "Restart the console to load the new task." in out
    package = root / "tasks" / "quickstart"
    copied = sorted(p.relative_to(package).as_posix() for p in package.rglob("*") if p.is_file())
    assert copied == sorted(
        p.relative_to(bundle / "task").as_posix()
        for p in (bundle / "task").rglob("*")
        if p.is_file()
    )
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in package.rglob("*") if p.is_file())
    (entry,) = json.loads(config.read_text())["tasks"]
    assert entry["task_id"] == "quickstart"
    assert entry["label"] == "Quickstart (synthetic classification)"
    assert entry["task_manifest"] == str(package / "task.yaml")
    assert entry["task_read_only"] == [str(package)]
    registry = json.loads((root / "settings" / "experiment_setups.json").read_text())
    (setup,) = registry["setups"]
    assert (setup["setup_id"], setup["task_id"]) == (SETUP_ID, "quickstart")
    assert setup["origin"] == {"template_id": "single-loop-with-advice"}
    source = root / "projects" / SETUP_ID / "workflow.py"
    references = ReusableTaskReferences(
        manifest=str(package / "task.yaml"), data_root=str(root / "data" / "quickstart")
    )
    assert source.read_text() == render_shape("single-loop-with-advice", references)
    assert _main(monkeypatch, capsys, "check", "--config", str(config))[0] == 0


def test_a_file_that_does_not_match_sha256sums_is_refused_before_any_write(
    bundle, workspace, monkeypatch, capsys
):
    """Defect: a modified or corrupted bundle file is copied and registered.

    Fails if the command does not exit 2 naming the file, or if it copies
    anything to ``tasks/`` or changes console.json.
    """
    root, config = workspace
    plugin = bundle / "task" / "plugins" / "_quickstart_task.py"
    plugin.write_text(plugin.read_text() + "\n# changed\n")
    before = config.read_bytes()
    code, _, err = _import(monkeypatch, capsys, config, bundle)
    assert code == 2
    assert "task/plugins/_quickstart_task.py does not match SHA256SUMS" in err
    assert config.read_bytes() == before
    assert list((root / "tasks").iterdir()) == []
    assert not (root / "settings" / "experiment_setups.json").exists()


def test_an_existing_task_folder_is_never_overwritten(bundle, workspace, monkeypatch, capsys):
    """Defect: importing replaces or merges into a task package already in tasks/.

    Fails if the command does not refuse with exit 2, if the existing file
    changes, if anything is added to the folder, or if console.json changes.
    """
    root, config = workspace
    existing = root / "tasks" / "quickstart"
    existing.mkdir(mode=0o700)
    (existing / "task.yaml").write_text("mine\n")
    before = config.read_bytes()
    code, _, err = _import(monkeypatch, capsys, config, bundle)
    assert code == 2
    assert "already exists; nothing was copied" in err
    assert [p.name for p in existing.iterdir()] == ["task.yaml"]
    assert (existing / "task.yaml").read_text() == "mine\n"
    assert config.read_bytes() == before


def test_the_imported_setup_is_admitted_by_a_cpu_only_run_review(
    bundle, workspace, monkeypatch, capsys
):
    """Defect: the imported setup looks configured but New run refuses it.

    The review is the inert New run preflight (no preparation, no model call,
    no GPU device). Fails if the setup is not runnable for its task, if its
    source or the task's mounted package do not pass reusable admission, or if
    the review resolves another data folder.
    """
    root, config = workspace
    assert _fetch(bundle, root).returncode == 0
    assert _import(monkeypatch, capsys, config, bundle)[0] == 0
    resolved = load_console(str(config))
    store = SetupStore.load(
        resolved.config, resolved.settings.workspace_root, resolved.settings.setups_policy
    )
    adapter = ReusablePreparation(CandidateConsole(resolved.config, store))
    source = root / "projects" / SETUP_ID / "workflow.py"
    review = adapter.review(
        SETUP_ID,
        NewRunSelection(
            task_id="quickstart",
            run_name="first-run",
            run_id=uuid4(),
            preparation_operation_id=uuid4(),
            expected_source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        ),
    )
    assert review.devices == ()
    assert review.data_root == str(root / "data" / "quickstart")
    assert review.read_only == (str(root / "tasks" / "quickstart"),)


def test_fetch_data_refuses_a_group_writable_workspace_root(bundle, workspace):
    """The root wrapper, distinct from child ensure_owned_directory, refuses before writes."""
    root, config = workspace
    original = config.read_bytes()
    root.chmod(0o770)
    try:
        result = _fetch(bundle, root)
    finally:
        root.chmod(0o700)
    assert result.returncode == 2
    assert f"{root} must be owned by you and not writable by group or others" in result.stderr
    assert "fetch_data refused:" in result.stderr and "chmod" not in result.stderr
    assert not (root / "data" / "quickstart").exists()
    assert config.read_bytes() == original


def test_fetch_data_refuses_a_group_writable_data_folder(bundle, workspace):
    """Defect: the data writer puts task data where another user could replace it.

    Fails if fetch_data exits 0 or writes a shard when ``data/`` is group-writable.
    A relative label must not become a chmod command aimed at the caller's cwd.
    """
    root, _ = workspace
    (root / "data").chmod(0o770)
    result = _fetch(bundle, root)
    assert result.returncode == 2
    assert "data must not have group/other write permissions" in result.stderr
    assert "chmod" not in result.stderr
    assert not (root / "data" / "quickstart").exists()


@pytest.mark.parametrize(
    "damage",
    [
        "changed_generator",
        "changed_manifest",
        "missing_sums",
        "unlisted_generator",
        "unlisted_manifest",
        "symlink_generator",
    ],
)
def test_fetch_verifies_the_bundle_before_executing_task_code(bundle, workspace, damage):
    """Defect: fetch executes task code before verifying its bundle.

    The import-time marker must stay absent for every integrity refusal, and
    no data may be written. The marker is initially checksum-listed so damage
    to other entries proves verification of the entire bundle precedes exec.
    """
    from tools.candidate_console.example_bundle import format_sums, parse_sums

    root, _ = workspace
    marker = root / "generator-executed"
    generator_name = "task/plugins/_quickstart_task.py"
    manifest_name = "task/declared/data_manifest.json"
    plugin = bundle / generator_name
    plugin.write_text(plugin.read_text() + f"\nPath({str(marker)!r}).write_text('executed')\n")
    sums = bundle / "SHA256SUMS"
    files = {name: (bundle / name).read_bytes() for name in parse_sums(sums.read_bytes())}
    sums.write_bytes(format_sums(files))
    if damage == "changed_generator":
        plugin.write_text(plugin.read_text() + "\n# changed\n")
    elif damage == "changed_manifest":
        manifest = bundle / manifest_name
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    elif damage == "missing_sums":
        sums.unlink()
    elif damage.startswith("unlisted_"):
        del files[generator_name if damage == "unlisted_generator" else manifest_name]
        sums.write_bytes(format_sums(files))
    else:
        outside = root / "generator.py"
        plugin.rename(outside)
        plugin.symlink_to(outside)

    result = _fetch(bundle, root)

    assert not marker.exists(), "unverified task code executed"
    assert result.returncode == 2, result.stderr
    assert "fetch_data refused:" in result.stderr
    assert "SHA256SUMS" in result.stderr or "symlink" in result.stderr
    assert not (root / "data" / "quickstart").exists()


def test_read_bundle_accepts_the_trailing_slash_tab_completion_adds(bundle):
    """Defect: ``--from-bundle DIR/`` (as tab completion types it) is refused."""
    from tools.candidate_console.example_bundle import read_bundle

    assert read_bundle(f"{bundle}/").root == bundle
    assert read_bundle(f"{bundle}/../{bundle.name}/").root == bundle


@pytest.mark.parametrize("module", ["tools", "argparse"])
def test_fetch_excludes_unlisted_bundle_root_modules_from_imports(bundle, workspace, module):
    """Defect: an unlisted root module executes before checksum verification.

    The import-time marker must stay absent and the genuine verifier must
    refuse damaged checksums, even with the bundle as the working directory.
    """
    root, _ = workspace
    marker = root / "shadow-executed"
    shadow = bundle / f"{module}.py"
    if module == "tools":
        (bundle / "tools").mkdir()
        shadow = bundle / "tools" / "__init__.py"
    shadow.write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n")
    (bundle / "SHA256SUMS").unlink()
    result = subprocess.run(
        [sys.executable, str(bundle / "fetch_data.py"), "--workspace", str(root)],
        cwd=bundle,
        env={**os.environ, "PYTHONPATH": str(bundle)},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert not marker.exists(), "bundle-root module executed before verification"
    assert result.returncode == 2, result.stderr
    assert "SHA256SUMS" in result.stderr
    assert not (root / "data" / "quickstart").exists()


def test_fetch_uses_the_selected_verified_bundle_task_id(bundle, workspace, tmp_path):
    """Defect: --package selects data from one bundle but task ID from the script's.

    Only the selected bundle's ID may determine the output directory.
    """
    from tools.candidate_console.example_bundle import format_sums, parse_sums

    root, _ = workspace
    script = tmp_path / "fetch_data.py"
    script.write_bytes((bundle / "fetch_data.py").read_bytes())
    (tmp_path / "console-task.json").write_text('{"task_id": "unverified"}')
    fragment = bundle / "console-task.json"
    document = json.loads(fragment.read_bytes())
    document["task_id"] = "selected"
    fragment.write_text(json.dumps(document))
    sums = bundle / "SHA256SUMS"
    files = {name: (bundle / name).read_bytes() for name in parse_sums(sums.read_bytes())}
    sums.write_bytes(format_sums(files))
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--workspace",
            str(root),
            "--package",
            str(bundle / "task"),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert sorted(path.name for path in (root / "data").iterdir()) == ["selected"]


@pytest.mark.parametrize("spelling", ["relative_parent", "bundle_alias", "task_alias"])
def test_fetch_resolves_operator_package_paths(bundle, workspace, tmp_path, spelling):
    """Operator aliases resolve before verification; listed descendants remain no-follow."""
    root, _ = workspace
    if spelling == "relative_parent":
        package = f"{bundle.name}/../{bundle.name}/task"
    elif spelling == "bundle_alias":
        alias = tmp_path / "bundle-link"
        alias.symlink_to(bundle, target_is_directory=True)
        package = str(alias / "task")
    else:
        alias = tmp_path / "selected-package"
        alias.symlink_to(bundle / "task", target_is_directory=True)
        package = str(alias)
    result = subprocess.run(
        [
            sys.executable,
            str(bundle / "fetch_data.py"),
            "--workspace",
            str(root),
            "--package",
            package,
        ],
        cwd=bundle.parent,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(f"Using task package: {bundle / 'task'}\n")
    assert len(list((root / "data" / "quickstart").glob("*.csv"))) == 4


def test_reader_refusal_does_not_prescribe_another_commands_flag(tmp_path):
    """The shared reader's path error must not tell fetch_data to use --from-bundle."""
    from tools.candidate_console.example_bundle import BundleRefused, read_bundle

    with pytest.raises(BundleRefused) as refusal:
        read_bundle(str(tmp_path / "missing"))
    assert "--from-bundle" not in str(refusal.value)
    assert "must resolve to an existing readable folder" in str(refusal.value)


@pytest.mark.parametrize("relative", [False, True])
def test_import_resolves_symlinked_download_parent(
    bundle, workspace, tmp_path, monkeypatch, capsys, relative
):
    """Fetch and import must agree when downloads sit below a symlinked home."""
    root, config = workspace
    assert _fetch(bundle, root).returncode == 0
    alias = tmp_path / "downloads-alias"
    alias.symlink_to(bundle.parent, target_is_directory=True)
    monkeypatch.chdir(tmp_path)
    selected = Path(alias.name if relative else alias) / bundle.name
    code, _, err = _import(monkeypatch, capsys, config, selected)
    assert code == 0, err
    assert (root / "tasks" / "quickstart" / "task.yaml").is_file()


def test_import_still_refuses_symlinked_bundle_descendants(
    bundle, workspace, tmp_path, monkeypatch, capsys
):
    """Resolving the selected root must not permit checksum-listed files to escape it."""
    root, config = workspace
    manifest = bundle / "task" / "task.yaml"
    outside = tmp_path / "manifest.yaml"
    manifest.rename(outside)
    manifest.symlink_to(outside)
    code, _, err = _import(monkeypatch, capsys, config, bundle)
    assert code == 2
    assert "symlink" in err
    assert not (root / "tasks" / "quickstart").exists()


def test_fetch_announces_resolved_package_before_generator_execution(bundle, workspace):
    """The selected path must be visible before trusted task code starts executing."""
    from tools.candidate_console.example_bundle import format_sums, parse_sums

    generator = bundle / "task" / "plugins" / "_quickstart_task.py"
    generator.write_text(generator.read_text() + '\nprint("generator executing", flush=True)\n')
    sums = bundle / "SHA256SUMS"
    sums.write_bytes(
        format_sums({name: (bundle / name).read_bytes() for name in parse_sums(sums.read_bytes())})
    )
    result = _fetch(bundle, workspace[0])
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[:2] == [
        f"Using task package: {bundle / 'task'}",
        "generator executing",
    ]
