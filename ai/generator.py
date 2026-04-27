"""
ai/generator.py
---------------
Uses the Hugging Face free Inference API to:
  - summarize_notes(text, difficulty)  → str
  - generate_questions(text, difficulty) → dict

Set your free HF token in .env:
  HF_API_TOKEN=hf_xxxxxxxxxxxxxxxxxxxx

Get a free token at: https://huggingface.co/settings/tokens
No credit card required.

Falls back to a rule-based generator if no token is set,
so the app still works without an API key (limited quality).
"""

import os
import re
import json
import requests

# ─── Config ───────────────────────────────────────────────────────────────────

HF_API_TOKEN = os.environ.get("HF_API_TOKEN", "")

# We use Mistral-7B-Instruct — free, fast, and great for structured output
HF_MODEL     = "mistralai/Mistral-7B-Instruct-v0.3"
HF_API_URL   = f"https://api-inference.huggingface.co/models/{HF_MODEL}"

DIFFICULTY_PROMPTS = {
    "easy":   "Use simple language. Avoid jargon. Suitable for beginners.",
    "medium": "Use standard academic language. Assume basic knowledge of the subject.",
    "hard":   "Use precise technical terminology. Assume advanced knowledge.",
}


# ─── Public functions ──────────────────────────────────────────────────────────

def summarize_notes(text: str, difficulty: str = "medium") -> str:
    """
    Generate a clean, structured summary of the provided notes.

    Args:
        text:       Raw text extracted from a PDF or file.
        difficulty: 'easy' | 'medium' | 'hard'

    Returns:
        A formatted summary string.
    """
    difficulty = difficulty if difficulty in DIFFICULTY_PROMPTS else "medium"
    diff_hint  = DIFFICULTY_PROMPTS[difficulty]

    # Trim text to avoid exceeding token limits (~3000 chars ≈ ~750 tokens)
    trimmed = _trim(text, max_chars=3000)

    prompt = f"""[INST]
You are a helpful study assistant. Summarize the following notes clearly and concisely.
{diff_hint}

Format your response as:
## Summary
(2-4 sentence overview)

## Key Points
- Point 1
- Point 2
- Point 3
(at least 4-6 bullet points)

## Important Terms
- Term: Definition
(list 3-5 important terms if any)

Notes to summarize:
{trimmed}
[/INST]"""

    if HF_API_TOKEN:
        result = _hf_infer(prompt, max_new_tokens=600)
        if result:
            return result

    # Fallback: rule-based summary
    return _fallback_summary(text)


def generate_questions(text: str, difficulty: str = "medium") -> dict:
    """
    Generate study questions from the provided notes.

    Args:
        text:       Raw text extracted from a PDF or file.
        difficulty: 'easy' | 'medium' | 'hard'

    Returns:
        A dict with keys:
          - short_answer: list of 5 dicts {question, answer}
          - mcq:          list of 5 dicts {question, options, answer}
          - long_answer:  list of 2 dicts {question, answer}
    """
    difficulty = difficulty if difficulty in DIFFICULTY_PROMPTS else "medium"
    diff_hint  = DIFFICULTY_PROMPTS[difficulty]

    trimmed = _trim(text, max_chars=3000)

    prompt = f"""[INST]
You are an expert teacher creating study questions. {diff_hint}
Generate questions from the notes below.

Return ONLY valid JSON in this exact format (no extra text):
{{
  "short_answer": [
    {{"question": "...", "answer": "..."}},
    {{"question": "...", "answer": "..."}},
    {{"question": "...", "answer": "..."}},
    {{"question": "...", "answer": "..."}},
    {{"question": "...", "answer": "..."}}
  ],
  "mcq": [
    {{
      "question": "...",
      "options": {{"A": "...", "B": "...", "C": "...", "D": "..."}},
      "answer": "A"
    }},
    {{
      "question": "...",
      "options": {{"A": "...", "B": "...", "C": "...", "D": "..."}},
      "answer": "B"
    }},
    {{
      "question": "...",
      "options": {{"A": "...", "B": "...", "C": "...", "D": "..."}},
      "answer": "C"
    }},
    {{
      "question": "...",
      "options": {{"A": "...", "B": "...", "C": "...", "D": "..."}},
      "answer": "A"
    }},
    {{
      "question": "...",
      "options": {{"A": "...", "B": "...", "C": "...", "D": "..."}},
      "answer": "D"
    }}
  ],
  "long_answer": [
    {{"question": "...", "answer": "..."}},
    {{"question": "...", "answer": "..."}}
  ]
}}

Notes:
{trimmed}
[/INST]"""

    if HF_API_TOKEN:
        raw = _hf_infer(prompt, max_new_tokens=1200)
        if raw:
            parsed = _parse_json(raw)
            if parsed:
                return _validate_questions(parsed)

    # Fallback: rule-based questions
    return _fallback_questions(text)


# ─── Hugging Face API call ─────────────────────────────────────────────────────

