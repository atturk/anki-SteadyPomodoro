"""
Medical Qbank-style quiz generation, LLM client, Note ID verification, and persistent Quiz Bank
for Steady Pomodoro.
"""

from __future__ import annotations

import html as html_lib
import json
import math
import os
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Callable, Iterable


LLM_PRESETS = [
    ("OpenRouter", "openrouter", "https://openrouter.ai/api/v1", "google/gemini-2.5-flash"),
    ("OpenAI", "openai", "https://api.openai.com/v1", "gpt-4.1-mini"),
    ("Google Gemini", "gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"),
    ("Anthropic", "anthropic", "https://api.anthropic.com/v1", "claude-sonnet-4-20250514"),
    ("Ollama (local)", "ollama", "http://localhost:11434/v1", "llama3.2"),
    ("Custom", "custom", "", ""),
]

QUIZ_LANGUAGES = [
    ("Italian", "it"),
    ("English", "en"),
    ("Match flashcard language", "auto"),
]

DEFAULT_QUIZ_PROMPT = """You are an expert medical educator, board-certified physician, and veteran USMLE/NBME item writer.
Your task is to create high-yield, single-best-answer (SBA) clinical vignette practice questions that help a medical student actively apply the concepts from the provided flashcard notes.

Strictly follow NBME / USMLE Item-Writing Guidelines:
1. APPLICATION OVER RECALL: Require 2-step clinical reasoning whenever possible: present raw clinical findings, vital signs, labs, or physical exam data so the test-taker must infer the underlying diagnosis or mechanism and then select a downstream/upstream consequence, pathophysiology step, or management action. NEVER turn an isolated flashcard fact into a tautological 1st-order recall question.
2. CLINICAL VIGNETTE: Write a realistic, concise single-paragraph patient scenario (age, sex, setting, chief complaint, history, vitals, physical exam, and lab/imaging findings with reference ranges when relevant). Do not use bullet points inside the vignette.
3. CLOSED, FOCUSED LEAD-IN: End the stem with a clear, closed question (e.g., "Which of the following is the most likely diagnosis?" or "Which pharmacotherapy should be initiated immediately?").
4. FIVE HOMOGENEOUS OPTIONS (A-E): Provide exactly 5 short, parallel options (1-6 words each). Only one option is clearly the single best answer.
5. PLAUSIBLE DISTRACTORS & NO TECHNICAL FLAWS: Incorrect options must reflect realistic differentials or common clinical misconceptions. Avoid absolute terms ("always", "never"), grammatical cues, convergence clues, or making the correct answer noticeably longer than distractors. Strictly avoid word repeats / clang cues / stem giveaways: NEVER repeat a key term, root word, or direct synonym of the correct answer inside the vignette or lead-in, and NEVER state in an imaging/lab line the exact entity or mechanism being asked for.
6. FLEXIBLE SYNTHESIS: You do NOT have to write one question per note. If multiple notes are related, synthesize them into 1-2 integrated clinical questions. If notes are unrelated, write distinct questions.
7. CONCISE UNIFIED EXPLANATION: Provide a single explanation (<1000 characters) clearly explaining why the correct answer is right and briefly why each of the other four options is wrong.
8. ACCURATE NOTE ATTRIBUTION: Attach the exact `note_ids` from the provided pool that represent the underlying theory tested by each question. NEVER invent or alter Note IDs.

Quality Question Example (style reference):
Stem: "A 68-year-old man presents to the emergency department with severe dyspnea, peripheral edema, and abdominal distention. On examination, he appears diaphoretic and tachypneic with bilateral crackles on auscultation. Blood pressure is 80/50 mmHg, heart rate is 110/min, and SpO2 is 88% on room air. Which pharmacotherapy should be initiated immediately?"
Options: ["Metoprolol", "Digoxin", "Furosemide", "Morphine", "Amlodipine"]
Correct: index 2 (Furosemide)
Explanation: "In acute decompensated heart failure with volume overload and pulmonary congestion, a loop diuretic (Furosemide) rapidly reduces preload and relieves congestion. Metoprolol is used in chronic stable HFrEF rather than acute decompensation. Digoxin aids rate control or chronic symptoms, not acute congestion. Morphine is not first-line for volume overload. Amlodipine does not relieve acute fluid overload and can worsen hypotension."
"""

_LANGUAGE_INSTRUCTIONS = {
    "it": "LANGUAGE: Write every question stem, all 5 answer options, and the explanation strictly in natural, medically accurate Italian.",
    "en": "LANGUAGE: Write every question stem, all 5 answer options, and the explanation strictly in natural, medically accurate English.",
    "auto": "LANGUAGE: Write each question stem, its 5 options, and its explanation in the same language used by the source flashcard note(s).",
}

_JSON_SCHEMA_INSTRUCTIONS = """
OUTPUT FORMAT (STRICT JSON):
Return ONLY a valid JSON object (no markdown fences, no commentary outside JSON) with this exact shape:
{
  "quizzes": [
    {
      "question": "Single-paragraph clinical vignette ending with a focused lead-in question.",
      "options": ["Option A", "Option B", "Option C", "Option D", "Option E"],
      "correct_index": 0,
      "explanation": "Single concise explanation (<1000 chars) explaining why the correct option is right and why the other four options are incorrect.",
      "note_ids": [1234567890]
    }
  ]
}
Rules:
- `options` MUST contain exactly 5 short strings (no "A) " prefix needed).
- `correct_index` MUST be an integer from 0 to 4.
- In `explanation`, NEVER refer to options by letter (e.g., "Option A", "Choice B", "A/B/C/D/E") because options may be shuffled; always refer to each option by its clinical, pharmacological, or conceptual name.
- `note_ids` MUST be a non-empty array of integers taken verbatim from the `[Note ID: ...]` headers in the user message."""

QUIZ_JSON_SCHEMA = {
    "name": "steady_pomodoro_quizzes",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "quizzes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "question": {"type": "string"},
                        "options": {
                            "type": "array",
                            "items": {"type": "string"},
                            "minItems": 5,
                            "maxItems": 5,
                        },
                        "correct_index": {"type": "integer", "minimum": 0, "maximum": 4},
                        "explanation": {"type": "string"},
                        "note_ids": {
                            "type": "array",
                            "items": {"type": "integer"},
                            "minItems": 1,
                        },
                    },
                    "required": ["question", "options", "correct_index", "explanation", "note_ids"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["quizzes"],
        "additionalProperties": False,
    },
}


