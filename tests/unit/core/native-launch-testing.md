# Native launch wiring witnesses

`test_native_gpu_execution.py` owns CPU-only witnesses for selected native
training/inference execution, admission, authorization, and terminal receipts.
Scientific children and GPU facts are synthetic; the executor, subprocess
supervisor, observer state machine, and receipt persistence remain real.

The launch matrix injects fixed clocks into the observer and inference startup
objects through their existing constructor interfaces. Each anchor uses the
current monotonic time domain (the observer uses its initial observation's
completion), so authorization publication remains comparable to the measurement
allowance and watchdog. This matrix verifies wiring, not elapsed-time policy.
It must not increase runtime policy deadlines to accommodate host scheduling.

Both synthetic children wait on a FIFO before exiting. The parent releases it
only after `protection_receipt().valid_live_samples` is nonzero: returning from
the sampler alone is insufficient because the observer checks child liveness
again before committing a sample. Inference publishes its consumption receipt
before waiting, so the witness can force ACK consumption to precede sampling.
The parent barrier's 600-second escape releases its FIFO and fails when the
supervised call returns; it does not authorize a runtime success or retry.

`tests/helpers/native_launch_children.py` owns the self-contained child programs.
One real-clock protocol deadline starts at child entry, before the remaining
imports, and covers authorization and FIFO waiting without renewal. Its default
is the existing 600-second offline resource ceiling. FIFO open/read are
nonblocking; missing writers, EOF and missing tokens remain waits until that
same deadline, and only `b'1'` permits progress. A `finally` closes the descriptor.
Thus a missing authorization can end the child even with frozen parent wiring
clocks and no process watchdog; the real supervisor then reaps it normally.
The explicit no-ACK child still sleeps for the shared 300-second child bound,
and the separate real parent ACK-refusal test retains its 0.1-second window.

These bounds cover synthetic protocol waits, not a universal deadline on Python
interpreter startup, fork/exec or blocked filesystem syscalls. They add no
asynchronous parent interrupt or production timeout. Direct child regressions
retain an independently bounded parent wait and owned-group cleanup; short
negative budgets are calibrated on the host and require actual loaded/FIFO-read
entry evidence before interpreting a failure as the intended refusal.

`test_native_inference_waits_for_observation_after_consumption` withholds the
observer loop until the real startup owner reads the child's consumed receipt.
Removing the inference exit barrier causes the success/live-sample assertions
to fail. Both watchdog settings are covered. The matrix additionally checks
trial/formal admission and all enforcement modes.

Deadline and refusal semantics remain covered separately by injected-clock
startup tests (including late/missing consumption and late publication), the
real missing-ACK child test, and `test_gpu_runtime_protection.py`. Do not apply
the wiring clocks globally or to these refusal witnesses. No provider, GPU,
optimizer update, production default, or scientific identity changes are needed.

`test_native_wiring_survives_scheduling_stall_before_launch` delays supervision
by 1.1 seconds, beyond the synthetic observation's one-second age limit. Against
the original matrix this stops before spawn and surfaces a missing-ACK message;
the typed protection receipt identifies expired coverage and no child PID. With
the wiring clocks, the same delay preserves success without changing policy.

Shared startup construction lives in `tests/helpers/inference_startup.py`.
Clock injection and explicit preparation/acknowledgment budgets are independent;
existing native-launch callers retain their selected defaults. The offline
storage witness exercises the production post-publication ACK window across
the preparation deadline and rejects expiry even when a consumed receipt exists.
It does not monkeypatch a peer test module or assert only a fixture constant.
