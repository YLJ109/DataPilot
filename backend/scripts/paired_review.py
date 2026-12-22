"""Fixed-plan model comparison on synthetic sales fixtures. No account records."""

import asyncio
import csv
import json
import sys
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

from openai import AsyncOpenAI

from app.core.config import Settings
from app.modules.agents.contracts import AnalysisPlan
from app.modules.execution.calculator import calculate


async def main():
    settings = Settings()
    root = Path("tests/fixtures/evaluations")
    bank = json.loads((root / "sales_cases.json").read_text("utf8"))["cases"]
    assert len(bank) == 40
    csvtext = (root / "sales.csv").read_text("utf-8-sig")
    rows = list(csv.DictReader(csvtext.splitlines()))
    out = Path("storage") / ("paired-" + uuid4().hex + ".json")
    out.parent.mkdir(exist_ok=True)
    print(out, flush=True)
    results = []
    async with AsyncOpenAI(
        api_key=settings.dashscope_api_key.get_secret_value(),
        base_url=str(settings.bailian_base_url),
        timeout=20,
        max_retries=0,
    ) as client:

        async def ask(prompt):
            start = time.perf_counter()
            if len(prompt.encode()) > 4500:
                raise ValueError("oversize")
            res = await client.chat.completions.create(
                model="qwen-plus",
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=128,
                response_format={"type": "json_object"},
                extra_body={"enable_thinking": False},
            )
            return dict(
                text=res.choices[0].message.content,
                seconds=round(time.perf_counter() - start, 3),
                input=res.usage.prompt_tokens,
                output=res.usage.completion_tokens,
            )

        def correct(answer, target):
            try:
                obj = json.loads(answer["text"])
                if target is None:
                    return obj == {"reject": True}
                return obj.get("reject") is False and all(
                    Decimal(str(obj[k])) == Decimal(str(target[k]))
                    for k in ("baseline_total", "comparison_total")
                )
            except InvalidOperation, KeyError, TypeError, ValueError, AttributeError:
                return False

        sem = asyncio.Semaphore(2)

        async def pair(i, c):
            plan = AnalysisPlan.model_validate(c["plan"]).model_dump(mode="json")
            if c.get("expected_error"):
                target = None
            else:
                target = calculate(rows, plan)
            question = (
                c["question"]
                + "\n"
                + json.dumps(c["plan"], ensure_ascii=False)
                + "\n"
                + csvtext
                + "\n按给定计划计算两期数值，金额保留两位。只输出JSON：有效时返回reject=false及baseline_total、comparison_total；无有效数据时仅返回reject=true。"
            )
            async with sem:
                a = await ask("你是销售分析员。" + question)
                b = await ask(
                    "你是独立复核员，根据原始数据复算，发现错误直接更正，否则保留答案。"
                    + question
                    + "\n待核查："
                    + a["text"]
                )
                results.append(
                    dict(
                        i=i,
                        a=a,
                        b=b,
                        first=correct(a, target),
                        review=correct(b, target),
                    )
                )
                out.write_text(json.dumps(results, ensure_ascii=False), "utf8")
                print(len(results), flush=True)

        await pair(0, bank[0])
        await asyncio.gather(*(pair(i, c) for i, c in enumerate(bank) if i))


if __name__ == "__main__" and sys.argv[1:] == ["--run"]:
    asyncio.run(main())