# --------------------------------------------------------------------------- text cleaning


_RE_STYLE_SCRIPT = re.compile(r"<(style|script)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_RE_SOUND = re.compile(r"\[sound:[^\]]+\]", re.IGNORECASE)
_RE_CLOZE = re.compile(r"\{\{c\d+::(.*?)(?:::[^}]*)?\}\}", re.DOTALL)
_RE_BREAK = re.compile(r"<\s*(?:br|/p|/div|/li|/tr)\b[^>]*>", re.IGNORECASE)
_RE_TAG = re.compile(r"<[^>]+>")
_RE_WS = re.compile(r"[ \t\r\f\v]+")
_RE_NL = re.compile(r"\n{2,}")


def clean_field_text(raw: str) -> str:
    """Strips HTML, media tags, scripts/styles, and Anki cloze markup into plain text."""
    if not raw:
        return ""
    s = _RE_STYLE_SCRIPT.sub(" ", str(raw))
    s = _RE_SOUND.sub(" ", s)
    for _ in range(3):
        nxt = _RE_CLOZE.sub(r"\1", s)
        if nxt == s:
            break
        s = nxt
    s = _RE_BREAK.sub("\n", s)
    s = _RE_TAG.sub(" ", s)
    s = html_lib.unescape(s)
    lines = [_RE_WS.sub(" ", line).strip() for line in s.splitlines()]
    s = "\n".join(line for line in lines if line)
    return _RE_NL.sub("\n", s).strip()


def extract_note_payload(note, max_chars: int = 700) -> dict | None:
    """Extracts a clean {nid, text} dict from an Anki Note object."""
    try:
        nid = int(note.id)
    except Exception:
        return None
    parts: list[str] = []
    try:
        keys = list(note.keys()) if hasattr(note, "keys") else []
    except Exception:
        keys = []

    if keys:
        lower_map = {k.lower(): k for k in keys}
        preferred = []
        for want in ("text", "front", "question", "extra", "back", "answer"):
            if want in lower_map and lower_map[want] not in preferred:
                preferred.append(lower_map[want])
        chosen = preferred[:2] if preferred else keys[:2]
        for k in chosen:
            try:
                val = clean_field_text(note[k])
                if val:
                    parts.append(val)
            except Exception:
                pass
    else:
        fields = getattr(note, "fields", None) or []
        for f in fields[:2]:
            val = clean_field_text(f)
            if val:
                parts.append(val)

    text = "\n".join(parts).strip()
    if not text:
        return None
    if len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return {"nid": nid, "text": text}


# --------------------------------------------------------------------------- prompt construction (cache-friendly)


def build_system_prompt(base_prompt: str, language: str = "it") -> str:
    """Builds the static system prompt placed at the top for optimal LLM prompt caching."""
    core = (base_prompt or "").strip() or DEFAULT_QUIZ_PROMPT.strip()
    lang_line = _LANGUAGE_INSTRUCTIONS.get(language or "it", _LANGUAGE_INSTRUCTIONS["it"])
    return f"{core}\n\n{lang_line}\n{_JSON_SCHEMA_INSTRUCTIONS}"


def build_user_prompt(notes: list[dict], min_q: int, max_q: int) -> str:
    """Builds the variable user message placed at the end (target count + note pool)."""
    lo = max(1, int(min_q))
    hi = max(lo, int(max_q))
    count_line = (
        f"Generate {lo} practice question."
        if lo == hi == 1
        else (
            f"Generate {lo} practice questions."
            if lo == hi
            else f"Generate between {lo} and {hi} practice questions."
        )
    )
    blocks = [f"[Note ID: {int(item['nid'])}]\n{item['text']}" for item in notes]
    joined = "\n\n---\n\n".join(blocks)
    return (
        f"{count_line}\n"
        f"Use ONLY the Note IDs shown below in `note_ids`.\n\n"
        f"FLASHCARD NOTES POOL ({len(notes)} notes):\n\n"
        f"{joined}"
    )


def build_repair_prompt(broken: list[tuple[int, dict]], notes: list[dict]) -> tuple[str, str]:
    """Builds a targeted prompt to reassign invalid/missing Note IDs to valid pool Note IDs."""
    sys_msg = (
        "You are a strict validator assigning medical practice questions to their source flashcard Note IDs.\n"
        'Return ONLY valid JSON: {"assignments": [{"index": 0, "note_ids": [12345]}]}.\n'
        "Every integer in `note_ids` MUST come verbatim from the valid Note IDs provided."
    )
    valid_ids = [int(n["nid"]) for n in notes]
    q_lines = []
    for idx, q in broken:
        q_lines.append(
            f"Question index {idx}:\n"
            f"Stem: {q.get('question', '')}\n"
            f"Options: {', '.join(q.get('options') or [])}\n"
            f"Invalid note_ids returned earlier: {q.get('note_ids')}\n"
        )
    note_lines = [f"[Note ID: {int(n['nid'])}]\n{n['text']}" for n in notes]
    user_msg = (
        f"Valid Note IDs: {valid_ids}\n\n"
        f"QUESTIONS NEEDING VALID NOTE IDS:\n\n" + "\n".join(q_lines) + "\n\n"
        f"AVAILABLE NOTES POOL:\n\n" + "\n\n---\n\n".join(note_lines)
    )
    return sys_msg, user_msg


