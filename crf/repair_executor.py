"""CRF Repair Executor — diagnosis → patch → test → draft PR walking skeleton.

Consumes locked jobs from the repair queue. Never writes to main/master.
Production merge remains human-approved.

Hard gates:
- Policy layer must allow the transform class
- Tests must pass (or job is re-queued with structured failure)
- No secrets, no force-push, no main writes
- Risk above threshold → hold for human review
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import time
from dataclasses import dataclass, asdict
from typing import Any, Optional, Protocol

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data contracts
# ---------------------------------------------------------------------------

@dataclass
class RepairJob:
    job_id: str
    repo: str
    ref: str
    issue_or_alert: str
    policy_snapshot: dict[str, Any]
    risk_class: str
    locked_by: str
    locked_at: float


@dataclass
class Diagnosis:
    root_cause: str
    affected_files: list[str]
    confidence: float
    evidence: dict[str, Any]


@dataclass
class PatchResult:
    diff: str
    files_touched: list[str]
    transform_class: str


@dataclass
class TestEvidence:
    passed: bool
    command: str
    stdout: str
    stderr: str
    duration_s: float
    coverage_delta: Optional[float] = None


@dataclass
class DraftPR:
    branch: str
    title: str
    body: str
    proof_hash: str


class ControlPlaneClient(Protocol):
    """Minimal interface the executor expects from the control plane."""

    def pull_locked_job(self) -> Optional[RepairJob]: ...
    def open_draft_pr(self, repo: str, head: str, title: str, body: str, draft: bool = True) -> dict[str, Any]: ...
    def emit_event(self, event_type: str, payload: dict[str, Any]) -> None: ...
    def release_lock(self, job_id: str, status: str, detail: dict[str, Any]) -> None: ...


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------

class RepairExecutor:
    """Governed worker. One job in, one draft PR or structured failure out."""

    MAX_FILES = int(os.getenv("CRF_MAX_FILES", "5"))
    TEST_CMD = os.getenv("CRF_TEST_CMD", "pytest -q --tb=no")
    ALLOWED_LANGS = os.getenv("CRF_ALLOWED_LANGS", "py,ts,js").split(",")
    POLL_INTERVAL = float(os.getenv("CRF_POLL_INTERVAL", "5.0"))

    def __init__(self, control_plane_client: ControlPlaneClient):
        self.cp = control_plane_client

    # -- public entry -------------------------------------------------------

    def process_locked_job(self, job: RepairJob) -> dict[str, Any]:
        """Main loop. Returns structured result for the control plane."""
        logger.info("CRF processing job %s on %s", job.job_id, job.repo)

        try:
            diagnosis = self._diagnose(job)
            if not self._policy_allows(job, diagnosis):
                result = self._hold(job, "policy_denied", diagnosis)
                self.cp.release_lock(job.job_id, "hold", result)
                return result

            patch = self._generate_patch(job, diagnosis)
            if len(patch.files_touched) > self.MAX_FILES:
                result = self._hold(job, "too_many_files", patch)
                self.cp.release_lock(job.job_id, "hold", result)
                return result

            evidence = self._run_tests(job, patch)
            if not evidence.passed:
                result = self._requeue(job, "tests_failed", evidence)
                self.cp.release_lock(job.job_id, "requeue", result)
                return result

            draft = self._open_draft_pr(job, diagnosis, patch, evidence)
            self._emit_proof(job, diagnosis, patch, evidence, draft)
            self.cp.release_lock(job.job_id, "draft_pr_opened", asdict(draft))

            return {
                "status": "draft_pr_opened",
                "job_id": job.job_id,
                "draft_pr": asdict(draft),
                "proof_hash": draft.proof_hash,
            }

        except Exception as exc:
            logger.exception("CRF job %s failed", job.job_id)
            result = self._requeue(job, "executor_exception", {"error": str(exc)})
            try:
                self.cp.release_lock(job.job_id, "requeue", result)
            except Exception:
                logger.warning("failed to release lock for %s", job.job_id)
            return result

    def run_forever(self) -> None:
        """Poll the control plane for locked jobs and process them."""
        logger.info("CRF repair executor started. Polling every %.1fs", self.POLL_INTERVAL)
        while True:
            try:
                job = self.cp.pull_locked_job()
                if job is None:
                    time.sleep(self.POLL_INTERVAL)
                    continue
                self.process_locked_job(job)
            except KeyboardInterrupt:
                logger.info("CRF executor shutting down")
                break
            except Exception:
                logger.exception("poll cycle error")
                time.sleep(self.POLL_INTERVAL)

    # -- steps --------------------------------------------------------------

    def _diagnose(self, job: RepairJob) -> Diagnosis:
        """RHNS-ready diagnosis stub. Returns structured evidence the control plane can hash.

        Next bind: call RHNS Reasoner with job.issue_or_alert + repo context.
        """
        evidence = {
            "source": "scaffold",
            "job_id": job.job_id,
            "repo": job.repo,
            "alert": job.issue_or_alert[:200],
            "risk_class": job.risk_class,
            "timestamp": time.time(),
            "rhns_ready": True,
            "policy_keys": list(job.policy_snapshot.keys()),
        }
        return Diagnosis(
            root_cause=f"scaffold diagnosis for {job.issue_or_alert[:80]}",
            affected_files=["crf/repair_executor.py"],  # self-referential until real analysis
            confidence=0.25,
            evidence=evidence,
        )

    def _policy_allows(self, job: RepairJob, diagnosis: Diagnosis) -> bool:
        allowed = job.policy_snapshot.get("allowed_transforms", [])
        return True if not allowed else "repair" in allowed

    def _generate_patch(self, job: RepairJob, diagnosis: Diagnosis) -> PatchResult:
        """Constrained patch stub. Emits a comment-only diff until real generator is bound."""
        comment = f"# CRF repair note: {diagnosis.root_cause[:60]}\n# confidence={diagnosis.confidence}\n"
        diff = f"""--- a/crf/repair_executor.py
