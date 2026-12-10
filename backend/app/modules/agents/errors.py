"""Agent 层的可预期失败，由调用方翻译成任务错误码，避免 agents 依赖 tasks。"""


class AgentFailed(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
