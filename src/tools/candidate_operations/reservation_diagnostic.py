"""Best-effort inert log for an already-failing pre-spawn reservation interval."""

from contextlib import suppress
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field

from tools.workflow_preview.models import PreviewModel

from .files import publish
from .models import OperationRecord


class _ReservationDiagnostic(PreviewModel):
    format: Literal["candidate-operation-submission-diagnostic/v1"] = (
        "candidate-operation-submission-diagnostic/v1"
    )
    operation_id: UUID
    request_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    phase: Literal["host_reservation_publication"] = "host_reservation_publication"
    reason: Literal["submission_interrupted"] = "submission_interrupted"


def write_reservation_diagnostic(path: Path, record: OperationRecord) -> None:
    """Keep existing log bytes and the already-escaping error authoritative."""
    # Optional visibility must never replace the primary or cleanup error,
    # even if this sink is itself interrupted after publication.
    with suppress(BaseException):
        publish(
            path / "operation.log",
            _ReservationDiagnostic(
                operation_id=record.submission.request_id,
                request_digest=record.request_digest,
            ),
        )
