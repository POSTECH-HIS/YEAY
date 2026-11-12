"""Text helpers shared by the topic recommender, the Cue Engine and the Explorer.

They shape what reaches the model (prompt sanitising) and what is accepted back (topic cleaning, foreign-script
rejection), so every caller must see the same behaviour: change them only on purpose, and re-record the golden run
(scripts/golden_regression.py) when you do.
"""

import re


_TOPIC_STRIP = re.compile(r"^(?:[\s\"'“”‘’`#*\-•]|\d+[.)]\s)+|[\s\"'“”‘’`.,!?~。…]+$")
_NORMALIZE = re.compile(r"[\s\W_]+")
# Qwen occasionally leaks Chinese/Japanese characters into Korean output (e.g. "헬스器材").
HANGUL = re.compile(r"[가-힣]")
FOREIGN_SCRIPT = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def sanitize_for_prompt(text: str) -> str:
    # Data is JSON-encoded; angle brackets are swapped so data can't fake the <conversation_data> delimiters.
    return text.replace("<", "＜").replace(">", "＞")


def normalize_topic(topic: str) -> str:
    return _NORMALIZE.sub("", topic).lower()


def clean_topic(topic: str) -> str:
    """Strips list markers/quotes/punctuation; returns "" for text in a foreign script."""
    if FOREIGN_SCRIPT.search(topic):
        return ""
    return re.sub(r"\s+", " ", _TOPIC_STRIP.sub("", topic)).strip()


# C0/C1 control characters except tab/newline (which are folded to spaces below)
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f​-‏ -‮⁠-⁯﻿]")
_WHITESPACE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    text = _CONTROL_CHARS.sub("", text)
    return _WHITESPACE.sub(" ", text).strip()
