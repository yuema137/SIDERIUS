"""Presentation for memory quantities whose callers establish binary GiB units."""


def format_gib(magnitude: str) -> str:
    """Attach GiB to caller-formatted text without changing its numerical spelling."""
    return f"{magnitude} GiB"
