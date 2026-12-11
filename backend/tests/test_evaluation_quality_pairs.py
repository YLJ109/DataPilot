from app.modules.evaluations.scoring import collaboration_summary, score_artifact


def row(case, mode, correct, *, status="succeeded", error=None):
    return {
        "case_index": case, "rag": True, "mode": mode, "correct": correct,
        "status": status, "error_code": error, "seconds": 10,
        "model_calls": 1, "tool_calls": 1,
        "collaboration": {"attempts": [], "retry_generation": 0,
                          "worker_claim_attempts": 1, "repeated_step_attempts": False,
                          "step_seconds": 5},
    }


def test_quality_pairs_keep_failed_pending_unpaired_and_correct_rejections_visible():
    rows = [
        row(0, "single", True), row(0, "dual", True),
        row(1, "single", True), row(1, "dual", False, status="failed"),
        row(2, "single", False), row(2, "dual", True),
        row(3, "single", False), row(3, "dual", False),
        row(4, "single", False, status="failed", error="model_timeout"), row(4, "dual", True),
        row(5, "single", None, status="pending"), row(5, "dual", True),
        row(6, "single", True),
        row(7, "single", True, status="failed", error="calculation_failed"),
        row(7, "dual", True, status="failed", error="calculation_failed"),
    ]
    result = collaboration_summary(rows)["paired_quality"]
    assert result == {
        "total_pairs": 8, "completed_pairs": 6, "pending_pairs": 1,
        "unpaired_cases": 1, "quality_pairs": 5, "infrastructure_pairs": 1, "cancelled_pairs": 0,
        "both_passed": 2, "single_only_passed": 1, "dual_only_passed": 1,
        "both_failed": 1, "successful_timing_pairs": 3, "pair_coverage": 3 / 8,
    }
    assert collaboration_summary([])["paired_quality"]["pair_coverage"] is None


def test_generic_scoring_uses_exact_column_paths_and_boolean_types():
    case = {"plan": {"analysis_kind": "analytics"}, "expected_results": {
        "/columns/净额.CNY~1月~0/mean": "2.5", "/forecast/0/value": "3",
        "finite_valid": True, "unavailable": None,
    }}
    artifact = {"calculation": {"columns": {"净额.CNY/月~": {"mean": 2.5}},
                                "forecast": [{"value": 3}], "finite_valid": True,
                                "unavailable": None}}
    assert score_artifact(case, artifact)["correct"]
    artifact["calculation"]["finite_valid"] = 1
    assert score_artifact(case, artifact)["different_fields"] == ["finite_valid"]
    artifact["calculation"]["finite_valid"] = True
    del artifact["calculation"]["unavailable"]
    assert score_artifact(case, artifact)["different_fields"] == ["unavailable"]


def test_numeric_standard_cannot_accept_boolean_or_non_finite_result():
    case = {"plan": {"analysis_kind": "analytics"}, "expected_results": {"value": "1"}}
    for value in (True, "NaN", "Infinity", None):
        assert not score_artifact(case, {"calculation": {"value": value}})["correct"]


def test_missing_generic_standard_cannot_pass_vacuously():
    result = score_artifact({"plan": {"analysis_kind": "analytics"}}, {})
    assert not result["correct"]
    assert result["different_fields"] == ["expected_results"]


def test_cancelled_pairs_and_not_created_groups_cannot_create_quality_wins_or_hide_denominator():
    rows = [row(0, "single", False, status="cancelled"), row(0, "dual", True)]
    result = collaboration_summary(rows, [(0, True), (1, True), (1, False)])["paired_quality"]
    assert result["total_pairs"] == 3 and result["unpaired_cases"] == 2
    assert result["completed_pairs"] == result["cancelled_pairs"] == 1
    assert result["quality_pairs"] == result["dual_only_passed"] == 0
    assert result["pair_coverage"] == 0


def test_scalar_standards_cannot_accept_containers_or_nonexistent_array_pointers():
    for reference, standard, calculation in (
        ("value", "{}", {"value": {}}),
        ("value", "[1]", {"value": [1]}),
        ("/forecast/-1/value", "2", {"forecast": [{"value": 1}, {"value": 2}]}),
        ("/forecast/01/value", "2", {"forecast": [{"value": 1}, {"value": 2}]}),
        ("/forecast/2/value", "2", {"forecast": [{"value": 1}, {"value": 2}]}),
    ):
        case = {"plan": {"analysis_kind": "analytics"}, "expected_results": {reference: standard}}
        assert not score_artifact(case, {"calculation": calculation})["correct"]
