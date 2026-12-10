from langchain_core.documents import Document
from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)


def split_markdown(text: str) -> list[Document]:
    # 第一步：按标题分节，并保存标题信息。
    header_splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[
            ("#", "h1"),
            ("##", "h2"),
            ("###", "h3"),
        ],
        strip_headers=False,
    )
    sections = header_splitter.split_text(text)

    # 第二步：将过长的章节继续拆分。
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=1200,
        chunk_overlap=120,
        separators=["\n\n", "\n", "。", "！", "？", "；", " ", ""],
    )
    return text_splitter.split_documents(sections)
