
import os
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
import asyncio
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt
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



def approval(state: MessagesState):
    approved = interrupt(
        {
            "question": "是否允许执行以下工具？",
            "tool_calls": state["messages"][-1].tool_calls,
        }
    )

    if approved is True:
        return Command(goto="tools")

    return Command(goto=END)


builder = StateGraph(MessagesState)

builder.add_node("agent",agent)
builder.add_node("approval",approval)
builder.add_node("tools",ToolNode([calculate_growth]))

builder.add_edge(START, "agent")

builder.add_conditional_edges(
    "agent",
    tools_condition,
    {"tools":"approval",END:END}
)

builder.add_edge("tools","agent")

graph = builder.compile(checkpointer=InMemorySaver())

async def main():
    config = {
        "configurable":{"thread_id":"demo_04"},
        "recursion_limit":10
    }

    paused = await graph.ainvoke(
        {
            "messages":[
                HumanMessage(
                    content="上季度销售额200万元,本季度150万元,计算变化率."
                )
            ]
        },
        config=config
    )
    print("等待确认:",paused["__interrupt__"][0].value)
    answer = input("允许执行？输入 y 批准，其他输入拒绝：")

    result = await graph.ainvoke(
        Command(resume=answer.strip().lower() == "y"),
        config=config,
    )

    for message in result["messages"]:
        message.pretty_print()

if __name__ == "__main__":
    asyncio.run(main())