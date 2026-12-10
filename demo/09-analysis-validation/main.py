import os
import asyncio
import json

from langchain_deepseek import ChatDeepSeek
from pydantic import BaseModel, Field



# 分析环节产出的候选结果，金额单位：万元
candidate = {
    "previous": 350,
    "current": 200,
    "decline": 150,
}


# 原始数据独立提供给验证环节
rows = [
    {"quarter": 2, "sales": 100},
    {"quarter": 2, "sales": 50},
    {"quarter": 2, "sales": 200},
    {"quarter": 3, "sales": 80},
    {"quarter": 3, "sales": 120},
]

def validate_result(rows:list[dict],candidate:dict)->dict:
    previous = sum(row["sales"] for row in rows if row["quarter"] == 2)
    current = sum(row["sales"] for row in rows if row["quarter"] == 3)

    expected = {
        "previous":previous,
        "current":current,
        "decline":previous-current
    }

    return {
        "passed":candidate == expected,
        "expected":expected
    }

model = ChatDeepSeek(
    model = "deepseek-flash",
    api_key=os.environ["DASHSCOPE_API_KEY"],
    timeout=30,
    max_retries=0,
    extra_body={"thinking":{"type":"disabled"}}
)

class ReviewResult(BaseModel):
    supported:bool = Field(description="解析是否完全得到数据支持")
    reason:str = Field(description="通过或不通过的具体理由")

reviewer = model.with_structured_output(
    ReviewResult,
    method="function_calling"
)

async def main():
    validation = validate_result(rows,candidate)
    print("程序校验:",validation)

    if not validation["passed"]:
        print("结果不一致,禁止生成解释.")
        return

    response = await model.ainvoke(
        "请根据以下已校验结果，用两句话描述销售额变化。"
        "金额单位为万元，不推测变化原因。\n"
        + json.dumps(candidate, ensure_ascii=False))

    print("模型解释：", response.content)

    # 放到 reviewer.ainvoke 前面
    # 审核模型实际生成的解释
    text_to_review = response.content

    review = await reviewer.ainvoke(
        "你是结果复核者。检查文字中的数字、变化方向和原因判断。"
        "数据只支持变化描述，不支持推断促销、客户流失等原因。"
        "有任何无依据的断言，supported应为false。\n"
        f"已验证数据：{json.dumps(candidate, ensure_ascii=False)}\n"
        f"待审核文字：{text_to_review}"  # 改这里
    )

    print("复核结果：", review.model_dump())

    # 模型复核未通过，也不发布
    if not review.supported:
        print("复核不通过：", review.reason)
        return

    print("可发布解释：", text_to_review)
if __name__ == "__main__":
    asyncio.run(main())