"""06：结构化提取 → 检查年份 → 人工补充 → 校验最终计划。"""

import os
import asyncio
from typing import Literal, Annotated
from langchain_deepseek import ChatDeepSeek
from pydantic import BaseModel, Field
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt

# 一、输出契约：Pydantic 在运行时校验模型或用户提供的数据。
class AnalysisPlan(BaseModel):
    # Annotated 给每个整数添加约束；min_length 约束整个列表。
    quarters: list[Annotated[int, Field(ge=1, le=4)]] = Field(
        min_length=1,
        description="需要分析的季度",
    )

    # 允许值为 None，但没有默认值，所以输出中仍必须包含 year 字段。
    year: int | None = Field(
        description="分析年份，用户没提供则返回null，不推测",
    )

    metric: Literal["sales", "order_count"] = Field(
        description="sales表示销售额，order_count表示订单数",
    )

    dimension: Literal["region", "product"] | None = Field(
        description="region表示地区，product表示产品；不分组时返回null",
    )

# 二、模型与结构化输出：将自然语言转换为 AnalysisPlan。
# 密钥应通过 DEEPSEEK_API_KEY 环境变量提供，避免写入源码。
model = ChatDeepSeek(
    model="deepseek-flash",
    api_key=os.environ["DASHSCOPE_API_KEY"],
    timeout=30,
    max_retries=0,
    extra_body={"thinking":{"type":"disabled"}}
)

# function_calling 借助工具调用格式输出字段；这里不执行业务工具。
planner = model.with_structured_output(
    AnalysisPlan,
    method="function_calling",
)

# 三、图状态：TypedDict 声明字段形状，不负责运行时校验。
class AnalysisState(TypedDict):
    question: str
    plan: dict  # checkpoint 保存普通字典，避免恢复自定义 Python 对象。

# 四、节点与路由：节点返回需要更新的字段，不必返回完整状态。
async def extract(state: AnalysisState):
    # ainvoke 等待完整的结构化结果，而非逐段输出。
    plan = await planner.ainvoke(state["question"])
    # 转为可序列化数据；question 字段仍保留在图状态中。
    return {"plan": plan.model_dump(mode="json")}


def route_plan(state: AnalysisState):
    # 只检查年份是否缺失；有年份就直接结束，不再询问。
    if state["plan"]["year"] is None:
        return "confirm"
    return END


def confirm(state: AnalysisState):
    # 首次执行暂停；Command(resume=年份) 恢复后，该表达式返回年份。
    # 恢复时节点会从头执行，因此 interrupt 前不要放不可重复的操作。
    year = interrupt({"question": "请提供分析年份："})

    # 复制原计划并覆盖年份，保留季度等其他字段。
    data = {**state["plan"], "year": year}
    # 用户输入也必须重新校验，不能只更新字典就认定合法。
    plan = AnalysisPlan.model_validate(data)

    return {"plan": plan.model_dump(mode="json")}


# 五、建图：START → extract → 缺年份则 confirm → END。
builder = StateGraph(AnalysisState)

builder.add_node("extract", extract)
builder.add_node("confirm", confirm)

builder.add_edge(START, "extract")
# 路由函数的返回值映射到下一节点；此处不调用模型判断。
builder.add_conditional_edges(
    "extract",
    route_plan,
    {"confirm": "confirm", END: END},
)
builder.add_edge("confirm", END)

# 内存检查点支持当前进程中的暂停恢复；程序退出后状态丢失。
graph = builder.compile(checkpointer=InMemorySaver())


# 六、运行入口：发起流程，有中断时读取用户输入并恢复。
async def main():
    # 恢复必须使用与首次调用相同的 thread_id，才能找到对应状态。
    config = {"configurable": {"thread_id": "demo-06"}}

    result = await graph.ainvoke(
        {"question": "比较2025年第二季度和第三季度的销售额，按地区分组。"},
        config=config,
    )

    # 已提供年份时没有中断，跳过整个确认分支。
    if result.get("__interrupt__"):
        print(result["__interrupt__"][0].value)

        # 先在输入端检查整数与范围，非法输入留在此处重新输入。
        while True:
            try:
                year = int(input("年份："))
                if not 1 <= year <= 9999:
                    raise ValueError
                break
            except ValueError:
                print("请输入1到9999之间的整数年份。")

        # resume 传回的是年份整数，不是“是否恢复”的布尔开关。
        result = await graph.ainvoke(
            Command(resume=year),
            config=config,
        )

    # 图中保存字典，输出前恢复为经过校验的 Pydantic 对象。
    plan = AnalysisPlan.model_validate(result["plan"])
    print(plan.model_dump_json(indent=2))

    metric_names = {
        "sales": "销售额",
        "order_count": "订单数",
    }

    dimension_names = {
        "region": "地区",
        "product": "产品",
    }

    print(f"分析指标：{metric_names[plan.metric]}")
    print(f"分析年份：{plan.year}")
    print(f"分析季度：{plan.quarters}")

    if plan.dimension is None:
        print("分组方式：不分组")
    else:
        print(f"分组方式：按{dimension_names[plan.dimension]}")

# 直接运行文件才启动事件循环；被其他文件导入时不会自动请求模型。
if __name__ == '__main__':
    asyncio.run(main())
