"""受控多表准备：明确粒度、先聚合退款，再进行多对一关联。"""

from decimal import Decimal, InvalidOperation


def prepare_rows(base_rows, related_rows, joins):
    rows = [dict(row) for row in base_rows]
    evidence = []
    for spec in joins:
        alias, left_key, right_key = spec["alias"], spec["left_key"], spec["right_key"]
        source = related_rows[spec["version_id"]]
        existing_columns = {column for row in rows for column in row}
        output_columns = (
            {f"{alias}.{spec['amount_column']}"}
            if spec["kind"] == "refund"
            else {f"{alias}.{column}" for row in source for column in row}
        )
        if output_columns & existing_columns:
            raise ValueError("关联生成字段与已有字段重名，请更换关联别名")
        added_columns = 1 if spec["kind"] == "refund" else max((len(row) for row in source), default=0)
        if len(rows) * (max((len(row) for row in rows), default=0) + added_columns) > 1_000_000:
            raise ValueError("关联结果超过一百万单元格限制")
        if any(left_key not in row or not row[left_key].strip() for row in rows):
            raise ValueError("主表关联键缺失")
        if any(right_key not in row or not row[right_key].strip() for row in source):
            raise ValueError("关联表主键缺失")
        left_values = {row[left_key] for row in rows}
        index = {}
        if spec["kind"] == "refund":
            if len(left_values) != len(rows):
                raise ValueError(
                    "退款关联要求主表每个关联键只有一行，不能将订单退款重复分配到订单行"
                )
            column = spec["amount_column"]
            for row in source:
                try:
                    amount = Decimal(row[column])
                    if (
                        not amount.is_finite()
                        or amount < 0
                        or amount.as_tuple().exponent < -2
                        or amount > Decimal("1e15")
                    ):
                        raise ValueError
                except KeyError, ValueError, InvalidOperation:
                    raise ValueError("退款金额必须为非负、最多两位小数的金额") from None
                key = row[right_key]
                index[key] = index.get(key, Decimal(0)) + amount
            if set(index) - left_values:
                raise ValueError("退款表存在无法关联的订单，必须先明确处理口径")
            for row in rows:
                row[f"{alias}.{column}"] = str(index.get(row[left_key], Decimal(0)))
        else:
            for row in source:
                key = row[right_key]
                if key in index:
                    raise ValueError("维表关联键不唯一，关联会放大金额")
                index[key] = row
            if left_values - set(index):
                raise ValueError("主表存在未匹配的维度键")
            for row in rows:
                row.update(
                    {
                        f"{alias}.{key}": value
                        for key, value in index[row[left_key]].items()
                    }
                )
        evidence.append(
            {
                "alias": alias,
                "kind": spec["kind"],
                "base_rows": len(base_rows),
                "result_rows": len(rows),
                "related_rows": len(source),
                "related_keys": len(index),
                "grain_check": "passed",
            }
        )
    return rows, evidence
