import pytest

from app.core.exception_handlers import ApiError
from app.modules.sources.query import validate_sql

ALLOWED = [
    {"schema_name": "approved", "table_name": "sales"},
    {"schema_name": "approved", "table_name": "refunds"},
]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id, amount FROM approved.sales",
        "SELECT COUNT(*) AS n, SUM(amount) AS total, ROUND(AVG(amount),2) AS average FROM approved.sales",
        "WITH totals AS (SELECT id,SUM(amount) AS amount FROM approved.sales GROUP BY id) SELECT t.id,t.amount FROM totals t",
        "SELECT s.id,SUM(r.amount) AS refund FROM approved.sales s LEFT JOIN approved.refunds r ON s.id=r.id GROUP BY s.id",
        "SELECT DATE_TRUNC('month',day) AS month, EXTRACT(YEAR FROM day) AS year, COALESCE(SUM(amount),0) AS total FROM approved.sales GROUP BY day",
        "SELECT CAST(amount AS NUMERIC(12,2)) AS amount, CASE WHEN amount>0 THEN 'positive' ELSE 'other' END AS category FROM approved.sales",
        "SELECT 'pg_sleep(1); DROP TABLE harmless' AS text FROM APPROVED.SALES -- comment\n",
    ],
)
def test_ast_accepts_explicit_readonly_business_queries(sql):
    result = validate_sql(sql, ALLOWED)
    assert ("approved", "sales") in result.tables
    assert "-- comment" not in result.sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM approved.sales; DELETE FROM approved.sales",
        "WITH x AS (DELETE FROM approved.sales RETURNING *) SELECT * FROM x",
        "SELECT * INTO public.copy FROM approved.sales",
        "SELECT * FROM approved.sales FOR UPDATE",
        "SELECT * FROM approved.sales FOR SHARE",
        "SELECT pg_sleep(1) AS x FROM approved.sales",
        "SELECT /* harmless */ pG_sLeEp(1) AS x FROM approved.sales",
        "SELECT pg_read_file('/etc/passwd') AS x FROM approved.sales",
        "SELECT set_config('transaction_read_only','off',false) AS x FROM approved.sales",
        "SELECT dblink('secret','SELECT 1') AS x FROM approved.sales",
        "SELECT lo_import('/etc/passwd') AS x FROM approved.sales",
        "SELECT public.sum(amount) AS x FROM approved.sales",
        "SELECT custom_function(amount) AS x FROM approved.sales",
        "SELECT * FROM pg_catalog.pg_authid",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM otherdb.approved.sales",
        "SELECT * FROM sales",
        "SELECT * FROM approved.secret",
        "WITH x AS (SELECT * FROM approved.sales), y AS (SELECT * FROM approved.secret) SELECT * FROM x",
        "WITH RECURSIVE x AS (SELECT * FROM approved.sales) SELECT * FROM x",
        "SELECT amount::regclass AS x FROM approved.sales",
        "SELECT id AS x,amount AS x FROM approved.sales",
        "SELECT SUM(amount) FROM approved.sales",
        "SELECT * FROM approved.sales UNION SELECT * FROM approved.refunds",
        "COPY approved.sales TO PROGRAM 'anything'",
    ],
)
def test_ast_rejects_unknown_or_unsafe_statements_before_connection(sql):
    with pytest.raises(ApiError) as rejected:
        validate_sql(sql, ALLOWED)
    assert rejected.value.status_code == 422
    assert rejected.value.code == "source_query_rejected"
