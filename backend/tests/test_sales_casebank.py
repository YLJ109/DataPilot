import csv
import json
from pathlib import Path

import pytest

from app.modules.agents.contracts import AnalysisPlan
from app.modules.evaluations.scoring import score_artifact
from app.modules.execution.calculator import calculate
from app.modules.validation.checks import independent_check

FIXTURES = Path(__file__).parent / "fixtures/evaluations"
BANK = json.loads((FIXTURES / "sales_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", BANK["cases"], ids=lambda case: case["question"])
def test_frozen_sales_standards(case):
    with (FIXTURES / "sales.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    plan = AnalysisPlan.model_validate(case["plan"]).model_dump(mode="json")
    if case.get("expected_error"):
        with pytest.raises(ValueError, match=case["expected_error"]):
            calculate(rows, plan)
        return
    result = calculate(rows, plan)
    assert independent_check(rows, plan, result)["passed"]
    score = score_artifact(case, {"calculation": result})
    assert score["correct"], score


@pytest.mark.parametrize(
    "case",
    [c for c in BANK["cases"] if not c.get("expected_error")],
    ids=lambda c: c["question"],
)
@pytest.mark.parametrize("fault", ["cent", "duplicate"])
def test_independent_review_rejects_mutated_sales(case, fault):
    from decimal import Decimal

    with (FIXTURES / "sales.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    plan = AnalysisPlan.model_validate(case["plan"]).model_dump(mode="json")
    result = calculate(rows, plan)
    assert independent_check(rows, plan, result)["passed"]
    if fault == "cent":
        result["comparison_total"] = str(
            Decimal(result["comparison_total"]) + Decimal("0.01")
        )
    else:
        result["groups"].append(dict(result["groups"][0]))
    assert not independent_check(rows, plan, result)["passed"]
