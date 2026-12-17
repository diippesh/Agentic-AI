import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

DATA_DIR = Path(os.getenv("DATA_DIR") or "data")
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "chatbot.db"
FAISS_DIR = DATA_DIR / "faiss"

LLM_MODEL = os.getenv("LLM_MODEL") or "gemini-3.5-flash-lite"
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL") or "gemini-embedding-001"
SIGNUP_CODE = os.getenv("SIGNUP_CODE") or ""
MAX_PDF_MB = int(os.getenv("MAX_PDF_MB") or 10)
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES") or 50)
FREE_QUERIES = int(os.getenv("FREE_QUERIES") or 5)
UNLIMITED_USER = (os.getenv("UNLIMITED_USER") or "diippesh").strip().lower()
