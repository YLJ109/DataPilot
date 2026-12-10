"""离线评分只读取冻结标准与公开产物，不把标准答案传给模型。"""

from decimal import Decimal, InvalidOperation


def score_artifact(case, artifact, *, task_status=None, error_code=None, error_message=None):
    if expected_error := case.get("expected_error_code"):
        passed = (task_status == "failed" and error_code == expected_error
                  and not artifact.get("calculation")
                  and (not case.get("expected_error_message")
                       or error_message == case["expected_error_message"]))
        return {
            "correct": passed, "numeric_passed": passed,
            "different_fields": [] if passed else ["expected_error_code"],
            "evidence_passed": True, "claim_rules_passed": True,
            "forbidden_matches": [], "expected_rejection": expected_error,
        }
    calculation = artifact.get("calculation") or {}
    expected = {
        "baseline_total": case["expected_baseline"],
        "comparison_total": case["expected_comparison"],
        **case.get("expected_results", {}),
    }
    differences = []
    for reference, standard in expected.items():
        value = calculation
        try:
            for part in reference.split("."):
                value = value[int(part)] if isinstance(value, list) else value[part]
        except KeyError, TypeError, ValueError, IndexError:
            differences.append(reference)
            continue
        if standard is None:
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
