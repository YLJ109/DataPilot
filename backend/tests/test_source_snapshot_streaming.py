import asyncio
import csv
from contextlib import asynccontextmanager
from io import StringIO
from types import SimpleNamespace

import pytest

from app.core.exception_handlers import ApiError
from app.modules.sources import query, service


def stub_export(monkeypatch, mode, records, *, name="id", maximum=2_000_000):
    calls = []

    class Client:
        def cursor(self, sql, *, prefetch):
            calls.append((sql, prefetch))
            return records()

    @asynccontextmanager
    async def connection(*args):
        yield Client()

    async def columns(*args):
        return [{"column_name": name}]

    monkeypatch.setattr(service, "connection", connection)
    monkeypatch.setattr(query, "connection", connection)
    monkeypatch.setattr(service, "columns", columns)
    monkeypatch.setattr(query, "prepare_query", columns)
    source = SimpleNamespace(allowed_tables=[{"schema_name": "approved", "table_name": "sales"}])
    settings = SimpleNamespace(upload_max_bytes=maximum)
    operation = (service.snapshot_csv(source, settings, "approved", "sales") if mode == "table"
                 else query.query_csv(source, settings, f'SELECT "{name}" FROM approved.sales'))
    return operation, calls


@pytest.mark.parametrize("mode", ["table", "query"])
@pytest.mark.parametrize("total", [2, 100001])
@pytest.mark.parametrize("name", ["id", "_dp_snapshot_count"])
def test_snapshot_uses_one_streaming_query_with_bounded_prefetch(monkeypatch, mode, total, name):
    consumed = []

    async def records():
        for index in range(1, total + 1):
            consumed.append(index)
            yield {name: str(index)}
        if total > 100000:
            raise AssertionError("Over-limit data must stop the stream")

    operation, calls = stub_export(monkeypatch, mode, records, name=name)
    if total > 100000:
        with pytest.raises(ApiError) as failure:
            asyncio.run(operation)
        assert failure.value.status_code == 422 and failure.value.code == "source_row_limit"
        assert len(consumed) == 100001
    else:
        output = asyncio.run(operation)
        assert list(csv.reader(StringIO(output.getvalue().decode("utf-8-sig")))) == [[name], ["1"], ["2"]]
        assert consumed == [1, 2]
    assert len(calls) == 1
    assert "OVER" not in calls[0][0] and "LIMIT 100001" in calls[0][0]
    assert calls[0][0].count("approved") == 1
    assert calls[0][1] == 100


@pytest.mark.parametrize("mode", ["table", "query"])
@pytest.mark.parametrize("boundary", ["cell", "size"])
def test_snapshot_stops_consuming_immediately_when_resource_limit_is_hit(monkeypatch, mode, boundary):
    async def records():
        yield {"id": "x" * (65537 if boundary == "cell" else 20)}
        raise AssertionError("No more rows may be consumed after a resource limit")

    operation, calls = stub_export(monkeypatch, mode, records, maximum=10)
    with pytest.raises(ApiError) as failure:
        asyncio.run(operation)
    assert failure.value.code == ("source_cell_limit" if boundary == "cell" else "source_size_limit")
    assert len(calls) == 1


def test_prefetch_keeps_the_existing_worst_case_cell_bound():
    for count in range(1, 201):
        prefetch = service.snapshot_prefetch([{}] * count)
        assert 10 <= prefetch <= 100
        assert prefetch * count <= 2000
    assert service.snapshot_prefetch([{}] * 200) == 10
