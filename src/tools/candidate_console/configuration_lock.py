"""One bounded contention budget for console configuration admission."""

import fcntl
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Protocol

from tools.candidate_operations.models import OperationFailure

# Console responsiveness policy, independent of host capacity. This bounds
# contention waits only, not filesystem calls or an admitted transaction.
WAIT_SECONDS = 1.0
POLL_SECONDS = 0.02
BUSY_MESSAGE = "configuration is busy; nothing was saved, retry after the other writer finishes"


class ConfigurationBusy(OperationFailure):
    def __init__(self) -> None:
        super().__init__("configuration_busy", BUSY_MESSAGE)


class ThreadLock(Protocol):
    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool: ...

    def release(self) -> None: ...


def admission_deadline() -> float:
    return time.monotonic() + WAIT_SECONDS


@contextmanager
def thread_lock(lock: ThreadLock, *, deadline: float | None = None) -> Iterator[None]:
    """Acquire within this admission's remaining budget, including reentrant locks."""
    expiry = admission_deadline() if deadline is None else deadline
    if not lock.acquire(timeout=max(0.0, expiry - time.monotonic())):
        raise ConfigurationBusy
    try:
        yield
    finally:
        lock.release()


def acquire_file_lock(descriptor: int, *, deadline: float) -> None:
    """Poll an already validated inode without replenishing the admission budget."""
    while True:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ConfigurationBusy from None
            time.sleep(min(POLL_SECONDS, remaining))
