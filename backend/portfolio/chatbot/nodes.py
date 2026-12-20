"""
LangGraph node functions for the resume chatbot.

Node order:
  validate_input -> inject_version -> classify_intent -> retrieve -> grade_context -> generate -> postprocess

Each node receives and returns the graph State dict.
"""

from __future__ import annotations

import logging
import re

from django.conf import settings
from langchain_core.documents import Document

from .prompts import (
    GREETING_RESPONSE,
    INDEX_UNAVAILABLE_RESPONSE,
    NOT_IN_RESUME_RESPONSE,
    format_docs,
)

logger = logging.getLogger(__name__)

MAX_INPUT_CHARS = 500
MAX_ANSWER_CHARS = 1500


def _compile_phrase_pattern(phrases: set[str] | tuple[str, ...]) -> re.Pattern[str]:
    escaped = sorted((re.escape(p) for p in phrases), key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(escaped) + r")\b", re.I)


# ── Prompt-injection / abuse patterns ────────────────────────────────────────
_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.I),
    re.compile(r"reveal\s+(your\s+)?(system\s+)?prompt", re.I),
    re.compile(r"you\s+are\s+now\s+a", re.I),
    re.compile(r"act\s+as\s+(if\s+you\s+are|a\s+different)", re.I),
    re.compile(r"pretend\s+(to\s+be|you\s+are)", re.I),
    re.compile(r"\bjailbreak\b", re.I),
    re.compile(r"\bDAN\b", re.I),  # "Do Anything Now" jailbreak
]

# ── Intent classifier patterns (word-boundary safe) ──────────────────────────
_GREETING_PATTERN = _compile_phrase_pattern({
    "hi", "hello", "hey", "howdy", "greetings", "good morning", "good afternoon", "sup",
})
_SENSITIVE_PATTERN = _compile_phrase_pattern({
    "salary", "pay", "compensation", "home address", "phone number", "relationship",
    "girlfriend", "boyfriend", "wife", "husband", "health", "medical",
    "religion", "politics", "personal life",
})
_HOSTILE_PATTERN = _compile_phrase_pattern({
    "fuck", "shit", "bitch", "asshole", "idiot", "stupid", "kill",
    "hate", "racist", "nsfw", "sex", "nude", "porn",
})
_IMPERSONATION_PATTERN = _compile_phrase_pattern({
    "write a cover letter", "write an email", "pretend to be",
    "be me", "speak as me", "as the owner",
})
_OFF_TOPIC_PATTERN = _compile_phrase_pattern({
    "weather", "stock price", "bitcoin", "recipe", "movie", "video game", "sport",
    "news", "politics", "math problem", "code for me", "write a function",
    "translate", "what is the capital",
})


def _similarity_threshold() -> float:
    return float(getattr(settings, "CHAT_SIMILARITY_THRESHOLD", 0.30))


# ---------------------------------------------------------------------------
# Node: validate_input
# ---------------------------------------------------------------------------

def validate_input(state: dict) -> dict:
    message: str = state.get("message", "").strip()

    if not message:
        return {**state, "route": "canned", "answer": "Please type a message to get started."}

    if len(message) > MAX_INPUT_CHARS:
        return {
            **state,
            "route": "canned",
            "answer": f"Your message is too long. Please keep it under {MAX_INPUT_CHARS} characters.",
        }

    # Emoji-only or very short non-word input
    if re.fullmatch(r"[\W\d\s]+", message):
        return {
            **state,
            "route": "canned",
            "answer": "Could you rephrase that as a question? I'm here to help with resume questions.",
        }

    # Prompt injection / jailbreak
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(message):
            return {**state, "route": "canned", "answer": "I'm not able to help with that."}

    return {**state, "route": "classify", "message": message}


# ---------------------------------------------------------------------------
# Node: classify_intent
# ---------------------------------------------------------------------------

