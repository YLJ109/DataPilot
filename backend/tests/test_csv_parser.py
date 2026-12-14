import csv

import pytest

from app.modules.datasets.parser import inspect_csv


def test_profile_preserves_text_and_counts_missing(tmp_path):
    path = tmp_path / "data.csv"
    path.write_text("code,sales\n001,100\n002, \n\n003,200\n", encoding="utf-8-sig")
    result = inspect_csv(path)
    assert result["row_count"] == 3
    assert result["columns"] == ["code", "sales"]
    assert result["missing_count"] == {"code": 0, "sales": 1}
    assert result["preview"][0] == {"code": "001", "sales": "100"}


def test_preview_is_limited_to_five_rows(tmp_path):
    path = tmp_path / "data.csv"
    path.write_text("value\n" + "1\n" * 10, encoding="utf-8")
    result = inspect_csv(path)
    assert result["row_count"] == 10
    assert len(result["preview"]) == 5


def test_quality_profile_dates_duplicates_and_candidate_keys(tmp_path):
    path = tmp_path / "quality.csv"
    path.write_text(
        "订单,日期,金额\nA,2026-04-01,10\nA,2026-04-01,10\nB,2026-05-01,20\n",
        encoding="utf-8",
    )
    result = inspect_csv(path)
    assert result["duplicate_rows"] == 1
    assert result["candidate_keys"] == []
    fields = {item["name"]: item for item in result["column_profiles"]}
    assert fields["订单"]["unique_count"] == 2
    assert fields["订单"]["duplicate_count"] == 1
    assert fields["日期"]["inferred_type"] == "date"
    assert fields["日期"]["date_max"] == "2026-05-01"


def test_distinct_values_limit_is_explicit_not_a_false_unique_key(tmp_path):
    path = tmp_path / "wide.csv"
    path.write_text("id\n" + "\n".join(str(i) for i in range(10001)), encoding="utf-8")
    profile = inspect_csv(path)
    assert profile["column_profiles"][0]["unique_count"] is None
    assert profile["column_profiles"][0]["unique_count_lower_bound"] == 10000
    assert profile["candidate_keys"] == []


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("", "表头"),
        ("a,\n1,2\n", "空列名"),
        ("a,a\n1,2\n", "重复列名"),
        ("a,b\n1\n", "列数"),
        ("a,b\n", "没有数据行"),
        ("a\x00,b\n1,2\n", "NUL"),
        ("a,b\n1,va\x00lue\n", "NUL"),
        ("a\n" + "valid\n" * 5 + "late\x00value\n", "NUL"),
        (",".join(f"c{i}" for i in range(201)), "200 列"),
        ("a\n" + "1\n" * 100_001, "10 万行"),
    ],
)
def test_invalid_csv_is_rejected(tmp_path, content, message):
    path = tmp_path / "data.csv"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        inspect_csv(path)


def test_unclosed_quote_is_rejected(tmp_path):
    path = tmp_path / "data.csv"
    path.write_text('a,b\n1,"unfinished', encoding="utf-8")
    with pytest.raises(csv.Error):
        inspect_csv(path)
