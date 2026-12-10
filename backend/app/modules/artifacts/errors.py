class ArtifactNotFound(Exception):
    """文件记录不存在或当前用户无权访问。"""


class UploadRejected(Exception):
    """上传文件不符合接收规则。"""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
