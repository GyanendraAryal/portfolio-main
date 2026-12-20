"""
LangGraph agent definition & live token-streaming entrypoint.

Pre-generation graph topology (stateless per turn — no stale session leaks):
  START -> validate_input -> [route]
    "canned"   -> END
    "classify" -> inject_version -> classify_intent -> [route]
      "canned"   -> END
      "retrieve" -> retrieve -> [route]
        "canned" -> END
        "grade"  -> grade_context -> [route]
          "canned"   -> END
          "generate" -> END (ready to stream from LangChain LCEL chain)

Full graph (get_graph()) also wires generate -> postprocess -> END for
non-streaming callers/evaluations.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Iterator

from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from .nodes import (
    classify_intent,
    clean_answer,
    generate,
    grade_context,
    postprocess,
    retrieve,
    validate_input,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# State schema
# ---------------------------------------------------------------------------

class ChatState(TypedDict, total=False):
    message: str
    session_id: str
    active_version: str
    route: str
    answer: str
    documents: list
    scores: list
    cache_hit: bool


# ---------------------------------------------------------------------------
# Router & version middleware
# ---------------------------------------------------------------------------

def _route(state: ChatState) -> str:
    return state.get("route", "canned")


def _inject_active_version(state: ChatState) -> ChatState:
    """
    Load the active resume version from Postgres.

    Keep serving the last known good `active_version` even if a newer upload
    is currently indexing or failed — only report unavailable when no resume
    version has been indexed yet (or the active resume was deleted).
    """
    from portfolio.models import ResumeIndexState

    index_state = ResumeIndexState.objects.filter(pk=1).first()
    if index_state and index_state.active_version:
        return {**state, "active_version": index_state.active_version}

    return {**state, "active_version": ""}


def _build_base_builder(with_generation: bool) -> StateGraph:
    builder = StateGraph(ChatState)

    builder.add_node("validate_input", validate_input)
    builder.add_node("inject_version", _inject_active_version)
    builder.add_node("classify_intent", classify_intent)
    builder.add_node("retrieve", retrieve)
    builder.add_node("grade_context", grade_context)

    builder.add_edge(START, "validate_input")

    builder.add_conditional_edges(
        "validate_input",
        _route,
        {"canned": END, "classify": "inject_version"},
    )
    builder.add_edge("inject_version", "classify_intent")
    builder.add_conditional_edges(
        "classify_intent",
        _route,
        {"canned": END, "retrieve": "retrieve"},
    )
    builder.add_conditional_edges(
        "retrieve",
        _route,
        {"canned": END, "grade": "grade_context"},
    )

    if with_generation:
        builder.add_node("generate", generate)
        builder.add_node("postprocess", postprocess)
        builder.add_conditional_edges(
            "grade_context",
            _route,
            {"canned": END, "generate": "generate"},
        )
        builder.add_conditional_edges(
            "generate",
            _route,
            {"canned": END, "postprocess": "postprocess"},
        )
        builder.add_edge("postprocess", END)
    else:
        builder.add_edge("grade_context", END)

    return builder


# ---------------------------------------------------------------------------
# Compiled graph singletons (stateless per turn)
# ---------------------------------------------------------------------------

@functools.lru_cache(maxsize=1)
def get_graph():
    """Full graph including generation and postprocessing."""
    return _build_base_builder(with_generation=True).compile()


@functools.lru_cache(maxsize=1)
def get_prepare_graph():
    """Guardrail + retrieval + grading graph used before live token streaming."""
    return _build_base_builder(with_generation=False).compile()


# ---------------------------------------------------------------------------
# Live token-streaming entrypoint
# ---------------------------------------------------------------------------

def stream_chat_events(message: str, session_id: str) -> Iterator[dict]:
    """
    Run guardrails/retrieval via LangGraph, then stream tokens live from the
    LangChain LCEL chain (RAG_PROMPT | ChatGroq | StrOutputParser).

    Yields dicts compatible with SSE JSON serialization:
      {"token": "..."}
      {"done": True}
      {"error": "..."}
    """
    from .cache import set_cached_answer
    from .chain import stream_answer
    from .nodes import MAX_ANSWER_CHARS

    state = get_prepare_graph().invoke({
        "message": message,
        "session_id": session_id,
    })

    if state.get("route") != "generate":
        answer = state.get("answer", "")
        if answer:
            yield {"token": answer}
        yield {"done": True}
        return

    documents = state.get("documents", [])
    cleaned_message = state.get("message", message)
    active_version = state.get("active_version", "")

    collected: list[str] = []
    emitted_len = 0

    try:
        for token in stream_answer(cleaned_message, documents):
            collected.append(token)
            remaining = MAX_ANSWER_CHARS - emitted_len
            if remaining <= 0:
                break
            chunk = token[:remaining]
            emitted_len += len(chunk)
            yield {"token": chunk}
    except Exception as exc:
        logger.error("Groq streaming error: %s", exc, exc_info=True)
        if not collected:
            yield {"error": "Assistant is temporarily unavailable. Please try again."}
            return

    final_answer = clean_answer("".join(collected))
    if not collected:
        yield {"token": final_answer}
    elif active_version:
        set_cached_answer(cleaned_message, active_version, final_answer)

    yield {"done": True}
