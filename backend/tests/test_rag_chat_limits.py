from pydantic import SecretStr

from app.core.config import Settings
from app.modules.rag import chat


def test_knowledge_chat_has_explicit_output_limit_and_no_hidden_retries(monkeypatch):
    captured = {}

    def model(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(chat, "ChatOpenAI", model)
    settings = Settings(dashscope_api_key=SecretStr("synthetic-not-a-provider-key"), model_max_output_tokens=1234)
    chat.create_chat_model(settings)
    assert captured["max_tokens"] == 1234
    assert captured["max_retries"] == 0
    assert captured["extra_body"] == {"enable_thinking": False}
