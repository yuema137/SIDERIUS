"""Canonical sorted-key compact JSON and SHA-256; ASCII escaping by default.

Finite values retain their historical bytes. Non-finite values use the strict,
versioned typed-path encoding owned by core.record_encoding. Only replay of
unversioned evidence may reproduce historical bare JSON constants.
"""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel

from core.record_encoding import (
    ENCODING_VERSION,
    EncodingVersion,
    canonical_value,
    model_record_value,
)


def canonical_json_bytes(value: object, *, ensure_ascii: bool = True) -> bytes:
    if isinstance(value, BaseModel):
        value = model_record_value(value)
    return json.dumps(
        canonical_value(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=ensure_ascii,
        allow_nan=False,
    ).encode()


def canonical_sha256(value: object, *, ensure_ascii: bool = True) -> str:
    return hashlib.sha256(canonical_json_bytes(value, ensure_ascii=ensure_ascii)).hexdigest()


def replay_json_bytes(
    value: object, *, version: EncodingVersion | None, ensure_ascii: bool = True
) -> bytes:
    """Recompute recorded bytes, using legacy tokens only for unversioned evidence."""
    if version == ENCODING_VERSION:
        return canonical_json_bytes(value, ensure_ascii=ensure_ascii)
    if version is not None:
        raise ValueError("unsupported record encoding")
    raw = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    return json.dumps(
        raw, sort_keys=True, separators=(",", ":"), ensure_ascii=ensure_ascii
    ).encode()
