"""Shared embedding model, vector formatting, and database connection helpers."""
import os

import psycopg
from dotenv import load_dotenv
from fastembed import TextEmbedding
from openai import OpenAI

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
_model: TextEmbedding | None = None


def get_model() -> TextEmbedding:
    """Load and cache the embedding model once per process."""
    global _model
    if _model is None:
        _model = TextEmbedding(model_name=MODEL_NAME)
    return _model


def format_vector(vec) -> str:
    """Format a 1D embedding vector as a pgvector literal string."""
    return "[" + ",".join(f"{float(x):.8f}" for x in vec) + "]"


def get_conn() -> psycopg.Connection:
    """Open a Postgres connection using DATABASE_URL from .env."""
    load_dotenv()
    return psycopg.connect(os.environ["DATABASE_URL"])


def get_llm() -> OpenAI:
    """Build the OpenAI client from .env with timeout=30 and max_retries=3."""
    load_dotenv()
    return OpenAI(
        api_key=os.environ["LLM_API_KEY"],
        base_url=os.environ["LLM_BASE_URL"],
        timeout=30,
        max_retries=3,
    )