def build_single_regen_prompt(notes: list[dict], rejected_quiz: dict, feedback: str = "") -> str:
    """Builds a targeted user prompt to replace a single rejected quiz using only its linked notes."""
    opts = list(rejected_quiz.get("options") or [])
    try:
        cidx = int(rejected_quiz.get("correct_index", 0))
    except (TypeError, ValueError):
        cidx = 0
    correct_txt = opts[cidx] if 0 <= cidx < len(opts) else ""
    opts_formatted = "\n".join(f"- {o}" for o in opts)
    fb = (feedback or "").strip()
    fb_block = (
        f"\nSTUDENT FEEDBACK / REVISION INSTRUCTIONS:\n{fb}\n"
        if fb
        else "\nSTUDENT FEEDBACK / REVISION INSTRUCTIONS:\nNone provided — write a substantially different, higher-quality question avoiding the rejected draft's angle and any giveaways.\n"
    )
    blocks = [f"[Note ID: {int(item['nid'])}]\n{item['text']}" for item in notes]
    joined = "\n\n---\n\n".join(blocks)
    return (
        "Generate 1 brand-new practice question replacing the rejected draft below.\n"
        "Use ONLY the Note IDs shown below in `note_ids`.\n"
        "Do NOT repeat the rejected question, scenario, or flaw. Strictly eliminate any word repeats, clang cues, or stem giveaways.\n\n"
        f"REJECTED DRAFT:\nStem: {rejected_quiz.get('question', '')}\n"
        f"Options:\n{opts_formatted}\n"
        f"Previous correct option: {correct_txt}\n"
        f"{fb_block}\n"
        f"FLASHCARD NOTES POOL ({len(notes)} note(s)):\n\n{joined}"
    )


def build_critique_prompt(
    quizzes: list[dict], notes: list[dict], language: str = "it"
) -> tuple[str, str]:
    """Builds a 2nd-pass NBME quality-audit & revision prompt over generated draft MCQs."""
    lang_line = _LANGUAGE_INSTRUCTIONS.get(language or "it", _LANGUAGE_INSTRUCTIONS["it"])
    sys_msg = (
        "You are an expert NBME / USMLE item reviewer performing a strict quality audit on draft multiple-choice questions.\n"
        "For EVERY question in the draft list, audit for these technical flaws:\n"
        "1. Word repeats / clang cues / stem giveaways (correct answer or its root word appears in the stem or imaging/lab text).\n"
        "2. 1st-order tautological recall instead of 2-step clinical reasoning.\n"
        "3. Weak, non-homogeneous, implausible, or length-outlier distractors, or grammatical/convergence cues.\n"
        "4. Medical inaccuracy or ambiguity relative to the source flashcard notes.\n"
        "5. Forbidden option letters ('Option A', 'B)', etc.) inside explanations.\n\n"
        "If a question passes all checks cleanly, keep it intact; otherwise rewrite it cleanly so every flaw is eliminated.\n"
        f"Return the exact same number of questions ({len(quizzes)}) with valid `note_ids` from the pool.\n\n"
        f"{lang_line}\n{_JSON_SCHEMA_INSTRUCTIONS}"
    )
    draft_payload = json.dumps(
        {
            "quizzes": [
                {
                    "question": q.get("question", ""),
                    "options": list(q.get("options") or []),
                    "correct_index": int(q.get("correct_index", 0)),
                    "explanation": q.get("explanation", ""),
                    "note_ids": list(q.get("note_ids") or []),
                }
                for q in quizzes
            ]
        },
        ensure_ascii=False,
        indent=2,
    )
    note_lines = [f"[Note ID: {int(n['nid'])}]\n{n['text']}" for n in notes]
    user_msg = (
        f"DRAFT QUIZZES TO AUDIT ({len(quizzes)}):\n{draft_payload}\n\n"
        f"SOURCE FLASHCARD NOTES POOL ({len(notes)}):\n\n" + "\n\n---\n\n".join(note_lines)
    )
    return sys_msg, user_msg


# --------------------------------------------------------------------------- JSON parsing & validation


