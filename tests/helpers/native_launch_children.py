"""CPU child programs with one deadline for authorization/FIFO waits.

The deliberate no-ACK sleep retains its separate shared child bound.
"""

from __future__ import annotations

import math

from tests.helpers.inference_startup import OFFLINE_IO_BUDGET_SECONDS
from tests.helpers.process_bounds import CHILD_PROCESS_BOUND_SECONDS


def _wait_source(wait_seconds: float) -> str:
    if not math.isfinite(wait_seconds) or wait_seconds <= 0:
        raise ValueError("child protocol wait must be finite and positive")
    # Anchor before the remaining imports: authorization and FIFO share this budget.
    return f"""
import time
_protocol_deadline = time.monotonic() + {float(wait_seconds)!r}
import os, stat

def _pause(detail):
    remaining = _protocol_deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('synthetic child timed out waiting for ' + detail)
    time.sleep(min(.005, remaining))

def _check_budget(detail):
    if time.monotonic() >= _protocol_deadline:
        raise TimeoutError('synthetic child timed out waiting for ' + detail)

def _wait_authorization(path):
    _check_budget('entering authorization wait')
    while not path.exists():
        _pause('authorization')
    _check_budget('authorization')

def _read_barrier(path):
    _check_budget('opening observation barrier')
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        if not stat.S_ISFIFO(os.fstat(fd).st_mode):
            raise ValueError('synthetic child barrier is not a FIFO')
        _check_budget('entering observation barrier read')
        while True:
            _check_budget('observation barrier token')
            try:
                token = os.read(fd, 1)
            except BlockingIOError:
                token = b''
            if token:
                assert token == b'1'
                _check_budget('observation barrier token')
                return
            _pause('observation barrier token')
    finally:
        os.close(fd)
"""


def training_child_source(*, wait_seconds: float = OFFLINE_IO_BUDGET_SECONDS) -> str:
    return (
        _wait_source(wait_seconds)
        + """
import pathlib, sys
_read_barrier(sys.argv[2])
pathlib.Path(sys.argv[1]).touch()
"""
    )


def handshake_child_source(*, wait_seconds: float = OFFLINE_IO_BUDGET_SECONDS) -> str:
    return (
        _wait_source(wait_seconds)
        + f"""
import json, pathlib, sys
SLEEP_SECONDS = {CHILD_PROCESS_BOUND_SECONDS:g}
root = pathlib.Path(sys.argv[1]); mode = sys.argv[2]
request = json.loads((root / 'request.json').read_text())
message = dict(nonce=request['nonce'], child_pid=os.getpid(),
    reference=request['spec']['inference_checkpoint'],
    binding_sha256=request['spec']['inference_binding']['request_sha256'])
def publish(name):
    p = root / (name + '.tmp'); p.write_text(json.dumps(message)); p.rename(root / name)
if mode == 'fail':
    print('original child failure', file=sys.stderr); sys.exit(7)
publish('loaded.json')
_wait_authorization(root / 'authorized.json')
if mode == 'no-ack': time.sleep(SLEEP_SECONDS)
publish('consumed.json')
if len(sys.argv) > 3:
    _read_barrier(sys.argv[3])
(root / 'forward-marker').write_text('authorized')
print('child completed')
"""
    )
