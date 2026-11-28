"""AST census of RNG use in source, examples and templates (issue #983 S8, seed contract §8.4).

Kept test-side: a pure reader of the checkout's own source tree. Every finding
is keyed by ``(module, function, call)`` so an allowlist entry names one site.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src"
EXAMPLES = SRC.parent / "examples"

_PY_RANDOM = frozenset(
    {
        "random",
        "randint",
        "randrange",
        "choice",
        "choices",
        "shuffle",
        "sample",
        "uniform",
        "gauss",
        "normalvariate",
        "seed",
        "Random",
        "getrandbits",
        "triangular",
        "betavariate",
    }
)
_NP_RANDOM_OK = frozenset({"Generator", "PCG64", "BitGenerator", "SeedSequence"})
_TORCH = frozenset(
    {
        "rand",
        "randn",
        "randint",
        "randperm",
        "rand_like",
        "randn_like",
        "randint_like",
        "manual_seed",
        "Generator",
        "normal",
        "bernoulli",
        "multinomial",
        "poisson",
    }
)
_HASH_SCOPES = ("execute_tools/", "nodes/")
_ENTRY_SEEDERS = frozenset({"seed_process", "apply_process_seeds", "seeded_scope"})
_ALIASED = ("random", "numpy", "numpy.random", "torch", "secrets")


@dataclass(frozen=True, order=True)
class Site:
    module: str
    function: str
    call: str


def _dotted(node: ast.AST) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _flag(dotted: str, node: ast.Call, module: str) -> str | None:
    parts = dotted.split(".")
    head, last = parts[0], parts[-1]
    if head == "random" and len(parts) == 2 and last in _PY_RANDOM:
        return dotted
    if head in {"np", "numpy"} and len(parts) == 3 and parts[1] == "random":
        return None if last in _NP_RANDOM_OK else dotted
    if head == "torch" and (
        (len(parts) == 2 and last in _TORCH)
        or (parts[1:] in (["cuda", "manual_seed"], ["cuda", "manual_seed_all"]))
    ):
        return dotted
    if head == "secrets":
        return dotted
    if dotted == "hash" and module.startswith(_HASH_SCOPES):
        return "hash"
    if last == "DataLoader":
        shuffle = {k.arg: k.value for k in node.keywords}
        value = shuffle.get("shuffle")
        unseeded = "generator" not in shuffle
        if (
            unseeded
            and value is not None
            and not (isinstance(value, ast.Constant) and value.value is False)
        ):
            return "DataLoader(shuffle) without generator"
    return None


class _Visitor(ast.NodeVisitor):
    def __init__(self, module: str, aliases: dict[str, str]) -> None:
        self.module = module
        self.aliases = aliases
        self.stack: list[str] = []
        self.sites: set[Site] = set()
        self.calls: set[str] = set()

    def _scope(self, node) -> None:
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _scope

    def visit_Call(self, node: ast.Call) -> None:
        dotted = _dotted(node.func)
        if dotted is not None:
            first, _, rest = dotted.partition(".")
            if first in self.aliases:  # e.g. ``from numpy.random import default_rng``
                dotted = self.aliases[first] + ("." + rest if rest else "")
            self.calls.add(dotted.split(".")[-1])
            flagged = _flag(dotted, node, self.module)
            if flagged is not None:
                self.sites.add(Site(self.module, ".".join(self.stack) or "<module>", flagged))
        self.generic_visit(node)


def _aliases(tree: ast.Module) -> dict[str, str]:
    """Local names bound to RNG modules or their members, as canonical dotted names."""
    canonical = {"numpy": "np"}
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in _ALIASED:
            base = ".".join(canonical.get(p, p) for p in node.module.split("."))
            for alias in node.names:
                found[alias.asname or alias.name] = f"{base}.{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _ALIASED and alias.asname:
                    found[alias.asname] = ".".join(
                        canonical.get(p, p) for p in alias.name.split(".")
                    )
    found.pop("np", None)
    return found


def _imports_torch(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(
            a.name.split(".")[0] == "torch" for a in node.names
        ):
            return True
        if (
            isinstance(node, ast.ImportFrom)
            and node.level == 0
            and (node.module or "").split(".")[0] == "torch"
        ):
            return True
    return False


def _is_entry(tree: ast.Module, module: str) -> bool:
    """A process entry: ``__main__.py``, ``*_main.py``, a top-level ``main`` or a guard."""
    name = module.rsplit("/", 1)[-1]
    if name == "__main__.py" or name.endswith("_main.py"):
        return True
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == "main":
            return True
        if isinstance(node, ast.If) and "__name__" in ast.unparse(node.test):
            return True
    return False


def _dotted_module(module: str) -> str:
    parts = module.removesuffix(".py").split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


@dataclass(frozen=True, order=True)
class _Module:
    root: Path
    relative: Path

    @property
    def path(self) -> Path:
        return self.root / self.relative


@dataclass(frozen=True)
class _Import:
    name: str
    root: Path | None = None  # relative imports stay in the importer's physical tree


def _from_base(node: ast.ImportFrom, module: _Module) -> _Import | None:
    if not node.level:
        return _Import(node.module or "")
    package = _dotted_module(module.relative.as_posix()).split(".")
    if module.relative.name != "__init__.py":
        package = package[:-1]
    if node.level > len(package):
        return None
    prefix = package[: len(package) - node.level + 1]
    return _Import(".".join([*prefix, node.module] if node.module else prefix), module.root)


def _imported(tree: ast.Module, module: _Module) -> set[_Import]:
    """Conservative static imports at every depth, with physical relative anchors."""
    names: set[_Import] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(_Import(alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _from_base(node, module)
            if base is not None:
                names.add(base)
                names.update(
                    _Import(f"{base.name}.{alias.name}", base.root) for alias in node.names
                )
    return names


def _resolve_import(name: str, roots: tuple[Path, ...]) -> set[_Module]:
    """Resolve only local Python paths and their initializers, never import code.

    An earlier regular package owns its descendants; namespace directories can
    continue in later roots. Missing members still retain imported parent inits.
    """
    locations = [(root, Path()) for root in roots]
    modules: set[_Module] = set()
    for part in name.split("."):
        namespaces: list[tuple[Path, Path]] = []
        for root, parent in locations:
            relative = parent / part
            initializer = relative / "__init__.py"
            if (root / initializer).is_file():
                modules.add(_Module(root, initializer))
                namespaces = [(root, relative)]
                break
            if (root / relative.with_suffix(".py")).is_file():
                modules.add(_Module(root, relative.with_suffix(".py")))
                return modules
            if (root / relative).is_dir():
                namespaces.append((root, relative))
        locations = namespaces
        if not locations:
            break
    return modules


def _tree(module: _Module, trees: dict[Path, ast.Module]) -> ast.Module:
    if module.path not in trees:
        trees[module.path] = ast.parse(
            module.path.read_text(encoding="utf-8"), filename=str(module.path)
        )
    return trees[module.path]


def _import_graph(
    entries: set[_Module], roots: tuple[Path, ...], trees: dict[Path, ast.Module]
) -> tuple[dict[_Module, set[_Module]], set[_Module]]:
    """Read only the finite local dependency closure of the selected entries."""
    graph: dict[_Module, set[_Module]] = {}
    direct_torch: set[_Module] = set()
    resolved: dict[tuple[str, tuple[Path, ...]], set[_Module]] = {}
    pending = sorted(entries)
    while pending:
        module = pending.pop()
        if module in graph:
            continue
        tree = _tree(module, trees)
        dependencies: set[_Module] = set()
        for imported in sorted(_imported(tree, module), key=lambda ref: (ref.name, str(ref.root))):
            lookup = (imported.name, (imported.root,) if imported.root is not None else roots)
            if lookup not in resolved:
                resolved[lookup] = _resolve_import(*lookup)
            dependencies.update(resolved[lookup])
        graph[module] = dependencies
        if _imports_torch(tree):
            direct_torch.add(module)
        pending.extend(sorted(dependencies - graph.keys()))
    return graph, direct_torch


def _reaches_torch(graph: dict[_Module, set[_Module]], direct_torch: set[_Module]) -> set[_Module]:
    reached = set(direct_torch)
    changed = True
    while changed:
        changed = False
        for module, dependencies in graph.items():
            if module not in reached and dependencies & reached:
                reached.add(module)
                changed = True
    return reached


def census(
    root: Path = SRC, *, import_roots: tuple[Path, ...] | None = None
) -> tuple[set[Site], set[str]]:
    """Report only this root's RNG sites and unseeded torch-reaching entries.

    Lookup roots define an explicit static analysis namespace, not sys.path.
    Omission keeps a standalone tree isolated; dependencies are AST readers
    only, never additional reported sites or process entries.
    """
    root = root.resolve()
    roots = (root,) if import_roots is None else tuple(path.resolve() for path in import_roots)
    sites: set[Site] = set()
    entries: set[_Module] = set()
    trees: dict[Path, ast.Module] = {}
    for path in sorted(root.rglob("*.py")):
        module = _Module(root, path.relative_to(root))
        name = module.relative.as_posix()
        tree = _tree(module, trees)
        visitor = _Visitor(name, _aliases(tree))
        visitor.visit(tree)
        sites |= visitor.sites
        if _is_entry(tree, name) and not visitor.calls & _ENTRY_SEEDERS:
            entries.add(module)
    graph, direct_torch = _import_graph(entries, roots, trees)
    reached = _reaches_torch(graph, direct_torch)
    return sites, {module.relative.as_posix() for module in entries & reached}
