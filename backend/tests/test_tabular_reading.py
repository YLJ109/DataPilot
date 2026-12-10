from datetime import datetime
from hashlib import sha256

import pytest

from app.modules.artifacts.service import ArtifactSource
from app.modules.datasets.analysis import read_analysis_rows
from app.modules.datasets.parser import inspect_csv, inspect_xlsx


def source(path, name):
    raw = path.read_bytes()
    return ArtifactSource(path, name, len(raw), sha256(raw).hexdigest())


def test_excel_dates_and_text_match_profile_and_analysis(tmp_path):
    from openpyxl import Workbook

    path = tmp_path / "stored-without-extension"
    book = Workbook()
    book.active.append(["日期", "编号", "金额"])
    book.active.append([datetime(2026, 4, 1), "001", 100])
    book.active.append([datetime(2026, 4, 2, 12, 30), "002", 200])
    book.save(path)
    book.close()
    rows = read_analysis_rows(source(path, "sales.xlsx"))
    profile = inspect_xlsx(path)
    assert profile["preview"] == rows
    assert rows[0] == {"日期": "2026-04-01", "编号": "001", "金额": "100"}
    assert rows[1]["日期"] == "2026-04-02T12:30:00"


@pytest.mark.parametrize("content", ["a,\n1,2\n", "a,a\n1,2\n", "a,b\n1\n", "a,b\n"])
def test_profile_and_analysis_reject_same_invalid_table(tmp_path, content):
    path = tmp_path / "stored"
    path.write_text(content, encoding="utf-8-sig")
    with pytest.raises(ValueError) as profile_error:
        inspect_csv(path)
    with pytest.raises(ValueError) as analysis_error:
        read_analysis_rows(source(path, "sales.csv"))
    assert str(profile_error.value) == str(analysis_error.value)


def test_analysis_checks_integrity_before_parsing(tmp_path):
    path = tmp_path / "stored"
    path.write_bytes(b"amount\n100\n")
    original = source(path, "sales.csv")
    path.write_bytes(b"amount\n999\n")
    with pytest.raises(ValueError, match="完整性"):
        read_analysis_rows(original)


@pytest.mark.parametrize("entry", ["xl/vbaProject.bin", "xl/externalLinks/link.xml"])
def test_both_readers_reject_macro_and_external_link_packages(tmp_path, entry):
    from zipfile import ZipFile

    path = tmp_path / "stored"
    with ZipFile(path, "w") as archive:
        archive.writestr(entry, "untrusted")
    for operation in (
        lambda: inspect_xlsx(path),
        lambda: read_analysis_rows(source(path, "sales.xlsx")),
    ):
        with pytest.raises(ValueError, match="宏或外部链接"):
            operation()
