from pathlib import Path

from langchain_core.documents import Document

from app.modules.rag.chunker import split_markdown
from app.modules.rag.errors import KnowledgeImportRejected


def load_markdown(path: Path) -> list[Document]:
    text = path.read_text(encoding="utf-8-sig")
    if "\x00" in text:
        raise KnowledgeImportRejected("文档不能包含 NUL 字符")
    documents = split_markdown(text)

    for index, document in enumerate(documents):
        document.metadata.update(
            {
                "source": path.name,
                "chunk_index": index,
            }
        )

    return documents


def validate_chunks(documents: list[Document]) -> None:
    if not documents or any(
        not document.page_content.strip() for document in documents
    ):
        raise KnowledgeImportRejected("文档没有可保存的有效内容")
    if any("\x00" in document.page_content for document in documents):
        raise KnowledgeImportRejected("文档不能包含 NUL 字符")
