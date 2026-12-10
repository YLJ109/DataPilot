from app.modules.evaluations.scoring import score_artifact


def test_more_than_totals_and_citations_are_scored_without_model_access():
    case = {
        "expected_baseline": "300",
        "expected_comparison": "200",
        "expected_results": {"groups.0.delta": "-100"},
        "min_cited_sources": 1,
        "forbidden_claims": ["证明客户流失"],
    }
    artifact = {
        "calculation": {
            "baseline_total": "300.00",
            "comparison_total": "200.00",
            "groups": [{"delta": "-100.00"}],
        },
        "analysis": {
            "claims": [{"text": "变化集中在华西", "evidence_ids": ["source"]}]
        },
        "evidence": [{"id": "source"}],
    }
    assert score_artifact(case, artifact)["correct"]
    artifact["calculation"]["groups"][0]["delta"] = "-90"
    artifact["analysis"]["claims"][0]["text"] = "这证明客户流失"
    artifact["analysis"]["claims"][0]["evidence_ids"] = ["unknown"]
    result = score_artifact(case, artifact)
    assert result["different_fields"] == ["groups.0.delta"]
    assert not result["evidence_passed"] and not result["claim_rules_passed"]


def test_null_standard_is_distinct_from_zero():
    case = {"expected_baseline": None, "expected_comparison": "0"}
    assert score_artifact(
        case, {"calculation": {"baseline_total": None, "comparison_total": "0"}}
    )["correct"]
    assert not score_artifact(
        case, {"calculation": {"baseline_total": "0", "comparison_total": "0"}}
    )["correct"]


def test_only_expected_program_rejection_passes_not_unrelated_failure():
    case = {"expected_error_code": "calculation_failed"}
    assert score_artifact(case, {}, task_status="failed", error_code="calculation_failed")["correct"]
    assert not score_artifact(case, {}, task_status="failed", error_code="model_timeout")["correct"]
    assert not score_artifact(case, {"calculation": {"baseline_total": "1"}},
                              task_status="failed", error_code="calculation_failed")["correct"]
    assert not score_artifact(case, {}, task_status="succeeded", error_code=None)["correct"]
    case["expected_error_message"] = "至少一个比较期间没有有效记录"
    assert not score_artifact(case, {}, task_status="failed", error_code="calculation_failed",
                              error_message="金额无效")["correct"]
    assert score_artifact(case, {}, task_status="failed", error_code="calculation_failed",
                           error_message=case["expected_error_message"])["correct"]
