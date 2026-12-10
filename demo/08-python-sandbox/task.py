# 容器内执行的分析代码

import csv
import json

totals = {}

# 读取容器内的只读数据文件
with open("/input.csv", encoding="utf-8", newline="") as file:
    for row in csv.DictReader(file):
        region = row["region"]
        sales = int(row["sales"])
        totals[region] = totals.get(region, 0) + sales

# 标准输出只返回JSON，方便宿主解析
print(json.dumps(totals, ensure_ascii=False))