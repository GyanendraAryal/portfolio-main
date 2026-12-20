"""
Resume chunker — extracts text from PDF bytes and splits into
LangChain Document objects using section-aware splitting plus
RecursiveCharacterTextSplitter so no chunk exceeds the embedding
model's token window.

Uses pypdf (pure Python, no external binary dependency) and
langchain-text-splitters.
"""

from __future__ import annotations

import io
import re
import uuid

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover
    raise ImportError("pypdf is required: pip install pypdf")


# all-MiniLM-L6-v2 has a 256-token (~1000 char) sequence limit.
DEFAULT_CHUNK_SIZE = 900
DEFAULT_CHUNK_OVERLAP = 150
MIN_CHUNK_CHARS = 30

# Section heading patterns (case-insensitive).
# Order matters — more specific patterns first.
_SECTION_PATTERNS = [
    re.compile(r"^\s*(summary|profile|objective)\s*$", re.I),
    re.compile(r"^\s*(experience|work\s+experience|employment|work\s+history)\s*$", re.I),
    re.compile(r"^\s*(education|academic|qualifications)\s*$", re.I),
    re.compile(r"^\s*(skills?|technical\s+skills?|core\s+competenc(ies|y))\s*$", re.I),
    re.compile(r"^\s*(projects?|personal\s+projects?|side\s+projects?)\s*$", re.I),
    re.compile(r"^\s*(certifications?|licenses?|credentials?)\s*$", re.I),
    re.compile(r"^\s*(awards?|honors?|achievements?)\s*$", re.I),
    re.compile(r"^\s*(publications?|research)\s*$", re.I),
    re.compile(r"^\s*(languages?)\s*$", re.I),
    re.compile(r"^\s*(interests?|hobbies|activities)\s*$", re.I),
    re.compile(r"^\s*(contact|references?)\s*$", re.I),
    re.compile(r"^\s*(volunteer|community)\s*$", re.I),
]

# Date-range pattern: e.g. "Jan 2021 – Present", "2019 - 2022", "03/2020 – 06/2021"
_DATE_RANGE = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|\d{4})[^\n]{0,30}"
    r"(–|-|—|to)\s*(present|\d{4}|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)",
    re.I,
)


def _is_section_heading(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 60:
        return False
    return any(p.match(stripped) for p in _SECTION_PATTERNS)


def extract_text_from_pdf(content: bytes) -> str:
    """Extract plain text from PDF bytes using pypdf."""
    reader = PdfReader(io.BytesIO(content))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(pages)


def document_id(doc: Document) -> str:
    """
    Deterministic UUID v5 for a chunk Document.
    Ensures re-indexing the same resume version is completely idempotent in Pinecone.
    """
    meta = doc.metadata
    key = f"{meta['resume_version']}:{meta['section']}:{meta['chunk_index']}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"portfolio-resume://{key}"))


def chunk_resume(
    content: bytes,
    resume_version: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[Document]:
    """
    Parse raw PDF bytes into a list of LangChain Documents.

    Strategy:
    - Extract text from the PDF with pypdf.
    - Group lines by resume section heading.
    - Within experience / project sections, split entries on date-range patterns.
    - Apply RecursiveCharacterTextSplitter to any oversized section/entry so
      embeddings are never silently truncated by the model's context window.
    - Prefix each chunk with its section metadata for reliable filtering.
    """
    raw_text = extract_text_from_pdf(content)
    lines = raw_text.splitlines()

    sections: dict[str, list[str]] = {}
    current_section = "header"

    for line in lines:
        if _is_section_heading(line):
            current_section = line.strip().lower()
            sections.setdefault(current_section, [])
        else:
            sections.setdefault(current_section, []).append(line)

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
        length_function=len,
    )

    documents: list[Document] = []
    global_idx = 0

    for section_name, section_lines in sections.items():
        sub_blocks = _split_section(section_name, section_lines)
        for block in sub_blocks:
            block = block.strip()
            if len(block) < MIN_CHUNK_CHARS:
                continue

            parts = splitter.split_text(block) if len(block) > chunk_size else [block]
            for part in parts:
                part = part.strip()
                if len(part) < MIN_CHUNK_CHARS:
                    continue
                documents.append(
                    Document(
                        page_content=part,
                        metadata={
                            "source": "resume.pdf",
                            "resume_version": resume_version,
                            "section": section_name,
                            "chunk_index": global_idx,
                        },
                    )
                )
                global_idx += 1

    return documents


def _split_section(section_name: str, lines: list[str]) -> list[str]:
    """
    For experience / project sections, split on date-range lines to isolate entries.
    For other sections, split on double blank lines.
    """
    text = "\n".join(lines)

    if any(kw in section_name for kw in ("experience", "employment", "history", "project")):
        return _split_on_dates(text)

    parts = re.split(r"\n{2,}", text)
    return [p.strip() for p in parts if p.strip()]


def _split_on_dates(text: str) -> list[str]:
    """Split a block of text at each occurrence of a date-range pattern."""
    lines = text.splitlines()
    entries: list[list[str]] = []
    current: list[str] = []

    for line in lines:
        if _DATE_RANGE.search(line) and current:
            entries.append(current)
            current = [line]
        else:
            current.append(line)

    if current:
        entries.append(current)

    return ["\n".join(e).strip() for e in entries if "\n".join(e).strip()]
