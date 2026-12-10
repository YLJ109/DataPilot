class LeaseLost(Exception):
    """执行代号已失效：任务被取消，或已被别的 worker 接管。"""


class StepFailed(Exception):
    """步骤因可预期的原因失败，任务以该错误码收尾。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
