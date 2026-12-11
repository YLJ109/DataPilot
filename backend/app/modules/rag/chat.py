from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.core.config import Settings
from app.core.provider_http import manage_provider_clients, provider_client_options

SYSTEM_PROMPT = (
    "你是数据分析助手。只能依据给定的资料片段回答，不得编造事实、数字或来源。"
    "每一条结论后用 [编号] 标注对应的资料片段；资料不足以回答时，"
    "明确说明缺少哪方面的依据，不要猜测，也不要用常识补充。"
    "回答使用简体中文，简洁直接，不写寒暄和营销措辞。"
)


def create_chat_model(settings: Settings) -> ChatOpenAI:
    key = settings.dashscope_api_key

    if key is None or not key.get_secret_value().strip():
        raise ValueError("请先配置 DASHSCOPE_API_KEY")

    return ChatOpenAI(
        api_key=key,
        base_url=settings.bailian_base_url,
        model=settings.bailian_chat_model,
        temperature=0,
        timeout=60.0,
        max_retries=0,
        max_tokens=settings.model_max_output_tokens,
        extra_body={"enable_thinking": False},
        **provider_client_options(settings),
    )


def build_messages(question: str, snippets: list[str]):
    context = "\n\n".join(
        f"[{index + 1}] {snippet}" for index, snippet in enumerate(snippets)
    )
    return [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(
            content=(
                f"问题：{question}\n\n"
                f"资料片段：\n{context}\n\n"
                "请只依据上述片段回答，并在结论后标注 [编号]。"
            )
        ),
    ]


@manage_provider_clients
async def generate_answer_text(
    settings: Settings,
    question: str,
    snippets: list[str],
) -> str:
    if not snippets:
        raise ValueError("没有可用于回答的资料片段")

    client = create_chat_model(settings)
    reply = await client.ainvoke(build_messages(question, snippets))
    content = reply.content
    text = (
        content if isinstance(content, str) else "".join(str(part) for part in content)
    )
    text = text.strip()

    if not text:
        raise ValueError("模型返回了空回答")

    return text
