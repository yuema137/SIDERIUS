"""Explicit #1350 unit-label delta for immutable historical prompt fixtures."""

from pathlib import Path

# Independently authored fixture lines, not a global GB/GiB substitution. Marketing
# names, task-authored constraints, numbers and all other prompt bytes stay pinned.
_LABEL_DELTA = (
    ("Total VRAM:        24.00 GB\n", "Total VRAM:        24.00 GiB\n"),
    ("Usable cap (80%):  19.20 GB\n", "Usable cap (80%):  19.20 GiB\n"),
    (
        "Regime:            PHYSICAL — no operator budget set; cap = 19.20 GB.\n",
        "Regime:            PHYSICAL — no operator budget set; cap = 19.20 GiB.\n",
    ),
    ("  VRAM budget:       4.0 GB\n", "  VRAM budget:       4.0 GiB\n"),
)


def without_binary_label_delta(actual: str, golden: Path) -> str:
    """Require each declared new label, then compare all other historical bytes."""
    historical = golden.read_text(encoding="utf-8")
    for old, new in _LABEL_DELTA:
        count = historical.count(old)
        if count:
            assert count == 1, (golden.name, old)
            assert actual.count(new) == count, (golden.name, new)
            actual = actual.replace(new, old)
    return actual
