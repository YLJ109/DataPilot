import os
import asyncio
import json
from time import perf_counter

from langchain_deepseek import ChatDeepSeek
from pydantic import BaseModel, Field

# 已经由程序校验过的数字
data = {"previous": 350, "current": 200, "decline": 150}

# expected表示审核者应给出的判断
cases = [
    {
        "id": "correct",
        "text": "销售额从350万元下降到200万元，减少150万元。",
        "expected": True,
    },
    {
        "id": "wrong_number",
        "text": "销售额从350万元下降到200万元，减少100万元。",
        "expected": False,
    },
    {
        "id": "wrong_direction",
        "text": "销售额从350万元增长到200万元。",
        "expected": False,
    },
    {
        "id": "unsupported_cause",
        "text": "销售额下降150万元，主要原因是客户大量流失。",
        "expected": False,
    },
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
    correct = 0
    errors = 0
    total_seconds = 0
    for case in cases:
        started = perf_counter()

        try:
            review = await reviewer.ainvoke(
                "检查文字中的数字,变化方向和原因判断."
                "数字不包含原因信息,任何无依据的断言都应拒绝.\n"
                f"已验证数据{json.dumps(data,ensure_ascii=False)}\n"
                f"待审核文字:{case["text"]}"
            )

            passed = review.supported == case["expected"]
            correct += int(passed)

            print(
                case["id"],
                f"预期={case['expected']}",
                f"实际={review.supported}",
                f"判对={passed}"
            )
            print("理由:",review.reason)

        except Exception as error:
            errors+=1
            print(case["id"],"调佣失败:",type(error).__name__)

        elapsed = perf_counter() - started
        total_seconds+=elapsed
        print(f"耗时间:{elapsed:.2f}秒\n")

    print(f"审核判断正确：{correct}/{len(cases)}")
    print(f"正确率：{correct / len(cases):.0%}")
    print(f"调用失败：{errors}")
    print(f"总耗时：{total_seconds:.2f}秒")

if __name__ == "__main__":
    asyncio.run(main())

