"""Basic unit tests for CRF RepairExecutor stubs.

Run with: pytest crf/test_repair_executor.py -q
"""

from __future__ import annotations

from crf.repair_executor import RepairExecutor, RepairJob, Diagnosis


class FakeControlPlane:
    def __init__(self):
        self.events = []
        self.prs = []
        self.locks = []

    def pull_locked_job(self):
        return None

    def open_draft_pr(self, repo, head, title, body, draft=True):
        self.prs.append({"repo": repo, "head": head, "title": title, "body": body, "draft": draft})
        return {"url": f"https://github.com/{repo}/pull/0"}

    def emit_event(self, event_type, payload):
        self.events.append({"type": event_type, "payload": payload})

    def release_lock(self, job_id, status, detail):
        self.locks.append({"job_id": job_id, "status": status, "detail": detail})


def make_job(**overrides) -> RepairJob:
    defaults = dict(
        job_id="job-12345678",
        repo="Garrettc123/example",
        ref="main",
        issue_or_alert="example alert: missing null check",
        policy_snapshot={"allowed_transforms": ["repair"]},
        risk_class="normal",
        locked_by="test",
        locked_at=0.0,
    )
    defaults.update(overrides)
    return RepairJob(**defaults)


def test_diagnose_returns_structured_evidence():
    cp = FakeControlPlane()
    ex = RepairExecutor(cp)
    job = make_job()
    d = ex._diagnose(job)
    assert isinstance(d, Diagnosis)
    assert d.confidence > 0
    assert d.evidence.get("rhns_ready") is True
    assert job.job_id in d.evidence.get("job_id", "")


def test_policy_allows_repair():
    cp = FakeControlPlane()
    ex = RepairExecutor(cp)
    job = make_job()
    d = ex._diagnose(job)
    assert ex._policy_allows(job, d) is True


def test_process_locked_job_opens_draft_and_emits_proof():
    cp = FakeControlPlane()
    ex = RepairExecutor(cp)
    # Force tests to pass by short-circuiting
    ex._run_tests = lambda job, patch: type("E", (), {"passed": True, "command": "pytest", "stdout": "", "stderr": "", "duration_s": 0.1, "coverage_delta": None})()
    job = make_job()
    result = ex.process_locked_job(job)
    assert result["status"] == "draft_pr_opened"
    assert result["proof_hash"]
    assert len(cp.prs) == 1
    assert len(cp.events) == 1
    assert cp.events[0]["type"] == "crf.repair.proof"
    assert len(cp.locks) == 1
    assert cp.locks[0]["status"] == "draft_pr_opened"
