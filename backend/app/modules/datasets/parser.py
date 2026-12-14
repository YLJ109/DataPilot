import csv
import re
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

MAX_ROWS = 100_000
MAX_COLUMNS = 200
MAX_CELL = 65_536


def _profile(columns: list[str], rows) -> dict:
    missing = dict.fromkeys(columns, 0)
    numeric = dict.fromkeys(columns, True)
    ranges = {name: [None, None] for name in columns}
    date_ranges = {name: [None, None] for name in columns}
    dates = dict.fromkeys(columns, True)
    distinct = {name: set() for name in columns}
    truncated = set()
    distinct_count = 0
    row_hashes = set()
    duplicate_rows = 0
    preview = []
    count = 0
    for row in rows:
        count += 1
        normalized = [value.strip() for value in row]
        # 长度前缀避免分隔符导致不同记录被误认为同一行。
        fingerprint = sha256()
        for value in normalized:
            encoded = value.encode()
            fingerprint.update(len(encoded).to_bytes(4, "big"))
            fingerprint.update(encoded)
        digest = fingerprint.digest()
        duplicate_rows += int(digest in row_hashes)
        row_hashes.add(digest)
        for name, value in zip(columns, row):
            stripped = value.strip()
            if not stripped:
                missing[name] += 1
                continue
            value_hash = sha256(stripped.encode()).digest()
            if name not in truncated and value_hash not in distinct[name]:
                if len(distinct[name]) >= 10_000 or distinct_count >= 100_000:
                    truncated.add(name)
                else:
                    distinct[name].add(value_hash)
                    distinct_count += 1
            try:
                parsed_date = (
                    date.fromisoformat(stripped) if len(stripped) == 10 else None
                )
                if parsed_date is None:
                    raise ValueError
                low, high = date_ranges[name]
                date_ranges[name] = [
                    min(low, parsed_date) if low else parsed_date,
                    max(high, parsed_date) if high else parsed_date,
                ]
            except ValueError:
                dates[name] = False
            # 类型是画像提示，原始值保留；001 等编号不推断为数字。
            try:
                if len(stripped) > 32 or re.match(r"[+-]?0\d", stripped):
                    raise InvalidOperation
                number = Decimal(stripped)
                if not number.is_finite():
                    raise InvalidOperation
                low, high = ranges[name]
                ranges[name] = [
                    number if low is None else min(low, number),
                    number if high is None else max(high, number),
                ]
            except InvalidOperation:
                numeric[name] = False
        if len(preview) < 5:
            preview.append({name: value[:200] for name, value in zip(columns, row)})
    return {
        "parser_version": "tabular-v3",
        "row_count": count,
        "columns": columns,
        "missing_count": missing,
        "preview": preview,
        "duplicate_rows": duplicate_rows,
        "candidate_keys": [
            name
            for name in columns
            if not missing[name]
            and name not in truncated
            and len(distinct[name]) == count
        ],
        "column_profiles": [
            {
                "name": name,
                "inferred_type": "number"
                if numeric[name] and missing[name] < count
                else "date"
                if dates[name] and missing[name] < count
                else "text",
                "unique_count": len(distinct[name]) if name not in truncated else None,
                "unique_count_lower_bound": len(distinct[name]),
                "duplicate_count": count - missing[name] - len(distinct[name])
                if name not in truncated
                else None,
                "date_min": date_ranges[name][0].isoformat()
                if dates[name] and date_ranges[name][0]
                else None,
                "date_max": date_ranges[name][1].isoformat()
                if dates[name] and date_ranges[name][1]
                else None,
                "missing_count": missing[name],
                "missing_rate": missing[name] / count,
                "min": str(ranges[name][0])
                if numeric[name] and ranges[name][0] is not None
                else None,
                "max": str(ranges[name][1])
                if numeric[name] and ranges[name][1] is not None
                else None,
            }
            for name in columns
        ],
        "preview_limit": 5,
        "cell_preview_limit": 200,
    }


