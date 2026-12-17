"""Interest confidence: a ranking value, NOT a calibrated probability (docs/ARCHITECTURE.md §4).

Interest profiler (engine "profiler-v1", weights "prof-v1"): each interest has a label low / medium / high. For a
track split into chunks (more than 60 items) the label comes from how it was supported (app/profiler/consolidate.py:
chunk mentions and support days); for a track that fits one call (e.g. a music track of <= 60 artists) it is the
model's own judgement under the prompt's rule (several channels/artists on several days -> high); Cultural Affinities
get it from the number of grouped interests. The label maps to a fixed value:
    high 0.8 · medium 0.6 · low 0.3 (below MIN_CONFIDENCE_FOR_RECOMMENDATION: shown, used only after "맞아요")
    confirmed by the person ("맞아요"): max(value, 0.9)
The UI shows the label (높음 / 보통 / 낮음), never a percentage.

Retired label/group pipeline (models built before 2026-11-18, weights "conf-v1"), kept so those interests can still be
confirmed / unconfirmed until the person uploads a Takeout file:

    confidence = 0.30*volume + 0.25*diversity + 0.20*reliability + 0.15*recency + 0.10*specificity
                 then * (1 - 0.5*max(0, concentration - 0.6))      # one channel dominating
                 user-confirmed interests: max(score, 0.9)

  volume       = log(1+distinct items) / log(1+20), capped at 1   (distinct records, not raw counts)
  diversity    = 0.7*min(1, (channels-1)/3) + 0.3*min(1, (source types-1)/2)
  reliability  = mean SOURCE_RELIABILITY of the evidence
  recency      = 0.5 ** (age_days / 180)  (age of the newest evidence vs. the newest record in the data)
  specificity  = 0.6 for very broad names (BROAD_NAMES), else 1.0

The weights are design values chosen for explainability, NOT fitted or validated on user data. The number is a
ranking signal, not a calibrated probability. WEIGHTS_VERSION is stored with each model for reproducibility.
"""

import math
from collections import Counter
from datetime import datetime

from .schemas import SOURCE_RELIABILITY, ConfidenceBreakdown, Evidence

WEIGHTS_VERSION = "conf-v1"
W_VOLUME, W_DIVERSITY, W_RELIABILITY, W_RECENCY, W_SPECIFICITY = 0.30, 0.25, 0.20, 0.15, 0.10
VOLUME_SATURATION = 20
RECENCY_HALF_LIFE_DAYS = 180
CONCENTRATION_START = 0.6
CONFIRMED_FLOOR = 0.9
BROAD_NAMES = {"음악", "영화", "게임", "여행", "브이로그", "예능", "뉴스", "엔터테인먼트", "교육", "일상"}
FORMULA = (
    "0.30*volume + 0.25*diversity + 0.20*reliability + 0.15*recency + 0.10*specificity; "
    "x(1-0.5*max(0,concentration-0.6)); confirmed -> max(.,0.9)"
)

# Below this an inferred interest is shown but not used for personalization (docs/ARCHITECTURE.md §4).
MIN_CONFIDENCE_FOR_RECOMMENDATION = 0.35

PROFILER_WEIGHTS_VERSION = "prof-v1"
LABEL_SCORE = {"high": 0.8, "medium": 0.6, "low": 0.3}


def label_score(label: str, user_confirmed: bool = False) -> float:
    score = LABEL_SCORE[label]
    return max(score, CONFIRMED_FLOOR) if user_confirmed else score


def compute(name: str, evidence: list[Evidence], reference: datetime | None, user_confirmed: bool = False) -> tuple[float, ConfidenceBreakdown]:
    n = len(evidence)
    channels = Counter((e.channel_id or e.channel_title or "").lower() for e in evidence if (e.channel_id or e.channel_title))
    distinct_channels = len(channels)
    source_types = sorted({e.source_type for e in evidence})
    volume = min(1.0, math.log1p(n) / math.log1p(VOLUME_SATURATION)) if n else 0.0
    diversity = 0.7 * min(1.0, max(0, distinct_channels - 1) / 3) + 0.3 * min(1.0, max(0, len(source_types) - 1) / 2)
    reliability = sum(SOURCE_RELIABILITY.get(e.source_type, 0.5) for e in evidence) / n if n else 0.0
    concentration = (max(channels.values()) / sum(channels.values())) if channels else 0.0
    times = [e.timestamp for e in evidence if e.timestamp is not None]
    if times and reference is not None:
        age = max(0.0, (reference - max(times)).total_seconds() / 86400)
        recency = 0.5 ** (age / RECENCY_HALF_LIFE_DAYS)
    else:
        recency = 0.5  # undated sources (subscriptions, user lists): neutral, not "recent"
    specificity = 0.6 if name.strip() in BROAD_NAMES else 1.0
    score = W_VOLUME * volume + W_DIVERSITY * diversity + W_RELIABILITY * reliability + W_RECENCY * recency + W_SPECIFICITY * specificity
    score *= 1 - 0.5 * max(0.0, concentration - CONCENTRATION_START)
    if user_confirmed:
        score = max(score, CONFIRMED_FLOOR)
    breakdown = ConfidenceBreakdown(
        distinct_items=n, distinct_channels=distinct_channels, source_types=source_types,
        reliability=round(reliability, 3), volume=round(volume, 3), diversity=round(diversity, 3),
        concentration=round(concentration, 3), specificity=specificity, recency=round(recency, 3),
        user_confirmed=user_confirmed, formula=FORMULA, weights_version=WEIGHTS_VERSION,
    )
    return round(min(1.0, score), 3), breakdown