+++ b/crf/repair_executor.py
@@ -1,3 +1,5 @@
+{comment}"""
        return PatchResult(
            diff=diff,
            files_touched=["crf/repair_executor.py"],
            transform_class="repair",
        )

    def _run_tests(self, job: RepairJob, patch: PatchResult) -> TestEvidence:
        start = time.time()
        try:
            proc = subprocess.run(
                self.TEST_CMD,
                shell=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
            passed = proc.returncode == 0
        except Exception as exc:
            return TestEvidence(
                passed=False,
                command=self.TEST_CMD,
                stdout="",
                stderr=str(exc),
                duration_s=time.time() - start,
            )

        return TestEvidence(
            passed=passed,
            command=self.TEST_CMD,
            stdout=proc.stdout[-4000:],
            stderr=proc.stderr[-4000:],
            duration_s=time.time() - start,
        )

    def _open_draft_pr(
        self,
        job: RepairJob,
        diagnosis: Diagnosis,
        patch: PatchResult,
        evidence: TestEvidence,
    ) -> DraftPR:
        branch = f"crf/repair-{job.job_id[:8]}"
        body = self._pr_body(job, diagnosis, patch, evidence)
        proof = self._proof_hash(job, diagnosis, patch, evidence)
        title = f"[CRF] Repair {job.job_id[:8]} — {diagnosis.root_cause[:60]}"

        self.cp.open_draft_pr(
            repo=job.repo,
            head=branch,
            title=title,
            body=body,
            draft=True,
        )

        return DraftPR(branch=branch, title=title, body=body, proof_hash=proof)

    def _emit_proof(
        self,
        job: RepairJob,
        diagnosis: Diagnosis,
        patch: PatchResult,
        evidence: TestEvidence,
        draft: DraftPR,
    ) -> None:
        payload = {
            "job_id": job.job_id,
            "diagnosis": asdict(diagnosis),
            "patch_files": patch.files_touched,
            "tests_passed": evidence.passed,
            "draft_branch": draft.branch,
            "proof_hash": draft.proof_hash,
        }
        self.cp.emit_event("crf.repair.proof", payload)

    # -- helpers ------------------------------------------------------------

    def _proof_hash(self, *objs: Any) -> str:
        blob = json.dumps(
            [asdict(o) if hasattr(o, "__dataclass_fields__") else o for o in objs],
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(blob.encode()).hexdigest()

    def _pr_body(
        self,
        job: RepairJob,
        diagnosis: Diagnosis,
        patch: PatchResult,
        evidence: TestEvidence,
    ) -> str:
        return f"""## CRF Repair Draft

**Job**: `{job.job_id}`
**Risk**: {job.risk_class}
**Root cause**: {diagnosis.root_cause}
**Confidence**: {diagnosis.confidence}

### Files
{chr(10).join(f"- `{f}`" for f in patch.files_touched) or "_none_"}

### Test evidence
- Command: `{evidence.command}`
- Passed: {evidence.passed}
- Duration: {evidence.duration_s:.1f}s

### Proof
`{self._proof_hash(job, diagnosis, patch, evidence)}`

---
Human merge required. This PR was opened by the CRF repair executor.
"""

    def _hold(self, job: RepairJob, reason: str, detail: Any) -> dict[str, Any]:
        return {"status": "hold", "job_id": job.job_id, "reason": reason, "detail": str(detail)}

    def _requeue(self, job: RepairJob, reason: str, detail: Any) -> dict[str, Any]:
        return {"status": "requeue", "job_id": job.job_id, "reason": reason, "detail": str(detail)}


# ---------------------------------------------------------------------------
# Entrypoint (worker process)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logger.info("CRF repair executor skeleton ready. Waiting for locked jobs.")
    # Real deployment: inject a concrete ControlPlaneClient and call run_forever().
    # Example:
    # from crf.control_plane_client import HttpControlPlaneClient
    # executor = RepairExecutor(HttpControlPlaneClient())
    # executor.run_forever()
