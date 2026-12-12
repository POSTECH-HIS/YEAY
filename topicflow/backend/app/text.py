"""Text helpers for the recommendation pipeline and turn input.

They shape what reaches the model (prompt sanitising) and what is accepted back (topic cleaning, foreign-script
rejection): change them only on purpose, and check with the golden run (scripts/term_golden.py) when you do.
"""

import re


_TOPIC_STRIP = re.compile(r"^(?:[\s\"'“”‘’`#*\-•]|\d+[.)]\s)+|[\s\"'“”‘’`.,!?~。…]+$")
# Qwen occasionally leaks Chinese/Japanese characters into Korean output (e.g. "헬스器材").
HANGUL = re.compile(r"[가-힣]")
FOREIGN_SCRIPT = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def sanitize_for_prompt(text: str) -> str:
    # Data is JSON-encoded; angle brackets are swapped so data can't fake the <conversation_data> delimiters.
    return text.replace("<", "＜").replace(">", "＞")


def clean_topic(topic: str, foreign: re.Pattern = FOREIGN_SCRIPT) -> str:
    """Strips list markers/quotes/punctuation; returns "" for text in a foreign script (`foreign`)."""
    if foreign.search(topic):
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
