from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.modules.evaluations.scoring import collaboration_result, collaboration_summary


def step(
    number,
    kind,
    *,
    verdict=None,
    issues=None,
    status="succeeded",
    generation=0,
    attempt=1,
    seconds=2,
):
    start = datetime(2026, 12, 10, tzinfo=UTC)
    return SimpleNamespace(
        step_no=number,
        kind=kind,
        status=status,
        attempt_no=attempt,
        input_payload={"revision": 1, "retry_generation": generation},
        output_payload={"data": {"status": verdict, "issues": issues or []}}
        if verdict
        else None,
        error_code="model_unavailable" if status == "failed" else None,
        started_at=start,
        finished_at=start + timedelta(seconds=seconds),
    )


def task(status="succeeded", error=None):
    return SimpleNamespace(
        plan_revision=1, attempt_count=1, status=status, error_code=error
    )


def score(
    mode,
    *,
    case=0,
    rag=True,
    status="succeeded",
    retry=0,
    seconds=100,
    active_seconds=10,
    calls=3,
    tools=2,
    error=None,
):
    return {
        "case_index": case,
        "rag": rag,
        "mode": mode,
        "status": status,
        "seconds": seconds,
        "model_calls": calls,
        "tool_calls": tools,
        "error_code": error,
        "collaboration": {
            "retry_generation": retry,
            "worker_claim_attempts": 1,
            "repeated_step_attempts": False,
            "step_seconds": active_seconds,
            "attempts": [],
        },
    }


def test_reviewer_findings_and_successful_repair_require_reverified_publication():
    rows = [
        step(
            106,
            "verification",
            verdict="failed",
            issues=[{"category": "unsupported"}, {"category": "missing_evidence"}],
        ),
        step(107, "repair"),
        step(108, "verification", verdict="passed"),
    ]
    result = collaboration_result(
        task(), rows, {"verification": {"status": "passed"}}, 0
    )
    group = result["attempts"][0]
    assert group["first_verification_status"] == "failed"
    assert group["first_verification_issue_count"] == 2
    assert group["first_verification_issue_categories"] == {
        "unsupported": 1,
        "missing_evidence": 1,
    }
    assert group["repair_step_attempts"] == 1
    assert group["repair_outcome"] == "published"
    assert (
        collaboration_result(task("failed", "verification_failed"), rows, {}, 0)[
            "attempts"
        ][0]["repair_outcome"]
        == "failed"
    )
    assert (
        collaboration_result(task("failed", "model_unavailable"), rows, {}, 0)[
            "attempts"
        ][0]["repair_outcome"]
        == "interrupted"
    )


def test_retry_preserves_initial_rejection_and_separates_unknown_from_errors():
    rows = [
        step(106, "verification", verdict="failed", issues=[{"category": "number"}]),
        step(106, "verification", verdict="unknown", generation=1, attempt=2),
        step(107, "repair", status="failed"),
        step(107, "repair", generation=1, attempt=2),
        step(108, "verification", verdict="passed", generation=1),
    ]
    result = collaboration_result(
        task(), rows, {"verification": {"status": "passed"}}, 1
    )
    assert len(result["attempts"]) == 2
    assert result["attempts"][0]["repair_outcome"] == "superseded"
    assert result["attempts"][0]["repair_step_failures"] == 1
    row = score("dual", retry=1)
    row["collaboration"] = result
    summary = collaboration_summary([row])
    assert summary["dual_tasks_first_review_rejected"] == 1
    assert summary["initial_execution"]["reported_issue_count"] == 1
    assert summary["all_execution_history"]["first_verification_unknown_groups"] == 1
    assert summary["all_execution_history"]["repair_outcomes"]["published"] == 1


@pytest.mark.parametrize("infrastructure_error", ["model_unavailable", "model_timeout"])
def test_pairing_matches_case_and_rag_excludes_failures_and_separates_retry_timing(infrastructure_error):
    rows = [
        score("single", active_seconds=10),
        score("dual", active_seconds=15, calls=5, tools=3, seconds=120),
        score("single", case=1, retry=1, active_seconds=20),
        score("dual", case=1, active_seconds=30),
        score("single", case=2),
        score("dual", case=2, rag=False),
        score("dual", case=3, status="failed", error=infrastructure_error),
    ]
    result = collaboration_summary(rows)
    clean = result["paired_without_retries"]
    assert clean["successful_pairs"] == 1
    assert clean["mean_extra_seconds"] == 5
    assert clean["relative_extra_seconds"] == pytest.approx(0.5)
    assert clean["mean_extra_model_calls"] == 2
    assert clean["mean_extra_tool_calls"] == 1
    assert result["paired_wall_clock"]["successful_pairs"] == 2
    assert result["infrastructure_failures"] == {"single": 0, "dual": 1}


def test_no_samples_or_unknown_durations_never_fabricate_zero_improvement():
    empty = collaboration_summary([])["paired_without_retries"]
    assert empty["successful_pairs"] == 0
    assert empty["mean_extra_seconds"] is None
    assert empty["relative_extra_seconds"] is None
    assert empty["mean_extra_model_calls"] is None
    pair = [score("single", active_seconds=None), score("dual")]
    result = collaboration_summary(pair)["paired_without_retries"]
    assert result["successful_pairs"] == 1 and result["timed_pairs"] == 0
    assert result["mean_extra_seconds"] is None
