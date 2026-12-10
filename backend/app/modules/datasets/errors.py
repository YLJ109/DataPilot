class DatasetNotFound(Exception):
    """数据集不存在或当前用户无权访问。"""


class DatasetVersionNotFound(Exception):
    """数据集版本不存在或当前用户无权访问。"""


class DatasetBusy(Exception):
    """数据正在处理，当前操作不能执行。"""
