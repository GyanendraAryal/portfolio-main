"""
LangChain LCEL RAG chains for the resume chatbot.

Provides:
  - get_llm(): configured ChatGroq client
  - build_generation_chain(): RAG_PROMPT | LLM | StrOutputParser()
  - build_rag_chain(active_version): full retriever -> prompt -> LLM -> parser chain
  - stream_answer(question, documents): real-time token generator from LCEL chain
"""

from __future__ import annotations

from collections.abc import Iterator

from django.conf import settings
from langchain_core.documents import Document
from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnablePassthrough

from .pinecone_store import get_retriever
from .prompts import RAG_PROMPT, format_docs

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"


def get_llm():
    """Create a configured ChatGroq LLM instance."""
    from langchain_groq import ChatGroq

    api_key = getattr(settings, "GROQ_API_KEY", "")
    model = getattr(settings, "GROQ_MODEL", DEFAULT_GROQ_MODEL)
    if not api_key:
        raise ValueError("GROQ_API_KEY is not configured.")

    return ChatGroq(
        model=model,
        api_key=api_key,
        temperature=0.1,
        max_tokens=800,
        streaming=True,
    )


def build_generation_chain():
    """Build the LCEL generation chain: prompt -> Groq LLM -> string parser."""
    return RAG_PROMPT | get_llm() | StrOutputParser()


def build_rag_chain(
    active_version: str,
    top_k: int | None = None,
    score_threshold: float | None = None,
):
    """
    Build an end-to-end LCEL RAG chain:
      question -> {context: retriever | format_docs, question: passthrough}
               -> RAG_PROMPT -> ChatGroq -> StrOutputParser
    """
    retriever = get_retriever(
        active_version=active_version,
        top_k=top_k,
        score_threshold=score_threshold,
    )
    return (
        {
            "context": retriever | format_docs,
            "question": RunnablePassthrough(),
        }
        | RAG_PROMPT
        | get_llm()
        | StrOutputParser()
    )


def stream_answer(question: str, documents: list[Document]) -> Iterator[str]:
    """Stream tokens live from the LCEL generation chain."""
    chain = build_generation_chain()
    payload = {
        "context": format_docs(documents),
        "question": question,
    }
    for token in chain.stream(payload):
        if token:
            yield token

