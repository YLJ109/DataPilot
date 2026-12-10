class KnowledgeIndexRejected(Exception):
    """当前知识版本不能开始构建索引。"""


class KnowledgeImportRejected(Exception):
    """知识文本不符合导入规则，不包含原始文档内容。"""
