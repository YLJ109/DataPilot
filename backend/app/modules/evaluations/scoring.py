"""离线评分只读取冻结标准与公开产物，不把标准答案传给模型。"""

from decimal import Decimal, InvalidOperation

from app.modules.validation.checks import result_value

INFRASTRUCTURE_ERRORS = frozenset(
    {
        "model_unavailable",
        "model_rate_limited",
        "model_provider_error",
        "model_timeout",
        "execution_unavailable",
        "execution_lease_failed",
        "worker_interrupted",
        "task_timeout",
        "lease_lost",
    }
)


def collaboration_result(task, steps, artifact, retry_generation):
    """统计真实持久步骤；验证角色报告的问题不等同人工确认的错误。"""
    grouped = {}
    for step in steps:
        payload = step.input_payload or {}
        key = (
            payload.get("revision", step.step_no // 100),
            payload.get("retry_generation", 0),
        )
        grouped.setdefault(key, []).append(step)
    attempts = []
    for (revision, generation), rows in sorted(grouped.items()):
        reviews = [row for row in rows if row.kind == "verification"]
        completed = [
            row
            for row in reviews
            if row.status == "succeeded"
            and (row.output_payload or {}).get("data", {}).get("status")
            in {"passed", "failed", "unknown"}
        ]
        first = completed[0].output_payload["data"] if completed else None
        latest = completed[-1].output_payload["data"] if completed else None
        repairs = [row for row in rows if row.kind == "repair"]
        issues = first.get("issues", []) if first else []
        categories = {}
        for issue in issues:
            category = issue.get("category", "unclassified")
            categories[category] = categories.get(category, 0) + 1
        current = revision == task.plan_revision and generation == retry_generation
        outcome = None
        if repairs:
            if not current:
                outcome = "superseded"
            elif (
                task.status == "succeeded"
                and latest
                and latest["status"] == "passed"
                and artifact.get("verification", {}).get("status") == "passed"
            ):
                outcome = "published"
            elif task.status == "failed":
                outcome = (
                    "interrupted"
                    if task.error_code in INFRASTRUCTURE_ERRORS
                    else "failed"
                )
            elif task.status == "cancelled":
                outcome = "interrupted"
            else:
                outcome = "in_progress"
        attempts.append(
            {
                "revision": revision,
                "retry_generation": generation,
                "current": current,
                "first_verification_status": first["status"] if first else None,
                "first_verification_issue_count": len(issues),
                "first_verification_issue_categories": categories,
                "verification_step_attempts": len(reviews),
                "verification_step_failures": sum(
                    row.status == "failed" for row in reviews
                ),
                "repair_step_attempts": len(repairs),
                "repair_step_failures": sum(row.status == "failed" for row in repairs),
                "final_verification_status": latest["status"] if latest else None,
                "repair_outcome": outcome,
                "failed_step_attempts": sum(row.status == "failed" for row in rows),
                "infrastructure_failed_step_attempts": sum(
                    row.status == "failed" and row.error_code in INFRASTRUCTURE_ERRORS
                    for row in rows
                ),
            }
        )
    durations = [
        (row.finished_at - row.started_at).total_seconds()
        for row in steps
        if row.started_at and row.finished_at
    ]
    return {
        "retry_generation": retry_generation,
        "worker_claim_attempts": task.attempt_count,
        "repeated_step_attempts": any(row.attempt_no > 1 for row in steps),
        "step_seconds": sum(durations) if durations else None,
        "attempts": attempts,
    }


def collaboration_summary(scores, expected_pairs=None):
    dual = [row for row in scores if row["mode"] == "dual"]

    def summarize(groups):
        categories = {}
        for group in groups:
            for category, count in group["first_verification_issue_categories"].items():
                categories[category] = categories.get(category, 0) + count
        return {
            "execution_groups": len(groups),
            "reviewed_groups": sum(
                group["first_verification_status"] is not None for group in groups
            ),
            "first_verification_rejected_groups": sum(
                group["first_verification_status"] == "failed" for group in groups
            ),
            "first_verification_unknown_groups": sum(
                group["first_verification_status"] == "unknown" for group in groups
            ),
            "reported_issue_count": sum(
                group["first_verification_issue_count"] for group in groups
            ),
            "reported_issue_categories": categories,
            "repair_step_attempts": sum(
                group["repair_step_attempts"] for group in groups
            ),
            "repair_step_failures": sum(
                group["repair_step_failures"] for group in groups
            ),
            "verification_step_failures": sum(
                group["verification_step_failures"] for group in groups
            ),
            "infrastructure_failed_step_attempts": sum(
                group["infrastructure_failed_step_attempts"] for group in groups
            ),
            "repair_outcomes": {
                outcome: sum(group["repair_outcome"] == outcome for group in groups)
                for outcome in (
                    "published",
                    "failed",
                    "interrupted",
                    "in_progress",
                    "superseded",
                )
            },
        }

    all_groups = [group for row in dual for group in row["collaboration"]["attempts"]]
    grouped = {key: {} for key in expected_pairs or ()}
    for row in scores:
        grouped.setdefault((row["case_index"], row["rag"]), {})[row["mode"]] = row
    pairs = [
        modes
        for modes in grouped.values()
        if all(
            mode in modes and modes[mode]["status"] == "succeeded"
            for mode in ("single", "dual")
        )
    ]

    def compare(rows, *, active_steps=False):
        def duration(pair, mode):
            return (
                pair[mode]["collaboration"]["step_seconds"]
                if active_steps
                else pair[mode]["seconds"]
            )

        measured = [
            pair
            for pair in rows
            if all(duration(pair, mode) is not None for mode in ("single", "dual"))
        ]
        count = len(measured)
        single = (
            sum(duration(pair, "single") for pair in measured) / count
            if count
            else None
        )
        dual_seconds = (
            sum(duration(pair, "dual") for pair in measured) / count if count else None
        )
        return {
            "timing_basis": "summed_step_durations"
            if active_steps
            else "task_wall_clock",
            "successful_pairs": len(rows),
            "timed_pairs": count,
            "single_mean_seconds": single,
            "dual_mean_seconds": dual_seconds,
            "mean_extra_seconds": dual_seconds - single if count else None,
            "relative_extra_seconds": (
                (dual_seconds - single) / single if count and single else None
            ),
            "mean_extra_model_calls": (
                sum(
                    pair["dual"]["model_calls"] - pair["single"]["model_calls"]
                    for pair in rows
                )
                / len(rows)
                if rows
                else None
            ),
            "mean_extra_tool_calls": (
                sum(
                    pair["dual"]["tool_calls"] - pair["single"]["tool_calls"]
                    for pair in rows
                )
                / len(rows)
                if rows
                else None
            ),
        }

    clean_timing = compare(
        [
            pair for pair in pairs
            if all(
                pair[mode]["collaboration"]["retry_generation"] == 0
                and pair[mode]["collaboration"]["worker_claim_attempts"] <= 1
                and not pair[mode]["collaboration"]["repeated_step_attempts"]
                for mode in ("single", "dual")
            )
        ],
        active_steps=True,
    )
    complete = [
        group for group in grouped.values()
        if all(mode in group and isinstance(group[mode].get("correct"), bool)
               for mode in ("single", "dual"))
    ]
    not_cancelled = [
        group for group in complete
        if not any(group[mode]["status"] == "cancelled" for mode in ("single", "dual"))
    ]
    comparable = [
        group for group in not_cancelled
        if not any(group[mode]["status"] == "failed"
                   and group[mode].get("error_code") in INFRASTRUCTURE_ERRORS
                   for mode in ("single", "dual"))
    ]
    unpaired = sum(not all(mode in group for mode in ("single", "dual"))
                   for group in grouped.values())
    paired_quality = {
        "total_pairs": len(grouped),
        "completed_pairs": len(complete),
        "pending_pairs": len(grouped) - len(complete) - unpaired,
        "unpaired_cases": unpaired,
        "quality_pairs": len(comparable),
        "cancelled_pairs": len(complete) - len(not_cancelled),
        "infrastructure_pairs": len(not_cancelled) - len(comparable),
        "both_passed": sum(group["single"]["correct"] and group["dual"]["correct"]
                           for group in comparable),
        "single_only_passed": sum(group["single"]["correct"] and not group["dual"]["correct"]
                                  for group in comparable),
        "dual_only_passed": sum(not group["single"]["correct"] and group["dual"]["correct"]
                                for group in comparable),
        "both_failed": sum(not group["single"]["correct"] and not group["dual"]["correct"]
                           for group in comparable),
        "successful_timing_pairs": clean_timing["timed_pairs"],
        "pair_coverage": clean_timing["timed_pairs"] / len(grouped) if grouped else None,
    }
    return {
        "source": "persisted_task_steps",
        "issue_interpretation": "verifier_reported_not_expert_confirmed",
        "timing_basis": "task_started_to_finished_including_retry_gaps",
        "dual_tasks_first_review_rejected": sum(
            next(
                (
                    group["first_verification_status"]
                    for group in row["collaboration"]["attempts"]
                    if group["first_verification_status"] is not None
                ),
                None,
            )
            == "failed"
            for row in dual
        ),
        "dual_tasks_repair_attempted": sum(
            any(
                group["repair_step_attempts"]
                for group in row["collaboration"]["attempts"]
            )
            for row in dual
        ),
        "initial_execution": summarize(
            [group for group in all_groups if group["retry_generation"] == 0]
        ),
        "all_execution_history": summarize(all_groups),
        "paired_wall_clock": compare(pairs),
        "paired_without_retries": clean_timing,
        "paired_quality": paired_quality,
        "infrastructure_failures": {
            mode: sum(
                row["status"] == "failed" and row["error_code"] in INFRASTRUCTURE_ERRORS
                for row in scores
                if row["mode"] == mode
            )
            for mode in ("single", "dual")
        },
    }


def score_artifact(
    case, artifact, *, task_status=None, error_code=None, error_message=None
):
    if expected_error := case.get("expected_error_code"):
        passed = (
            task_status == "failed"
            and error_code == expected_error
            and not artifact.get("calculation")
            and (
                not case.get("expected_error_message")
                or error_message == case["expected_error_message"]
            )
        )
        return {
            "correct": passed,
            "numeric_passed": passed,
            "different_fields": [] if passed else ["expected_error_code"],
            "evidence_passed": True,
            "claim_rules_passed": True,
            "forbidden_matches": [],
            "expected_rejection": expected_error,
        }
    calculation = artifact.get("calculation") or {}
    expected = {} if case.get("plan", {}).get("analysis_kind") == "analytics" else {
        "baseline_total": case["expected_baseline"],
        "comparison_total": case["expected_comparison"],
    }
    expected.update(case.get("expected_results", {}))
    differences = [] if expected else ["expected_results"]
    for reference, standard in expected.items():
        try:
            value = result_value(calculation, reference)
        except KeyError, TypeError, ValueError, IndexError:
            differences.append(reference)
            continue
        if isinstance(value, (dict, list)):
            equal = False
        elif isinstance(standard, bool):
            equal = isinstance(value, bool) and value == standard
        elif standard is None:
            equal = value is None
        elif isinstance(value, bool) or value is None:
            equal = False
        else:
            try:
                actual, target = Decimal(str(value)), Decimal(str(standard))
                equal = (
                    actual.is_finite()
                    and target.is_finite()
                    and abs(actual - target) <= Decimal("0.00000001")
                )
            except InvalidOperation:
                equal = str(value) == str(standard)
        if not equal:
            differences.append(reference)
    claims = artifact.get("analysis", {}).get("claims", [])
    available = {str(item["id"]) for item in artifact.get("evidence", [])}
    cited = {
        str(identifier)
        for claim in claims
        for identifier in claim.get("evidence_ids", [])
    }
    evidence_passed = (
        len(cited & available) >= case.get("min_cited_sources", 0)
        and cited <= available
    )
    forbidden = [
        term
        for term in case.get("forbidden_claims", [])
        if any(term in claim["text"] for claim in claims)
    ]
    return {
        "correct": not differences and evidence_passed and not forbidden,
        "numeric_passed": not differences,
        "different_fields": differences,
        "evidence_passed": evidence_passed,
        "claim_rules_passed": not forbidden,
        "forbidden_matches": forbidden,
    }
