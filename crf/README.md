# CRF Repair Executor

Governed diagnosis → patch → test → draft PR loop.

## Status

Walking skeleton. Production merge remains human-approved. No merge rights inside the worker.

## Hard gates

- Policy layer must allow the transform
- Tests must pass (or job is re-queued)
- Max files touched (default 5)
- No secrets, no force-push, no main/master writes
- Risk above threshold → hold

## Usage

```python
from crf.repair_executor import RepairExecutor
from your_control_plane import HttpControlPlaneClient  # implement ControlPlaneClient protocol

executor = RepairExecutor(HttpControlPlaneClient())
executor.run_forever()
```

## Environment

- `CRF_MAX_FILES` (default 5)
- `CRF_TEST_CMD` (default `pytest -q --tb=no`)
- `CRF_ALLOWED_LANGS` (default `py,ts,js`)
- `CRF_POLL_INTERVAL` (default 5.0)

## Next

Bind real RHNS Reasoner into `_diagnose` and a concrete ControlPlaneClient that talks to the deployed queue + GitHub draft-PR endpoint.