def _validated_rows(columns, rows):
    if any("\x00" in name for name in columns):
        raise ValueError("列名不能包含 NUL 字符")
    if not columns or any(not name.strip() for name in columns):
        raise ValueError("数据缺少表头或存在空列名")
    if len(columns) > MAX_COLUMNS:
        raise ValueError("最多支持 200 列")
    if any(len(name) > 128 for name in columns):
        raise ValueError("列名最多 128 个字符")
    if len(set(columns)) != len(columns):
        raise ValueError("存在重复列名")
    count = 0
    for row in rows:
        if not row:
            continue
        if len(row) != len(columns):
            raise ValueError(f"第 {count + 2} 行的列数与表头不一致")
        count += 1
        if count > MAX_ROWS:
            raise ValueError("最多支持 10 万行")
        if count * len(columns) > 1_000_000:
            raise ValueError("最多支持100万个单元格，请拆分宽表")
        if any(len(value) > MAX_CELL for value in row):
            raise ValueError("单元格内容超过长度限制")
        if any("\x00" in value for value in row):
            raise ValueError("单元格不能包含 NUL 字符")
        yield row
    if count == 0:
        raise ValueError("没有数据行")


@contextmanager
def read_table(source, file_format: str):
    """画像和分析共用的流式读取；调用方须在上下文内消费完整行迭代器。"""
    if file_format == "csv":
        text = TextIOWrapper(source, encoding="utf-8-sig", newline="")
        try:
            rows = csv.reader(text, strict=True)
            columns = next(rows, [])
            yield (
                columns,
                _validated_rows(columns, rows),
                {"format": "csv", "encoding": "utf-8-sig", "delimiter": ","},
            )
        finally:
            # 底层二进制流的生命周期由调用方管理。
            text.detach()
        return
    if file_format != "xlsx":
        raise ValueError("仅支持 CSV 或 XLSX")

    import defusedxml  # noqa: F401
    from openpyxl import load_workbook

    with ZipFile(source) as archive:
        entries = archive.infolist()
        if (
            len(entries) > 1000
            or sum(item.file_size for item in entries) > 50 * 1024 * 1024
        ):
            raise ValueError("Excel 解压后超过限制")
        if any(
            "vbaproject" in item.filename.lower()
            or "externallinks/" in item.filename.lower()
            for item in entries
        ):
            raise ValueError("不支持宏或外部链接")
    source.seek(0)
    workbook = load_workbook(source, read_only=True, data_only=False, keep_links=False)
    try:
        if len(workbook.worksheets) != 1:
            raise ValueError("请将需要分析的工作表单独保存为一个 XLSX 文件")
        sheet = workbook.worksheets[0]
        if (sheet.max_column or 0) > MAX_COLUMNS or (sheet.max_row or 0) > MAX_ROWS + 1:
            raise ValueError("Excel 超过 10 万行或 200 列限制")

        def rows():
            for cells in sheet.iter_rows():
                values = []
                for cell in cells:
                    if cell.data_type in {"f", "e"}:
                        raise ValueError("Excel 含公式或错误单元格，请先转为确定的值")
                    value = cell.value
                    if isinstance(value, datetime):
                        value = (
                            value.date().isoformat()
                            if value.time().isoformat() == "00:00:00"
                            else value.isoformat()
                        )
                    elif isinstance(value, date):
                        value = value.isoformat()
                    values.append("" if value is None else str(value))
                if any(values):
                    yield values

        iterator = rows()
        columns = next(iterator, [])
        yield (
            columns,
            _validated_rows(columns, iterator),
            {"format": "xlsx", "sheet": sheet.title},
        )
    finally:
        workbook.close()


def inspect_csv(path: Path) -> dict:
    with (
        path.open("rb") as source,
        read_table(source, "csv") as (columns, rows, metadata),
    ):
        return {**_profile(columns, rows), **metadata}


def inspect_xlsx(path: Path) -> dict:
    with (
        path.open("rb") as source,
        read_table(source, "xlsx") as (columns, rows, metadata),
    ):
        return {**_profile(columns, rows), **metadata}
