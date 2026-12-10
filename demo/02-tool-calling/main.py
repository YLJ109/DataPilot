import os
import asyncio

from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.tools import tool
from langchain_deepseek import ChatDeepSeek

@tool
def calculate_growth(previous:float,current:float)->float:
    """计算变化率,返回百分数.例如返回20表示正增长率20%

    Args:
        previous:上期销售额,必须大于0.
        current:本期销售额.

    """
    if previous<=0:
        raise ValueError("上期销售额度必须大于0")

    return (current - previous) / previous * 100

model  = ChatDeepSeek(
    model="deepseek-flash",
    api_key=os.environ["DASHSCOPE_API_KEY"],
    extra_body={"thinking":{"type":"disabled"}}
)

model_with_tools = model.bind_tools([calculate_growth])


async def main():
    messages = [
        HumanMessage(
            content="上季度销售额200万元，本季度150万元，请调用工具计算变化率。"
        )
    ]

    response = await model_with_tools.ainvoke(messages)
    messages.append(response)

    tools = {calculate_growth.name: calculate_growth}

    for call in response.tool_calls:
        selected_tool = tools[call["name"]]
        result = selected_tool.invoke(call["args"])
        print("实际计算结果：", result)

        messages.append(
            ToolMessage(
                content=str(result),
                tool_call_id=call["id"],
            )
        )

    final_response = await model.ainvoke(messages)
    print("最终回答：", final_response.content)

if __name__ == '__main__':
    asyncio.run(main())