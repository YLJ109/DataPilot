import pandas as pd


df = pd.DataFrame(
    [
        {"year": 2025, "quarter": 2, "region": "华东", "sales": 100},
        {"year": 2025, "quarter": 2, "region": "华东", "sales": 50},
        {"year": 2025, "quarter": 2, "region": "华西", "sales": 200},
        {"year": 2025, "quarter": 3, "region": "华东", "sales": 80},
        {"year": 2025, "quarter": 3, "region": "华西", "sales": 120},
        {"year": 2024, "quarter": 2, "region": "华东", "sales": 999},
    ]
)

plan = {
    "year": 2025,
    "quarters": [2, 3],
    "dimension": "region",
    "metric": "sales",
}

filtered = df.loc[(df["year"] == plan["year"]) & df["quarter"].isin(plan["quarters"])]

print("筛选结果:")
print(filtered)

result = (
    filtered
    .groupby(["quarter", plan["dimension"]])[plan["metric"]]
    .sum()
    .reset_index()
)

print("\n汇总结果（万元）：")
print(result)

# 季度从行转成列：每行一个地区，方便比较
comparison = result.pivot(
    index="region",
    columns="quarter",
    values="sales",
)

# 取计划中两个季度，前一个作为基期
previous, current = plan["quarters"]

# 变化额 = 本期 - 上期，单位：万元
comparison["变化额"] = comparison[current] - comparison[previous]

# 上期为0时，变化率无法计算，用缺失值表示
denominator = comparison[previous].where(comparison[previous] != 0)

# 变化率 = 变化额 ÷ 上期 × 100
comparison["变化率(%)"] = (
    comparison["变化额"] / denominator * 100
).round(2)

print("\n季度对比：")
print(comparison)


# 汇总两个季度的销售额
previous_total = comparison[previous].sum()
current_total = comparison[current].sum()

# 下降额为正数表示下降，为负数表示增长
total_decline = previous_total - current_total
comparison["下降额"] = comparison[previous] - comparison[current]

# 总下降为正时，计算各地区对净下降的贡献
if total_decline > 0:
    comparison["下降贡献(%)"] = (
        comparison["下降额"] / total_decline * 100
    ).round(2)

    print("\n各地区下降贡献：")
    print(comparison[["下降额", "下降贡献(%)"]])
else:
    print("\n整体没有净下降，不计算下降贡献率。")

print(f"\n上期销售额：{previous_total} 万元")
print(f"本期销售额：{current_total} 万元")
print(f"总下降额：{total_decline} 万元")