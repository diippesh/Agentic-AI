"""PDF ingestion and retrieval, with one FAISS index per conversation."""

import shutil
import uuid
from functools import lru_cache
from pathlib import Path

from langchain_community.document_loaders import PyPDFLoader
from langchain_community.vectorstores import FAISS
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from src import config


class PDFTooLongError(ValueError):
    pass


@lru_cache
def get_embeddings():
    return GoogleGenerativeAIEmbeddings(model=config.EMBEDDING_MODEL)


def index_path(thread_id: str) -> Path:
    # UUID() validates the id, so it can never be a path like "../../x"
    return config.FAISS_DIR / str(uuid.UUID(thread_id))


def _load(path: Path):
    # Safe: these index files are only ever written by this app
    return FAISS.load_local(str(path), get_embeddings(), allow_dangerous_deserialization=True)


def delete_index(thread_id: str) -> None:
    """Remove a conversation's PDF index, if it has one. Call this when a chat is deleted."""
    path = index_path(thread_id)
    if path.exists():
        shutil.rmtree(path)


def ingest_pdf(file_path: str, display_name: str, thread_id: str) -> None:
    docs = PyPDFLoader(file_path).load()
    if len(docs) > config.MAX_PDF_PAGES:  # PyPDFLoader returns one document per page
        raise PDFTooLongError(
            f"{display_name} has {len(docs)} pages. The maximum is {config.MAX_PDF_PAGES} pages."
        )
    for doc in docs:
        doc.metadata["source"] = display_name
    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
    chunks = splitter.split_documents(docs)
    if not chunks:
        raise ValueError("No text found in this PDF. It may be a scanned document.")

    path = index_path(thread_id)
    if path.exists():
        store = _load(path)
        store.add_documents(chunks)
    else:
        store = FAISS.from_documents(chunks, get_embeddings())
    path.parent.mkdir(parents=True, exist_ok=True)
    store.save_local(str(path))


@tool
def rag_tool(query: str, config: RunnableConfig) -> str:
    """Retrieve relevant passages from the PDFs uploaded in this conversation.

    Use this for any question that may be answered from the user's documents.
    """
    path = index_path(config["configurable"]["thread_id"])
    if not path.exists():
        return "No PDF has been uploaded in this conversation. Ask the user to upload one."

    documents = _load(path).similarity_search(query, k=4)
    if not documents:
        return "No relevant information was found in the uploaded PDFs."

    return "\n\n".join(
        f"[{d.metadata.get('source', 'document')}, page {d.metadata.get('page', 0) + 1}]\n"
        f"{d.page_content}"
        for d in documents
    )