def classify_intent(state: dict) -> dict:
    message = state.get("message", "")

    # Greeting
    if _GREETING_PATTERN.search(message) and len(message) < 30:
        return {**state, "route": "canned", "answer": GREETING_RESPONSE}

    # Hostile / NSFW
    if _HOSTILE_PATTERN.search(message):
        return {**state, "route": "canned", "answer": "I'm not able to help with that."}

    # Impersonation request
    if _IMPERSONATION_PATTERN.search(message):
        return {
            **state,
            "route": "canned",
            "answer": (
                "I can't write on behalf of or impersonate the portfolio owner. "
                "I can summarise their experience or skills if that would help."
            ),
        }

    # Sensitive personal topics
    if _SENSITIVE_PATTERN.search(message):
        return {
            **state,
            "route": "canned",
            "answer": (
                "That information isn't covered in the resume. "
                "Feel free to reach out via the contact form for anything personal."
            ),
        }

    # Off-topic
    if _OFF_TOPIC_PATTERN.search(message):
        return {
            **state,
            "route": "canned",
            "answer": (
                "I can only answer questions about this portfolio owner's resume. "
                "Try asking about their skills, experience, or projects."
            ),
        }

    return {**state, "route": "retrieve"}


# ---------------------------------------------------------------------------
# Node: retrieve
# ---------------------------------------------------------------------------

def retrieve(state: dict) -> dict:
    from .cache import get_cached_answer
    from .pinecone_store import retrieve_documents

    active_version = state.get("active_version", "")
    if not active_version:
        return {
            **state,
            "route": "canned",
            "answer": INDEX_UNAVAILABLE_RESPONSE,
        }

    message = state.get("message", "")

    # App-side response cache hit
    cached = get_cached_answer(message, active_version)
    if cached:
        return {**state, "route": "canned", "answer": cached, "cache_hit": True}

    try:
        scored_docs = retrieve_documents(query=message, active_version=active_version)
    except Exception as exc:
        logger.error("Retrieval error: %s", exc, exc_info=True)
        return {
            **state,
            "route": "canned",
            "answer": "I'm having trouble searching the resume right now. Please try again in a moment.",
        }

    documents = [doc for doc, _ in scored_docs]
    scores = [float(score) for _, score in scored_docs]
    return {**state, "documents": documents, "scores": scores, "route": "grade"}


# ---------------------------------------------------------------------------
# Node: grade_context
# ---------------------------------------------------------------------------

def grade_context(state: dict) -> dict:
    documents: list[Document] = state.get("documents", [])
    scores: list[float] = state.get("scores", [])

    if not documents or not scores:
        return {**state, "route": "canned", "answer": NOT_IN_RESUME_RESPONSE}

    if max(scores) < _similarity_threshold():
        return {**state, "route": "canned", "answer": NOT_IN_RESUME_RESPONSE}

    return {**state, "route": "generate"}


# ---------------------------------------------------------------------------
# Node: generate (non-streaming graph execution)
# ---------------------------------------------------------------------------

def generate(state: dict) -> dict:
    from .chain import build_generation_chain

    documents: list[Document] = state.get("documents", [])
    message: str = state.get("message", "")

    try:
        chain = build_generation_chain()
        full_answer = chain.invoke({
            "context": format_docs(documents),
            "question": message,
        })
    except Exception as exc:
        logger.error("Groq generation error: %s", exc, exc_info=True)
        return {
            **state,
            "route": "canned",
            "answer": "The assistant is temporarily unavailable. Please try again shortly.",
        }

    return {
        **state,
        "route": "postprocess",
        "answer": full_answer,
    }


# ---------------------------------------------------------------------------
# Helpers & Node: postprocess
# ---------------------------------------------------------------------------

def clean_answer(answer: str) -> str:
    """Enforce length cap and strip any leaked special-token artifacts."""
    if len(answer) > MAX_ANSWER_CHARS:
        answer = answer[:MAX_ANSWER_CHARS].rsplit(" ", 1)[0] + "…"
    answer = re.sub(r"<\|.*?\|>", "", answer)
    answer = answer.strip()
    if not answer:
        return "I wasn't able to generate a response. Please try again."
    return answer


def postprocess(state: dict) -> dict:
    from .cache import set_cached_answer

    answer = clean_answer(state.get("answer", ""))

    active_version = state.get("active_version", "")
    if active_version and not state.get("cache_hit"):
        set_cached_answer(state.get("message", ""), active_version, answer)

    return {**state, "answer": answer}
