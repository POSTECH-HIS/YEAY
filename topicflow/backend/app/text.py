"""Text helpers for the recommendation pipeline and turn input.

They shape what reaches the model (prompt sanitising) and what is accepted back (topic cleaning, foreign-script
rejection): change them only on purpose, and check with the golden run (scripts/term_golden.py) when you do.
"""

import re
import unicodedata


_TOPIC_STRIP = re.compile(r"^(?:[\s\"'“”‘’`#*\-•]|\d+[.)]\s)+|[\s\"'“”‘’`.,!?~。…]+$")
HANGUL = re.compile(r"[가-힣]")


def foreign_letters(text: str) -> bool:
    """A letter of a script other than Hangul or Latin. Qwen leaks other scripts into Korean output: Chinese/Japanese
    ("헬스器材"), Thai, Cyrillic ("여행지에서 러ня", 2026-12-17). An allowlist, so a script not seen yet is caught too;
    digits, spaces and punctuation are not letters and stay allowed."""
    return any(ch.isalpha() and not (ch.isascii() or unicodedata.name(ch, "").startswith(("HANGUL", "LATIN"))) for ch in text)


def sanitize_for_prompt(text: str) -> str:
    # Data is JSON-encoded; angle brackets are swapped so data can't fake the <conversation_data> delimiters.
    return text.replace("<", "＜").replace(">", "＞")


def clean_topic(topic: str) -> str:
    """Strips list markers/quotes/punctuation; returns "" for text with a letter of a foreign script."""
    if foreign_letters(topic):
        return ""
    return re.sub(r"\s+", " ", _TOPIC_STRIP.sub("", topic)).strip()


# C0/C1 control characters except tab/newline (which are folded to spaces below)
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f​-‏ -‮⁠-⁯﻿]")
_WHITESPACE = re.compile(r"\s+")
_NAME_DROP = re.compile(r"[\x00-\x1f\x7f<>]")


def clean_name(text: str, limit: int) -> str:
    """A name a person typed (profile, interest, related topic): no control characters or angle brackets, single
    spaces, at most `limit` characters."""
    return _WHITESPACE.sub(" ", _NAME_DROP.sub("", text)).strip()[:limit]


def normalize_text(text: str) -> str:
    text = _CONTROL_CHARS.sub("", text)
    return _WHITESPACE.sub(" ", text).strip()
