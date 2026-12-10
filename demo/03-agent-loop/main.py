
import os
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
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

async def agent(state:MessagesState):
    response = await model_with_tools.ainvoke(state["messages"])
    return {"messages":[response]}

builder = StateGraph(MessagesState)

builder.add_node("agent",agent)
builder.add_node("tools",ToolNode([calculate_growth]))

builder.add_edge(START,"agent")
builder.add_conditional_edges(
    "agent",
    tools_condition,
    {"tools":"tools",END:END}
)

builder.add_edge("tools","agent")

graph = builder.compile()

async def main():
    result = await graph.ainvoke(
        {
            "messages": [
                HumanMessage(
                    content="上季度销售额200万元，本季度150万元，计算变化率。"
                )
            ]
        },
        config={"recursion_limit": 6},
    )

    for message in result["messages"]:
        message.pretty_print()


if __name__ == "__main__":
    asyncio.run(main())