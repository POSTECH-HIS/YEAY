"""Korean / English only (2026-11-20): automatic detection is limited to the two languages; another detected language
is decoded again as the more likely of the two; text that is still mostly another script is dropped."""
from types import SimpleNamespace

import numpy as np

from app.voice import stt


def test_allowed_language_and_script_share():
    assert stt.allowed_language("ko", []) == "ko" and stt.allowed_language("en", []) == "en"
    assert stt.allowed_language("ja", [("ja", 0.6), ("en", 0.3), ("ko", 0.1)]) == "en"
    assert stt.allowed_language("zh", []) == "ko"  # nothing known: Korean first
    assert stt.outside_script_share("오늘 meeting 어땠어?") == 0.0  # code-switched Korean + English is fine
    assert stt.outside_script_share("こんにちは") == 1.0
    assert stt.outside_script_share("1234 !!") == 0.0


class FakeWhisper:
    """Answers per requested language; detection (language=None) says Japanese."""

    def __init__(self, texts):
        self.texts, self.calls = texts, []

    def transcribe(self, audio, language=None, **kw):
        self.calls.append(language)
        lang = language or "ja"
        seg = SimpleNamespace(text=self.texts[lang], no_speech_prob=0.0, avg_logprob=-0.1, compression_ratio=1.2)
        info = SimpleNamespace(language=lang, language_probability=0.7, all_language_probs=[("ja", 0.5), ("ko", 0.4), ("en", 0.1)])
        return [seg], info


def _engine(fake):
    e = stt.FasterWhisperEngine.__new__(stt.FasterWhisperEngine)
    e._model, e.beam_size = fake, 1
    return e


def test_another_detected_language_is_decoded_again_as_korean_or_english():
    fake = FakeWhisper({"ja": "こんにちは 元気", "ko": "안녕 잘 지냈어", "en": "hello"})
    r = _engine(fake).transcribe(np.zeros(16000, dtype=np.float32), None, final=True)
    assert fake.calls == [None, "ko"] and r.text == "안녕 잘 지냈어" and r.language == "ko"


def test_a_session_language_outside_the_two_is_treated_as_automatic_and_other_scripts_are_dropped():
    fake = FakeWhisper({"ja": "こんにちは", "ko": "こんにちは", "en": "hello"})
    r = _engine(fake).transcribe(np.zeros(16000, dtype=np.float32), "ja", final=True)
    assert fake.calls == [None, "ko"] and r.text == "" and r.dropped_segments >= 1
