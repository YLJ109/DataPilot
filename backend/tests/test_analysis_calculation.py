import csv
import io

import pytest
from task_support import CSV, PLAN

from app.modules.agents.contracts import AnalysisPlan
from app.modules.execution.calculator import calculate
from app.modules.validation.checks import check_claims, independent_check


def rows():
    return list(csv.DictReader(io.StringIO(CSV)))


def test_exact_money_and_independent_tamper_detection():
    result = calculate(rows(), PLAN)
    assert result["baseline_total"] == "300.00"
    assert result["comparison_total"] == "200.00"
    assert independent_check(rows(), PLAN, result)["passed"]
    result["comparison_total"] = "200.01"
    assert not independent_check(rows(), PLAN, result)["passed"]


def test_group_tampering_and_duplicate_groups_are_rejected():
    result = calculate(rows(), PLAN)
    result["groups"][1] = result["groups"][0]
    assert not independent_check(rows(), PLAN, result)["passed"]


@pytest.mark.parametrize("value", ["NaN", "Infinity", "1.001", "", "1e20"])
def test_invalid_amount_fails_instead_of_silent_coercion(value):
    data = rows()
    data[0]["金额"] = value
    with pytest.raises(ValueError):
        calculate(data, PLAN)


def test_zero_denominator_and_offsetting_group_contributions():
    data = rows()
    data[0]["金额"], data[1]["金额"] = "-200.00", "200.00"
    result = calculate(data, PLAN)
    assert result["growth_rate"] is None
    assert independent_check(data, PLAN, result)["passed"]
    assert float(result["groups"][0]["contribution"]) > 1


def test_plan_rejects_overlapping_periods():
    with pytest.raises(ValueError):
        AnalysisPlan.model_validate({**PLAN, "comparison": PLAN["baseline"]})


def test_claims_require_existing_result_and_evidence_references():
    candidate = {
        "claims": [
            {
                "kind": "observation", "text": "变化",
                "result_refs": ["groups.99.delta"],
                "evidence_ids": ["invented"],
            }
        ]
    }
    assert len(check_claims(candidate, calculate(rows(), PLAN), [])) == 2