def _extract_json_object(raw_text: str) -> dict:
    txt = (raw_text or "").strip()
    if not txt:
        raise ValueError("Empty response from model.")
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt).strip()
    try:
        parsed = json.loads(txt)
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"quizzes": parsed}
    except json.JSONDecodeError:
        pass
    start = txt.find("{")
    end = txt.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(txt[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Model response did not contain valid JSON.")


def _strip_option_prefix(opt: str) -> str:
    return re.sub(r"^\s*[A-Ea-e][\)\.\:\-]\s+", "", str(opt or "").strip()).strip()


def _parse_correct_index(val, num_opts: int = 5) -> int:
    if isinstance(val, int) and 0 <= val < num_opts:
        return val
    s = str(val or "").strip().upper()
    if s in ("A", "B", "C", "D", "E"):
        idx = ord(s) - ord("A")
        if idx < num_opts:
            return idx
    try:
        i = int(s)
        if 0 <= i < num_opts:
            return i
    except ValueError:
        pass
    return 0


def _parse_int_list(raw) -> list[int]:
    if not isinstance(raw, list):
        if isinstance(raw, (int, str)):
            raw = [raw]
        else:
            return []
    out: list[int] = []
    for x in raw:
        try:
            v = int(str(x).strip())
            if v not in out:
                out.append(v)
        except (TypeError, ValueError):
            continue
    return out


def shuffle_quiz_options(item: dict, rng: random.Random | None = None) -> dict:
    """Returns a copy of a quiz dict with shuffled options and updated correct_index."""
    opts = list(item.get("options") or [])
    if len(opts) < 2:
        return dict(item)
    try:
        orig_idx = int(item.get("correct_index", 0))
    except (TypeError, ValueError):
        orig_idx = 0
    if not (0 <= orig_idx < len(opts)):
        orig_idx = 0
    paired = [(opt, idx == orig_idx) for idx, opt in enumerate(opts)]
    (rng or random).shuffle(paired)
    new_opts = [p[0] for p in paired]
    new_idx = next((idx for idx, p in enumerate(paired) if p[1]), 0)
    out = dict(item)
    out["options"] = new_opts
    out["correct_index"] = new_idx
    return out


def shuffle_quizzes(items: list[dict], rng: random.Random | None = None) -> list[dict]:
    """Returns a new list of copied quiz dicts in randomized presentation order."""
    out = [dict(x) for x in items]
    if len(out) > 1:
        (rng or random).shuffle(out)
    return out


def parse_quizzes_response(raw_text: str, *, shuffle: bool = True) -> list[dict]:
    """Parses LLM JSON output into normalized quiz dicts (up to 5 options each)."""
    data = _extract_json_object(raw_text)
    raw_list = data.get("quizzes")
    if not isinstance(raw_list, list):
        raise ValueError("JSON missing 'quizzes' array.")
    out: list[dict] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        raw_opts = item.get("options")
        if not question or not isinstance(raw_opts, list):
            continue
        opts = [_strip_option_prefix(o) for o in raw_opts if str(o or "").strip()]
        if len(opts) < 2:
            continue
        if len(opts) > 5:
            opts = opts[:5]
        correct_index = _parse_correct_index(item.get("correct_index"), len(opts))
        explanation = str(item.get("explanation") or "").strip()
        note_ids = _parse_int_list(item.get("note_ids"))
        normalized = {
            "question": question,
            "options": opts,
            "correct_index": correct_index,
            "explanation": explanation,
            "note_ids": note_ids,
        }
        if shuffle:
            normalized = shuffle_quiz_options(normalized)
        out.append(normalized)
    if not out:
        raise ValueError("No valid quiz questions found in model response.")
    if shuffle and len(out) > 1:
        out = shuffle_quizzes(out)
    return out


def verify_and_repair_note_ids(
    quizzes: list[dict],
    notes: list[dict],
    repair_caller: Callable[[str, str], str] | None = None,
) -> tuple[list[dict], bool]:
    """
    Programmatically verifies every quiz's `note_ids` against the valid pool.
    If any quiz contains hallucinated/invalid IDs or ends up with no valid IDs,
    calls `repair_caller(sys_prompt, user_prompt)` to reassign valid IDs.
    Returns `(verified_quizzes, repair_was_called)`.
    """
    valid_set = {int(n["nid"]) for n in notes}
    broken: list[tuple[int, dict]] = []

    for idx, q in enumerate(quizzes):
        orig_ids = _parse_int_list(q.get("note_ids"))
        good_ids = [nid for nid in orig_ids if nid in valid_set]
        had_invalid = len(good_ids) != len(orig_ids)
        if had_invalid or not good_ids:
            broken.append((idx, dict(q)))
        q["note_ids"] = good_ids

    if not broken or repair_caller is None:
        return quizzes, False

    sys_msg, user_msg = build_repair_prompt(broken, notes)
    try:
        raw = repair_caller(sys_msg, user_msg)
        data = _extract_json_object(raw)
        assignments = data.get("assignments") or []
        by_idx: dict[int, list[int]] = {}
        if isinstance(assignments, list):
            for entry in assignments:
                if not isinstance(entry, dict):
                    continue
                try:
                    q_idx = int(entry.get("index"))
                except (TypeError, ValueError):
                    continue
                fixed_ids = [nid for nid in _parse_int_list(entry.get("note_ids")) if nid in valid_set]
                if fixed_ids:
                    by_idx[q_idx] = fixed_ids
        for idx, _orig in broken:
            if idx in by_idx:
                quizzes[idx]["note_ids"] = by_idx[idx]
    except Exception:
        pass

    return quizzes, True


# --------------------------------------------------------------------------- HTTP LLM client


_LLM_CALL_LOCK = threading.Lock()
_ON_LLM_CALL: Callable[[dict], str | None] | None = None
_ON_LLM_CALL_UPDATE: Callable[[str, dict], None] | None = None


def set_llm_call_logger(
    on_call: Callable[[dict], str | None] | None,
    on_update: Callable[[str, dict], None] | None = None,
) -> None:
    """Registers callbacks to record real LLM API call usage and async cost updates."""
    global _ON_LLM_CALL, _ON_LLM_CALL_UPDATE
    with _LLM_CALL_LOCK:
        _ON_LLM_CALL = on_call
        _ON_LLM_CALL_UPDATE = on_update


def _emit_llm_call(record: dict) -> str | None:
    with _LLM_CALL_LOCK:
        cb = _ON_LLM_CALL
    if cb is None:
        return None
    try:
        return cb(record)
    except Exception:
        return None


def _emit_llm_call_update(call_id: str, updates: dict) -> None:
    if not call_id:
        return
    with _LLM_CALL_LOCK:
        cb = _ON_LLM_CALL_UPDATE
    if cb is None:
        return
    try:
        cb(call_id, updates)
    except Exception:
        pass


def _is_anthropic_url(base_url: str, preset: str = "") -> bool:
    u = (base_url or "").lower()
    return preset == "anthropic" or "api.anthropic.com" in u


def _is_openrouter_url(base_url: str, preset: str = "") -> bool:
    u = (base_url or "").lower()
    return preset == "openrouter" or "openrouter.ai" in u


def _is_ollama_url(base_url: str, preset: str = "") -> bool:
    u = (base_url or "").lower()
    return preset == "ollama" or "localhost:11434" in u or "127.0.0.1:11434" in u


def _infer_provider_label(base_url: str, preset: str = "") -> str:
    if _is_openrouter_url(base_url, preset):
        return "openrouter"
    if _is_anthropic_url(base_url, preset):
        return "anthropic"
    if _is_ollama_url(base_url, preset):
        return "ollama"
    u = (base_url or "").lower()
    if preset == "openai" or "api.openai.com" in u:
        return "openai"
    if preset == "gemini" or "generativelanguage.googleapis.com" in u:
        return "gemini"
    return (preset or "custom").strip() or "custom"


def _opt_int_val(v) -> int | None:
    if v is None or v == "":
        return None
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return None


def _opt_float_val(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(v)
        return f if f >= 0.0 else None
    except (TypeError, ValueError):
        return None


def fetch_openrouter_generation_cost(
    base_url: str, api_key: str, generation_id: str, timeout: int = 12
) -> dict | None:
    """Queries OpenRouter /generation?id=... to obtain exact settled cost & native tokens."""
    gid = str(generation_id or "").strip()
    key = (api_key or "").strip()
    if not gid or not key:
        return None
    base = (base_url or "").strip().rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    if not base:
        base = "https://openrouter.ai/api/v1"
    url = f"{base}/generation?id={urllib.parse.quote(gid, safe='')}"
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {key}",
    }
    resp = _http_json(url, headers, None, timeout=timeout)
    data = resp.get("data") if isinstance(resp, dict) else None
    if not isinstance(data, dict):
        return None
    out: dict = {}
    tc = _opt_float_val(data.get("total_cost"))
    if tc is not None:
        out["cost_usd"] = tc
        out["cost_source"] = "openrouter"
    pt = _opt_int_val(data.get("native_tokens_prompt"))
    ct = _opt_int_val(data.get("native_tokens_completion"))
    rt = _opt_int_val(data.get("native_tokens_reasoning"))
    ccht = _opt_int_val(data.get("native_tokens_cached"))
    if pt is not None:
        out["prompt_tokens"] = pt
    if ct is not None:
        out["completion_tokens"] = ct
    if pt is not None and ct is not None:
        out["total_tokens"] = pt + ct
    if rt is not None:
        out["reasoning_tokens"] = rt
    if ccht is not None:
        out["cached_tokens"] = ccht
    prov_name = str(data.get("provider_name") or "").strip()
    if prov_name:
        out["provider"] = f"openrouter ({prov_name})"
    return out or None


def _extract_llm_telemetry(
    resp: dict,
    *,
    is_anthropic: bool,
    base_url: str,
    preset: str,
    model: str,
) -> dict:
    usage = resp.get("usage") if isinstance(resp, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    gen_id = str(resp.get("id") or "").strip() if isinstance(resp, dict) else ""
    resp_model = str(resp.get("model") or model).strip() if isinstance(resp, dict) else model

    if is_anthropic:
        pt = _opt_int_val(usage.get("input_tokens"))
        ct = _opt_int_val(usage.get("output_tokens"))
        cached = _opt_int_val(usage.get("cache_read_input_tokens"))
        tot = (pt or 0) + (ct or 0) if (pt is not None or ct is not None) else None
        rt = None
    else:
        pt = _opt_int_val(usage.get("prompt_tokens") if "prompt_tokens" in usage else usage.get("input_tokens"))
        ct = _opt_int_val(usage.get("completion_tokens") if "completion_tokens" in usage else usage.get("output_tokens"))
        tot = _opt_int_val(usage.get("total_tokens"))
        if tot is None and (pt is not None or ct is not None):
            tot = int(pt or 0) + int(ct or 0)
        p_det = usage.get("prompt_tokens_details")
        c_det = usage.get("completion_tokens_details")
        cached = _opt_int_val(p_det.get("cached_tokens")) if isinstance(p_det, dict) else None
        if cached is None:
            cached = _opt_int_val(usage.get("cache_read_input_tokens"))
        rt = _opt_int_val(c_det.get("reasoning_tokens")) if isinstance(c_det, dict) else None

    cost_usd = _opt_float_val(usage.get("cost"))
    if cost_usd is None and isinstance(usage.get("cost_details"), dict):
        cost_usd = _opt_float_val(usage["cost_details"].get("upstream_inference_cost"))

    prov_lbl = _infer_provider_label(base_url, preset)
    if _is_openrouter_url(base_url, preset):
        up_prov = str(resp.get("provider") or "").strip() if isinstance(resp, dict) else ""
        if up_prov:
            prov_lbl = f"openrouter ({up_prov})"
        cost_source = "openrouter" if cost_usd is not None else "unavailable"
    elif _is_ollama_url(base_url, preset):
        cost_usd = 0.0
        cost_source = "local"
    else:
        cost_source = "provider" if cost_usd is not None else "unavailable"

    return {
        "provider": prov_lbl,
        "model": resp_model,
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "total_tokens": tot,
        "cached_tokens": cached,
        "reasoning_tokens": rt,
        "cost_usd": cost_usd,
        "cost_source": cost_source,
        "generation_id": gen_id,
    }


def _http_json(url: str, headers: dict, payload: dict | None = None, timeout: int = 90) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code}: {body or e.reason}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Connection error: {e.reason}") from e


def call_llm(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    preset: str = "",
    structured_output: bool = False,
    timeout: int = 90,
    call_type: str = "generate",
) -> str:
    """Calls an OpenAI-compatible or Anthropic chat endpoint and returns the assistant text."""
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise RuntimeError("Base URL is empty. Configure your LLM provider in Settings → Quiz.")
    if not (model or "").strip():
        raise RuntimeError("Model name is empty. Configure a model in Settings → Quiz.")

    t0 = time.monotonic()
    now_ts = time.time()
    is_anth = _is_anthropic_url(base, preset)
    is_or = _is_openrouter_url(base, preset)
    key = (api_key or "").strip()

    try:
        if is_anth:
            endpoint = base if base.endswith("/messages") else f"{base}/messages"
            headers = {
                "Content-Type": "application/json",
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
            }
            payload = {
                "model": model.strip(),
                "max_tokens": 4096,
                "system": [
                    {
                        "type": "text",
                        "text": system_prompt,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                "messages": [{"role": "user", "content": user_prompt}],
            }
            resp = _http_json(endpoint, headers, payload, timeout=timeout)
            blocks = resp.get("content") or []
            parts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            text_out = "\n".join(parts).strip()
        else:
            endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
            headers = {"Content-Type": "application/json"}
            if key:
                headers["Authorization"] = f"Bearer {key}"
            if is_or:
                headers["HTTP-Referer"] = "https://github.com/atturk/anki-SteadyPomodoro"
                headers["X-Title"] = "Steady Pomodoro for Anki"

            payload_oa: dict = {
                "model": model.strip(),
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.4,
            }
            if is_or:
                payload_oa["usage"] = {"include": True}
            if structured_output:
                payload_oa["response_format"] = {
                    "type": "json_schema",
                    "json_schema": QUIZ_JSON_SCHEMA,
                }

            resp = _http_json(endpoint, headers, payload_oa, timeout=timeout)
            choices = resp.get("choices") or []
            if not choices:
                raise RuntimeError("Model returned no choices.")
            msg = choices[0].get("message") or {}
            content = msg.get("content")
            if isinstance(content, list):
                content = "\n".join(
                    p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"
                )
            text_out = str(content or "").strip()
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _emit_llm_call(
            {
                "ts": now_ts,
                "call_type": call_type,
                "provider": _infer_provider_label(base, preset),
                "model": model.strip(),
                "elapsed_ms": elapsed_ms,
                "status": "error",
                "error": str(exc)[:300],
                "cost_usd": 0.0 if _is_ollama_url(base, preset) else None,
                "cost_source": "local" if _is_ollama_url(base, preset) else "unavailable",
            }
        )
        raise

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    tele = _extract_llm_telemetry(
        resp if isinstance(resp, dict) else {},
        is_anthropic=is_anth,
        base_url=base,
        preset=preset,
        model=model.strip(),
    )
    record = {
        "ts": now_ts,
        "call_type": call_type,
        "elapsed_ms": elapsed_ms,
        "status": "ok",
        "error": "",
        **tele,
    }
    call_id = _emit_llm_call(record)
    if call_id and is_or and tele.get("generation_id") and (tele.get("cost_usd") is None):
        gid = str(tele["generation_id"])

        def _settle_openrouter_cost() -> None:
            time.sleep(1.2)
            try:
                upd = fetch_openrouter_generation_cost(base, key, gid)
                if upd:
                    _emit_llm_call_update(call_id, upd)
            except Exception:
                pass

        threading.Thread(target=_settle_openrouter_cost, daemon=True).start()

    return text_out


def fetch_models(base_url: str, api_key: str, preset: str = "", timeout: int = 20) -> list[str]:
    """Fetches available model IDs from /models (or returns standard defaults for Anthropic)."""
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise RuntimeError("Base URL is empty.")
    if _is_anthropic_url(base, preset):
        endpoint = f"{base}/models"
        headers = {
            "x-api-key": (api_key or "").strip(),
            "anthropic-version": "2023-06-01",
        }
        try:
            resp = _http_json(endpoint, headers, None, timeout=timeout)
            data = resp.get("data") or []
            ids = [str(m.get("id")) for m in data if isinstance(m, dict) and m.get("id")]
            if ids:
                return sorted(set(ids))
        except Exception:
            pass
        return ["claude-sonnet-4-20250514", "claude-3-7-sonnet-latest", "claude-3-5-haiku-latest"]

    endpoint = base if base.endswith("/models") else f"{base}/models"
    headers = {"Accept": "application/json"}
    if (api_key or "").strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    resp = _http_json(endpoint, headers, None, timeout=timeout)
    data = resp.get("data") or resp.get("models") or []
    ids: list[str] = []
    for item in data:
        if isinstance(item, dict):
            mid = item.get("id") or item.get("name")
            if mid:
                ids.append(str(mid))
        elif isinstance(item, str):
            ids.append(item)
    return sorted(set(ids))


def test_connection(base_url: str, api_key: str, model: str, preset: str = "") -> str:
    """Runs a tiny health-check chat completion to verify URL, API key, and model."""
    reply = call_llm(
        base_url=base_url,
        api_key=api_key,
        model=model,
        system_prompt="Reply with exactly OK.",
        user_prompt="Ping",
        preset=preset,
        structured_output=False,
        timeout=25,
        call_type="test",
    )
    return reply[:80] or "OK"


def critique_and_revise_quizzes(
    quizzes: list[dict],
    notes: list[dict],
    *,
    base_url: str,
    api_key: str,
    model: str,
    language: str = "it",
    preset: str = "",
    structured_output: bool = False,
) -> list[dict]:
    """Runs an optional 2nd-pass NBME quality critique and revision over draft quizzes."""
    if not quizzes or not notes:
        return quizzes
    sys_msg, user_msg = build_critique_prompt(quizzes, notes, language=language)
    raw = call_llm(
        base_url=base_url,
        api_key=api_key,
        model=model,
        system_prompt=sys_msg,
        user_prompt=user_msg,
        preset=preset,
        structured_output=structured_output,
        call_type="critique",
    )
    revised = parse_quizzes_response(raw, shuffle=False)

    def _repair(rep_sys: str, rep_user: str) -> str:
        return call_llm(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=rep_sys,
            user_prompt=rep_user,
            preset=preset,
            structured_output=False,
            timeout=60,
            call_type="repair",
        )

    verified, _repaired = verify_and_repair_note_ids(revised, notes, repair_caller=_repair)
    return verified


def generate_quizzes_for_notes(
    notes: list[dict],
    min_q: int,
    max_q: int,
    *,
    base_url: str,
    api_key: str,
    model: str,
    base_prompt: str,
    language: str = "it",
    preset: str = "",
    structured_output: bool = False,
    critique_pass: bool = False,
) -> list[dict]:
    """End-to-end generation + JSON parsing + programmatic Note ID verification + optional critique pass."""
    if not notes:
        return []
    sys_prompt = build_system_prompt(base_prompt, language=language)
    user_prompt = build_user_prompt(notes, min_q, max_q)

    raw = call_llm(
        base_url=base_url,
        api_key=api_key,
        model=model,
        system_prompt=sys_prompt,
        user_prompt=user_prompt,
        preset=preset,
        structured_output=structured_output,
        call_type="generate",
    )
    quizzes = parse_quizzes_response(raw, shuffle=False)

    def _repair(rep_sys: str, rep_user: str) -> str:
        return call_llm(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=rep_sys,
            user_prompt=rep_user,
            preset=preset,
            structured_output=False,
            timeout=60,
            call_type="repair",
        )

    verified, _repaired = verify_and_repair_note_ids(quizzes, notes, repair_caller=_repair)
    if critique_pass and verified:
        try:
            revised = critique_and_revise_quizzes(
                verified,
                notes,
                base_url=base_url,
                api_key=api_key,
                model=model,
                language=language,
                preset=preset,
                structured_output=structured_output,
            )
            if revised:
                verified = revised
        except Exception:
            pass

    shuffled = [shuffle_quiz_options(q) for q in verified]
    return shuffle_quizzes(shuffled) if len(shuffled) > 1 else shuffled


def regenerate_single_quiz(
    notes: list[dict],
    rejected_quiz: dict,
    *,
    feedback: str = "",
    base_url: str,
    api_key: str,
    model: str,
    base_prompt: str,
    language: str = "it",
    preset: str = "",
    structured_output: bool = False,
    critique_pass: bool = False,
) -> dict:
    """Regenerates a single replacement question from its linked notes and optional user feedback."""
    if not notes:
        raise ValueError("No source notes available for regeneration.")
    sys_prompt = build_system_prompt(base_prompt, language=language)
    user_prompt = build_single_regen_prompt(notes, rejected_quiz, feedback=feedback)

    raw = call_llm(
        base_url=base_url,
        api_key=api_key,
        model=model,
        system_prompt=sys_prompt,
        user_prompt=user_prompt,
        preset=preset,
        structured_output=structured_output,
        call_type="regenerate",
    )
    parsed = parse_quizzes_response(raw, shuffle=False)
    single = [parsed[0]]

    def _repair(rep_sys: str, rep_user: str) -> str:
        return call_llm(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=rep_sys,
            user_prompt=rep_user,
            preset=preset,
            structured_output=False,
            timeout=60,
            call_type="repair",
        )

    verified, _repaired = verify_and_repair_note_ids(single, notes, repair_caller=_repair)
    if not verified[0].get("note_ids"):
        verified[0]["note_ids"] = [int(n["nid"]) for n in notes]

    if critique_pass:
        try:
            revised = critique_and_revise_quizzes(
                verified,
                notes,
                base_url=base_url,
                api_key=api_key,
                model=model,
                language=language,
                preset=preset,
                structured_output=structured_output,
            )
            if revised:
                verified = [revised[0]]
                if not verified[0].get("note_ids"):
                    verified[0]["note_ids"] = [int(n["nid"]) for n in notes]
        except Exception:
            pass

    return shuffle_quiz_options(verified[0])


# --------------------------------------------------------------------------- Quiz Profiles & anti-overlap


def normalize_quiz_profile(raw: dict, index: int = 1) -> dict:
    """Normalizes a quiz profile dict storing per-query prompt, language, and enable flag."""
    raw = raw if isinstance(raw, dict) else {}
    lang = str(raw.get("language") or "it").strip().lower()
    if lang not in _LANGUAGE_INSTRUCTIONS:
        lang = "it"
    scope = "query" if str(raw.get("scope") or "all").strip() == "query" else "all"
    pid = str(raw.get("id") or "").strip() or f"qp_{index}"
    name = str(raw.get("name") or "").strip() or f"Profile {index}"
    return {
        "id": pid,
        "name": name,
        "enabled": bool(raw.get("enabled", True)),
        "language": lang,
        "prompt": str(raw.get("prompt") or "").strip(),
        "scope": scope,
        "query": str(raw.get("query") or "").strip(),
    }


def get_quiz_profiles(c: dict) -> list[dict]:
    """Returns normalized quiz profiles, auto-migrating legacy flat quiz settings when absent."""
    raw_list = c.get("quiz_profiles") if isinstance(c, dict) else None
    if isinstance(raw_list, list):
        out: list[dict] = []
        seen_ids: set[str] = set()
        for idx, entry in enumerate(raw_list, start=1):
            norm = normalize_quiz_profile(entry if isinstance(entry, dict) else {}, idx)
            base_id = norm["id"]
            if base_id in seen_ids:
                suffix = 2
                while f"{base_id}_{suffix}" in seen_ids:
                    suffix += 1
                norm["id"] = f"{base_id}_{suffix}"
            seen_ids.add(norm["id"])
            out.append(norm)
        return out

    # Auto-migrate legacy single-profile config
    return [
        normalize_quiz_profile(
            {
                "id": "qp_default",
                "name": "Default",
                "enabled": True,
                "language": (c or {}).get("quiz_language") or "it",
                "prompt": (c or {}).get("quiz_prompt") or "",
                "scope": (c or {}).get("quiz_filter_scope") or "all",
                "query": (c or {}).get("quiz_filter_query") or "",
            },
            1,
        )
    ]


def build_scoped_query(query: str, nids: list[int]) -> str:
    """Restricts an Anki search query to a specific list of Note IDs."""
    nid_str = ",".join(str(int(n)) for n in nids)
    return f"nid:{nid_str} ({str(query or '').strip()})"


def evaluate_profile_notes(
    profile: dict,
    find_notes_fn: Callable[[str], Iterable[int]],
    *,
    pool_nids: list[int] | None = None,
) -> set[int]:
    """
    Evaluates a profile's card pool against Anki's find_notes callable.
    When `pool_nids` is supplied, restricts search to `nid:...` chunks for O(pool) speed.
    """
    scope = "query" if profile.get("scope") == "query" else "all"
    if scope == "all":
        if pool_nids is not None:
            return {int(x) for x in pool_nids}
        return {int(x) for x in find_notes_fn("")}
    query = str(profile.get("query") or "").strip()
    if not query:
        raise ValueError("Custom search query cannot be empty.")
    if pool_nids is None:
        return {int(x) for x in find_notes_fn(query)}
    unique_nids = list(dict.fromkeys(int(x) for x in pool_nids))
    if not unique_nids:
        return set()
    pool_set = set(unique_nids)
    matched: set[int] = set()
    for start in range(0, len(unique_nids), 200):
        chunk = unique_nids[start : start + 200]
        scoped = build_scoped_query(query, chunk)
        matched.update(int(x) for x in find_notes_fn(scoped))
    return matched & pool_set


def check_profile_overlaps(
    candidate: dict,
    existing_profiles: list[dict],
    find_notes_fn: Callable[[str], Iterable[int]],
    *,
    exclude_id: str | None = None,
) -> tuple[int, list[dict]]:
    """
    Validates `candidate` query and checks for overlaps against other enabled profiles.
    Returns `(match_count, conflicts)` where each conflict is
    `{"name": str, "overlap": int, "all_conflict": bool}`.
    Raises ValueError or backend search errors if candidate's query is invalid.
    """
    cand = normalize_quiz_profile(candidate)
    cand_nids = evaluate_profile_notes(cand, find_notes_fn)
    if not cand["enabled"]:
        return len(cand_nids), []

    conflicts: list[dict] = []
    for idx, other_raw in enumerate(existing_profiles or [], start=1):
        other = normalize_quiz_profile(other_raw, idx)
        if not other["enabled"]:
            continue
        if exclude_id is not None and other["id"] == exclude_id:
            continue
        if cand["scope"] == "all" or other["scope"] == "all":
            try:
                other_nids = evaluate_profile_notes(other, find_notes_fn)
                overlap_cnt = len(cand_nids & other_nids)
            except Exception:
                overlap_cnt = 0
            conflicts.append(
                {"name": other["name"], "overlap": overlap_cnt, "all_conflict": True}
            )
            continue
        try:
            other_nids = evaluate_profile_notes(other, find_notes_fn)
        except Exception:
            continue
        overlap_nids = cand_nids & other_nids
        if overlap_nids:
            conflicts.append(
                {"name": other["name"], "overlap": len(overlap_nids), "all_conflict": False}
            )
    return len(cand_nids), conflicts


def partition_notes_by_profiles(
    pool_nids: list[int],
    profiles: list[dict],
    find_notes_fn: Callable[[str], Iterable[int]],
    *,
    scope_to_pool: bool = False,
) -> list[tuple[dict, list[int]]]:
    """
    Partitions `pool_nids` across enabled `profiles` in top-to-bottom priority order.
    Guarantees every note belongs to at most one profile even if post-save edits caused overlap.
    """
    unique_pool = list(dict.fromkeys(int(n) for n in (pool_nids or [])))
    if not unique_pool:
        return []
    claimed: set[int] = set()
    groups: list[tuple[dict, list[int]]] = []
    for idx, raw_p in enumerate(profiles or [], start=1):
        prof = normalize_quiz_profile(raw_p, idx)
        if not prof["enabled"]:
            continue
        remaining = [nid for nid in unique_pool if nid not in claimed]
        if not remaining:
            break
        if prof["scope"] == "all":
            matched = remaining
        else:
            try:
                allowed = evaluate_profile_notes(
                    prof,
                    find_notes_fn,
                    pool_nids=(remaining if scope_to_pool else None),
                )
            except Exception:
                continue
            matched = [nid for nid in remaining if nid in allowed]
        if matched:
            claimed.update(matched)
            groups.append((prof, matched))
    return groups


# --------------------------------------------------------------------------- persistent Quiz Bank


class QuizBank:
    """Persistent registry of generated quizzes supporting smart recycling, edit, reset, and delete."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._items: list[dict] = []
        self._seq = 0
        self.load()

    def load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            raw = data.get("quizzes") if isinstance(data, dict) else data
            self._items = [self._normalize(x) for x in (raw or []) if isinstance(x, dict)]
        except (OSError, ValueError):
            self._items = []

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = f"{self.path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"quizzes": self._items}, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def _next_id(self) -> str:
        self._seq += 1
        return f"q_{int(time.time() * 1000)}_{self._seq}"

    def _normalize(self, raw: dict) -> dict:
        opts = [str(o) for o in (raw.get("options") or [])][:5]
        cidx = _parse_correct_index(raw.get("correct_index"), max(1, len(opts)))
        status = str(raw.get("status") or "unanswered")
        if status not in ("unanswered", "correct", "wrong"):
            status = "unanswered"
        return {
            "id": str(raw.get("id") or self._next_id()),
            "question": str(raw.get("question") or "").strip(),
            "options": opts,
            "correct_index": cidx,
            "explanation": str(raw.get("explanation") or "").strip(),
            "note_ids": _parse_int_list(raw.get("note_ids")),
            "profile_id": str(raw.get("profile_id") or ""),
            "status": status,
            "times_answered": max(0, int(raw.get("times_answered") or 0)),
            "created_at": str(raw.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M")),
            "last_answered_at": raw.get("last_answered_at"),
        }

    def all_items(self) -> list[dict]:
        return [dict(x) for x in self._items]

    def unanswered_note_ids(self) -> list[list[int]]:
        """Zero-copy projection returning `note_ids` lists for all unanswered quizzes."""
        return [
            list(item["note_ids"])
            for item in self._items
            if item.get("status") == "unanswered" and item.get("note_ids")
        ]

    def get(self, quiz_id: str) -> dict | None:
        for item in self._items:
            if item["id"] == quiz_id:
                return dict(item)
        return None

    def add_items(self, items: list[dict]) -> list[dict]:
        added: list[dict] = []
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        for raw in items:
            norm = self._normalize(
                {
                    **raw,
                    "id": self._next_id(),
                    "status": "unanswered",
                    "times_answered": 0,
                    "created_at": now_str,
                    "last_answered_at": None,
                }
            )
            self._items.append(norm)
            added.append(dict(norm))
        if added:
            self.save()
        return added

    def find_recyclable(self, pool_nids: set[int]) -> list[dict]:
        if not pool_nids:
            return []
        return [
            dict(item)
            for item in self._items
            if item["status"] == "unanswered" and bool(set(item["note_ids"]) & pool_nids)
        ]

    def plan_quiz_session(
        self, pool_nids: list[int], force_new: bool = False
    ) -> tuple[list[dict], list[int], int, int]:
        """
        Smart recycling planner:
        Returns (recycled_quizzes, uncovered_note_ids_to_generate, need_min, need_max).
        Every note not yet covered by an unanswered quiz is always queued for generation.
        """
        unique_pool = list(dict.fromkeys(int(n) for n in pool_nids))
        n_total = len(unique_pool)
        if n_total == 0:
            return [], [], 0, 0
        min_total = max(1, math.ceil(n_total / 2))
        max_total = max(1, n_total)

        if force_new:
            return [], unique_pool, min_total, max_total

        recycled = self.find_recyclable(set(unique_pool))
        covered: set[int] = set()
        for q in recycled:
            covered.update(q.get("note_ids") or [])
        uncovered = [nid for nid in unique_pool if nid not in covered]

        if not uncovered:
            return recycled, [], 0, 0

        need_min = max(1, math.ceil(len(uncovered) / 2))
        need_max = len(uncovered)
        return recycled, uncovered, need_min, need_max

    def mark_answered(self, quiz_id: str, is_correct: bool) -> dict | None:
        for item in self._items:
            if item["id"] == quiz_id:
                item["status"] = "correct" if is_correct else "wrong"
                item["times_answered"] = int(item.get("times_answered") or 0) + 1
                item["last_answered_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
                self.save()
                return dict(item)
        return None

    def update_item(self, quiz_id: str, updates: dict) -> dict | None:
        for idx, item in enumerate(self._items):
            if item["id"] == quiz_id:
                merged = {**item, **updates, "id": quiz_id}
                self._items[idx] = self._normalize(merged)
                self.save()
                return dict(self._items[idx])
        return None

    def reset_items(
        self, quiz_ids: list[str] | None = None, status_filter: str | None = None
    ) -> int:
        id_set = set(quiz_ids) if quiz_ids is not None else None
        count = 0
        for item in self._items:
            if id_set is not None and item["id"] not in id_set:
                continue
            if status_filter and status_filter != "all" and item["status"] != status_filter:
                continue
            if item["status"] != "unanswered":
                item["status"] = "unanswered"
                count += 1
        if count:
            self.save()
        return count

    def delete_items(self, quiz_ids: list[str]) -> int:
        id_set = set(quiz_ids)
        before = len(self._items)
        self._items = [item for item in self._items if item["id"] not in id_set]
        removed = before - len(self._items)
        if removed:
            self.save()
        return removed