def _hf_infer(prompt: str, max_new_tokens: int = 800) -> str | None:
    """
    Send a prompt to the Hugging Face Inference API.
    Returns the generated text, or None on failure.
    """
    headers = {
        "Authorization": f"Bearer {HF_API_TOKEN}",
        "Content-Type":  "application/json",
    }
    payload = {
        "inputs": prompt,
        "parameters": {
            "max_new_tokens":  max_new_tokens,
            "temperature":     0.4,
            "top_p":           0.9,
            "do_sample":       True,
            "return_full_text": False,   # only return the new tokens
        },
        "options": {
            "wait_for_model": True,      # wait if model is loading (free tier)
        }
    }

    try:
        resp = requests.post(HF_API_URL, headers=headers, json=payload, timeout=60)
        resp.raise_for_status()
        data = resp.json()

        # HF returns a list: [{"generated_text": "..."}]
        if isinstance(data, list) and data:
            return data[0].get("generated_text", "").strip()
        return None

    except requests.exceptions.Timeout:
        print("HF API timeout — using fallback")
        return None
    except requests.exceptions.RequestException as e:
        print(f"HF API error: {e} — using fallback")
        return None


# ─── JSON parser ──────────────────────────────────────────────────────────────

def _parse_json(text: str) -> dict | None:
    """
    Extract and parse a JSON object from the model's output.
    The model sometimes adds extra text before/after the JSON.
    """
    # Try direct parse first
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Find the first { ... } block
    match = re.search(r'\{.*\}', text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    return None


def _validate_questions(data: dict) -> dict:
    """
    Ensure the parsed dict has the correct structure.
    Fill in defaults for any missing/malformed fields.
    """
    default_q = {"question": "Question unavailable.", "answer": "Answer unavailable."}
    default_mcq = {
        "question": "Question unavailable.",
        "options": {"A": "Option A", "B": "Option B", "C": "Option C", "D": "Option D"},
        "answer": "A"
    }

    sa  = data.get("short_answer", [])
    mcq = data.get("mcq", [])
    la  = data.get("long_answer", [])

    # Pad or trim to expected counts
    while len(sa)  < 5: sa.append(default_q)
    while len(mcq) < 5: mcq.append(default_mcq)
    while len(la)  < 2: la.append(default_q)

    return {
        "short_answer": sa[:5],
        "mcq":          mcq[:5],
        "long_answer":  la[:2],
    }


# ─── Rule-based fallbacks (no API needed) ─────────────────────────────────────

def _fallback_summary(text: str) -> str:
    """
    Very simple extractive summary when no AI is available.
    Takes the first paragraph and picks key sentences.
    """
    sentences = re.split(r'(?<=[.!?])\s+', text)
    sentences = [s.strip() for s in sentences if len(s.strip()) > 40]

    overview   = " ".join(sentences[:3]) if sentences else "No content found."
    key_points = sentences[3:9] if len(sentences) > 3 else sentences

    lines = ["## Summary", overview, "", "## Key Points"]
    for s in key_points:
        lines.append(f"- {s}")

    lines += ["", "## Note", "⚠️ AI summary unavailable. Set HF_API_TOKEN in .env for AI-powered summaries."]
    return "\n".join(lines)


def _fallback_questions(text: str) -> dict:
    """
    Generate very basic extractive questions when no AI is available.
    """
    sentences = re.split(r'(?<=[.!?])\s+', text)
    sentences = [s.strip() for s in sentences if len(s.strip()) > 50][:10]

    def make_q(s, i):
        return {"question": f"Q{i+1}: Explain the following: '{s[:80]}...'",
                "answer":   s}

    short = [make_q(s, i) for i, s in enumerate(sentences[:5])]
    while len(short) < 5:
        short.append({"question": f"Q{len(short)+1}: (Generated from your notes)",
                       "answer": "Review your notes for the answer."})

    mcqs = []
    for i, s in enumerate(sentences[:5]):
        mcqs.append({
            "question": f"Which statement best describes: '{s[:60]}...'?",
            "options": {
                "A": s[:80],
                "B": "An unrelated concept.",
                "C": "A different topic entirely.",
                "D": "None of the above."
            },
            "answer": "A"
        })
    while len(mcqs) < 5:
        mcqs.append({
            "question": f"MCQ {len(mcqs)+1} (from your notes)",
            "options": {"A": "Option A", "B": "Option B", "C": "Option C", "D": "Option D"},
            "answer": "A"
        })

    long = []
    for i, s in enumerate(sentences[:2]):
        long.append({
            "question": f"Discuss in detail: '{s[:80]}...'",
            "answer":   "Write a detailed answer based on your notes."
        })
    while len(long) < 2:
        long.append({"question": f"Long answer Q{len(long)+1} (from your notes)",
                     "answer": "Write a detailed answer based on your notes."})

    return {
        "short_answer": short,
        "mcq":          mcqs,
        "long_answer":  long,
        "_fallback":    True,   # flag so UI can show a warning
    }


# ─── Utility ──────────────────────────────────────────────────────────────────

def _trim(text: str, max_chars: int = 3000) -> str:
    """Trim text to max_chars, trying to end at a sentence boundary."""
    if len(text) <= max_chars:
        return text
    trimmed = text[:max_chars]
    # Find the last sentence end
    last_end = max(trimmed.rfind(". "), trimmed.rfind(".\n"))
    if last_end > max_chars // 2:
        trimmed = trimmed[:last_end + 1]
    return trimmed + "\n[... text trimmed for processing ...]"
