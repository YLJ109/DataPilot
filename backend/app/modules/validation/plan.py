def validate_plan_columns(plan, base_profile, related_profiles):
    columns = set(base_profile["columns"])
    if getattr(plan, "analysis_kind", None) == "analytics":
        parameters = plan.parameters.model_dump()
        required = (parameters.get("columns") or list(columns)) if plan.operation == "describe" else [
            parameters[key] for key in ("group_column", "column", "x_column", "y_column", "date_column", "value_column") if key in parameters
        ]
        if not set(required) <= columns:
            raise ValueError("通用分析计划包含不存在的字段")
        return
    for join in plan.joins:
        if join.version_id not in related_profiles:
            raise ValueError("计划使用了未绑定的关联数据版本")
        right = set(related_profiles[join.version_id]["columns"])
        if join.left_key not in columns or join.right_key not in right:
            raise ValueError("关联键不存在")
        if join.kind == "refund":
            if join.amount_column not in right:
                raise ValueError("退款金额字段不存在")
            added = {f"{join.alias}.{join.amount_column}"}
        else:
            added = {f"{join.alias}.{column}" for column in right}
        if added & columns:
            raise ValueError("关联生成字段与已有字段重名，请更换关联别名")
        columns.update(added)
    required = {
        plan.date_column,
        plan.amount_column,
        *plan.filters,
        *plan.subtract_columns,
    }
    if plan.dimension_column:
        required.add(plan.dimension_column)
    required.update(plan.dimension_columns)
    if plan.order_column:
        required.add(plan.order_column)
    if plan.refund_column:
        required.add(plan.refund_column)
    if not required <= columns:
        raise ValueError("计划包含数据中不存在的字段")
