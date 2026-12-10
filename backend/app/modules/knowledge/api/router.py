"""知识库 HTTP 入口，组合资料管理、索引和检索。"""

from fastapi import APIRouter

from app.modules.knowledge.api.documents import router as documents
from app.modules.knowledge.api.indexes import router as indexes
from app.modules.knowledge.api.retrieval import router as retrieval

router = APIRouter(prefix="/api/v1/knowledge", tags=["知识库"])
router.include_router(documents)
router.include_router(indexes)
router.include_router(retrieval)
