import pytest

from app.modules.datasets.parser import inspect_xlsx


@pytest.fixture
def workbook(tmp_path):
    pytest.importorskip("defusedxml")
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    path = tmp_path / "input"
    yield book, path
    book.close()


def test_xlsx_reads_actual_cells(workbook):
    book, path = workbook
    book.active.append(["region", "sales"])
    book.active.append(["华东", 100])
    book.save(path)
    result = inspect_xlsx(path)
    assert result["preview"] == [{"region": "华东", "sales": "100"}]
    assert result["column_profiles"][1]["inferred_type"] == "number"


def test_xlsx_rejects_formulas(workbook):
    book, path = workbook
    book.active.append(["value"])
    book.active.append(["=SUM(1,2)"])
    book.save(path)
    with pytest.raises(ValueError, match="公式"):
        inspect_xlsx(path)


def test_xlsx_requires_explicit_single_sheet(workbook):
    book, path = workbook
    book.create_sheet("second")
    book.save(path)
    with pytest.raises(ValueError, match="工作表"):
        inspect_xlsx(path)
