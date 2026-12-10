from task_support import PLAN

from app.modules.reports.rendering import csv_cell, render_export


def test_html_contains_human_readable_results_and_escapes_untrusted_content():
    content = {
        "plan": PLAN,
        "analysis": {
            "claims": [{"text": "<script>alert(1)</script>", "kind": "observation"}]
        },
        "calculation": {
            "currency": "CNY",
            "baseline_total": "300.00",
            "comparison_total": "200.00",
            "delta": "-100.00",
            "groups": [],
        },
        "evidence": [],
        "dataset_version_id": "version",
        "source_sha256": "digest",
    }
    body, media = render_export("销售报告", content, "html")
    assert media == "text/html"
    assert "300.00" in body and "统计口径" in body
    assert "<script>" not in body and "&lt;script&gt;" in body
    assert csv_cell("=HYPERLINK('malicious')").startswith("'")
    assert csv_cell("-123.00") == "-123.00"
