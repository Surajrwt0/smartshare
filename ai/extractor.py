"""
ai/extractor.py
---------------
Extracts plain text from uploaded files.
Supports: .pdf, .txt, .md, .docx
"""

import os


def extract_text(filepath: str) -> str:
    """
    Entry point: detect file type and extract text accordingly.
    Returns a clean string, or raises ValueError if unsupported.
    """
    ext = os.path.splitext(filepath)[1].lower()

    if ext == ".pdf":
        return _extract_pdf(filepath)
    elif ext in (".txt", ".md"):
        return _extract_plain(filepath)
    elif ext == ".docx":
        return _extract_docx(filepath)
    else:
        raise ValueError(f"Unsupported file type: {ext}")


# ─── PDF ──────────────────────────────────────────────────────────────────────

def _extract_pdf(filepath: str) -> str:
    """
    Extract text from a PDF using PyMuPDF (fitz).
    Falls back to pypdf if fitz is unavailable.
    """
    try:
        import fitz  # PyMuPDF
        doc  = fitz.open(filepath)
        text = "\n".join(page.get_text() for page in doc)
        doc.close()
        return _clean(text)
    except ImportError:
        pass

    # Fallback: pypdf
    try:
        from pypdf import PdfReader
        reader = PdfReader(filepath)
        text   = "\n".join(
            page.extract_text() or "" for page in reader.pages
        )
        return _clean(text)
    except ImportError:
        raise ImportError(
            "Install PyMuPDF or pypdf to read PDFs:\n"
            "  pip install PyMuPDF   (recommended)\n"
            "  pip install pypdf     (fallback)"
        )


# ─── Plain text ───────────────────────────────────────────────────────────────

def _extract_plain(filepath: str) -> str:
    """Read a .txt or .md file as UTF-8, falling back to latin-1."""
    for enc in ("utf-8", "latin-1"):
        try:
            with open(filepath, "r", encoding=enc) as f:
                return _clean(f.read())
        except UnicodeDecodeError:
            continue
    raise ValueError("Could not decode the text file.")


# ─── DOCX ─────────────────────────────────────────────────────────────────────

def _extract_docx(filepath: str) -> str:
    """Extract text from a Word document using python-docx."""
    try:
        from docx import Document
        doc  = Document(filepath)
        text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        return _clean(text)
    except ImportError:
        raise ImportError("Install python-docx:\n  pip install python-docx")


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _clean(text: str) -> str:
    """Remove excessive blank lines and leading/trailing whitespace."""
    lines = [line.strip() for line in text.splitlines()]
    # Collapse more than 2 consecutive blank lines into 1
    cleaned, blanks = [], 0
    for line in lines:
        if line == "":
            blanks += 1
            if blanks <= 1:
                cleaned.append(line)
        else:
            blanks = 0
            cleaned.append(line)
    return "\n".join(cleaned).strip()


def chunk_text(text: str, max_chars: int = 3000) -> list[str]:
    """
    Split text into chunks of at most `max_chars` characters,
    breaking at sentence boundaries where possible.

    Used to stay within API token limits.
    """
    if len(text) <= max_chars:
        return [text]

    chunks, current = [], []
    current_len = 0

    # Split by sentences (naive but effective)
    import re
    sentences = re.split(r'(?<=[.!?])\s+', text)

    for sentence in sentences:
        if current_len + len(sentence) > max_chars and current:
            chunks.append(" ".join(current))
            current, current_len = [], 0
        current.append(sentence)
        current_len += len(sentence) + 1

    if current:
        chunks.append(" ".join(current))

    return chunks
