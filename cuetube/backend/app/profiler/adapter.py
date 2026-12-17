"""Interest profiler -> the normalized User Model the rest of the app reads (the API contract).

The recommender (app/topics) and the session (app/chat) never see Takeout files, YouTube API responses or the
profiler's own types: they read `usermodel.schemas.UserModel` (interests with ids, categories, evidence ids, the
person's answers, a ranking confidence) and fetch `Evidence` records by id for explanations. This module is the only
place that maps one to the other.

  profiler Interest                       ->  usermodel Interest
    name                                       canonical_name; interest_id = hash of the normalized name (stable
                                               across rebuilds, so the person's answers carry over)
    category (5 top categories)                categories[0] (same five, app ids)
    sub_category / culture / aliases           same fields; retrieval also matches aliases
    member_ids (Cultural Affinities)           includes (names) + related_topics
    confidence low/medium/high                 confidence_label + confidence = confidence.label_score
    evidence (c#/v#/a#/l#/s#)                  evidence_ids of stored Evidence records (see evidence_record)
    description / rationale                    same fields (shown to the person only; never put into a prompt)
Hard rules applied here as well: sensitive names (taxonomy.sensitive_reason) and names the person deleted are dropped.
"""
from __future__ import annotations

import re
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Callable

from ..usermodel import confidence as conf
from ..usermodel.schemas import BuildInfo, Evidence, Interest, SourceStatus, UserModel
from ..usermodel.sources import evidence_id
from ..usermodel.taxonomy import aliases_of, canonical, engagement_for, interest_id_for, norm_key, sensitive_reason
from .culture import ROLLUP_NAME
from .filtering import FilterConfig
from .inputs import ExplicitItem
from .llm import CHUNK_SIZE, InterestLLM
from .models import WatchEvent
from .assess import description_echoes
from .pipeline import InferenceResult, PendingDescription, WriteGuard, infer_interests
from .schema import Evidence as PEvidence
from .schema import Interest as PInterest

ENGINE = "profiler-v1"
SOURCE = "feat/interest-profiler@e3bbdc2"  # the teammate's implementation this engine was ported from
PROMPTS = "candidates-v3"
TOP = {
    "Hobbies & Activities": "hobbies_activities",
    "Entertainment & Media": "entertainment_media",
    "Learning Interests": "learning",
    "Cultural Affinities": "cultural",
    "Lifestyle": "lifestyle",
}
# parts of fine labels that are too vague as conversation words (the rest - 게임, 여행, 요리, 음악 ... - are kept)
_SUB_SKIP = {"기타", "인물", "크리에이터", "음악 장르·시대", "장소", "지식", "사회", "일상", "라이프스타일", "창작", "취미",
             "웰빙", "엔터테인먼트"}
_CHANNEL_ID = re.compile(r"/channel/(UC[A-Za-z0-9_-]{22})")
_VIDEO_ID = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})")
KIND_SOURCE = {"liked": "liked_video", "saved": "playlist_item", "subscription": "subscription"}


def to_watch_events(rows: list[dict]) -> list[WatchEvent]:
    return [WatchEvent(title=r["title"], video_id=r["video_id"], video_url=None, channel_name=r["channel_name"],
                       channel_url=r["channel_url"], watched_at=datetime.fromisoformat(r["watched_at"]),
                       product=r["product"]) for r in rows]


def event_rows(events: list[WatchEvent]) -> list[dict]:
    """What is stored of a watch event (nothing else of the Takeout file is kept)."""
    return [{"watched_at": e.watched_at.isoformat(), "product": e.product, "video_id": e.video_id, "title": e.title,
             "channel_name": e.channel_name, "channel_url": e.channel_url} for e in events]


def explicit_items(records: list[Evidence]) -> list[ExplicitItem]:
    """Account-connection records -> profiler input (liked first, then own playlists, then subscriptions)."""
    order = {"liked_video": 0, "playlist_item": 1, "subscription": 2}
    kind = {"liked_video": "liked", "playlist_item": "saved", "subscription": "subscription"}
    out = []
    for r in sorted((r for r in records if r.source_type in order), key=lambda r: (order[r.source_type], r.title)):
        url = (f"https://www.youtube.com/watch?v={r.source_id}" if r.source_type != "subscription" and r.source_id
               else f"https://www.youtube.com/channel/{r.channel_id}" if r.channel_id else None)
        out.append(ExplicitItem(kind=kind[r.source_type], title=r.title, channel=r.channel_title, key=r.evidence_id, url=url))
    return out


def evidence_record(ev: PEvidence, collected_at: datetime | None, accounts: dict[str, Evidence]) -> Evidence | None:
    """One stored Evidence per profiler evidence item. Ids are stable (kind + url/name), so a rebuild updates the
    same rows and earlier revisions keep resolving."""
    if ev.kind in KIND_SOURCE:  # an account record: the stored record, marked with its kind
        rec = accounts.get(ev.source_key or "")
        return rec.model_copy(update={"kind": ev.kind, "active_days": 1, "plays": 0}) if rec else None
    common = dict(kind=ev.kind, url=(ev.url or None) and ev.url[:300], detail=(ev.detail or None) and ev.detail[:300],
                  active_days=ev.active_days, plays=ev.plays, collected_via="takeout", collected_at=collected_at)
    if ev.kind == "channel":
        key = (ev.url or ev.label).lower()
        m = _CHANNEL_ID.search(ev.url or "")
        return Evidence(evidence_id=evidence_id("watch_channel", key, None), source_type="watch_history",
                        source_id=m.group(1) if m else None, channel_id=m.group(1) if m else None,
                        title=ev.label[:300], channel_title=ev.label[:150], **common)
    if ev.kind == "video":
        m = _VIDEO_ID.search(ev.url or "")
        vid = m.group(1) if m else None
        return Evidence(evidence_id=evidence_id("watch_video", vid or ev.label.lower(), None), source_type="watch_history",
                        source_id=vid, title=ev.label[:300], channel_title=(ev.detail or None) and ev.detail[:150], **common)
    return Evidence(evidence_id=evidence_id("music_artist", ev.label.lower(), None), source_type="music_history",
                    title=ev.label[:300], channel_title=ev.label[:150], **common)


def _clip_list(items: list[str], n: int, size: int) -> list[str]:
    out: list[str] = []
    for s in items:
        s = " ".join(s.split())[:size]
        if s and s not in out:
            out.append(s)
    return out[:n]


def related_topics(pi: PInterest, names: dict[str, str]) -> list[str]:
    """Words of the conversation that make this interest relevant without its own name being said: the interests a
    Cultural Affinity groups, the culture sphere of a media interest, and the fine category (게임, 여행, ...)."""
    out = [names[m] for m in pi.member_ids if m in names]
    if pi.culture and pi.category != "Cultural Affinities":
        out.append(ROLLUP_NAME.get(pi.culture, pi.culture))
    words: list[str] = []
    if (pi.sub_category or "") not in _SUB_SKIP:  # '음악 장르·시대' (music taste roll-up) is not split into words
        for w in re.split(r"[/·]", pi.sub_category or ""):
            if w.strip() and w.strip() not in _SUB_SKIP:
                words.append(w.strip())
    out += words
    # everyday words for the same category from the taxonomy's synonym table (음악 -> 노래, 애니메이션 -> 애니, 요리 ->
    # 레시피): measured on the real samples, specific interests otherwise rarely connected to small talk
    for w in words:
        out += [a for a in aliases_of(canonical(w)) if len(a) >= 2 and a.lower() not in {"run", "game", "photo", "ai"}]
    return [w for w in _clip_list(out, 12, 30) if not sensitive_reason(w)]


def to_interest(pi: PInterest, evidence_ids: list[str], evidence: list[Evidence], names: dict[str, str],
                now: datetime) -> Interest:
    name = " ".join(pi.name.split())[:40]
    category = TOP.get(pi.category, "entertainment_media")
    aliases = list(pi.aliases)
    if canonical(name) != name:  # e.g. 'K-pop' -> '케이팝': add the taxonomy's spelling and its synonyms, which
        aliases += [canonical(name), *aliases_of(canonical(name))]  # retrieval would otherwise not try
    aliases = [a for a in _clip_list(aliases, 10, 40) if norm_key(a) != norm_key(name)]
    return Interest(
        interest_id=interest_id_for(name), canonical_name=name, categories=[category],  # type: ignore[list-item]
        related_topics=[t for t in related_topics(pi, names)
                        if norm_key(t) != norm_key(name) and norm_key(t) not in {norm_key(a) for a in aliases}],
        evidence_ids=evidence_ids, evidence_count=len(evidence_ids),
        evidence_sources=dict(Counter(e.source_type for e in evidence)),
        confidence=conf.label_score(pi.confidence), confidence_label=pi.confidence,
        engagement_type=engagement_for([category], evidence),  # type: ignore[arg-type]
        support_days=pi.support_days, sub_category=(pi.sub_category or None) and pi.sub_category[:40],
        culture=(pi.culture or None) and pi.culture[:40], includes=_clip_list([names[m] for m in pi.member_ids if m in names], 40, 40),
        aliases=aliases, source=pi.source, description=pi.description[:500] or None, rationale=pi.rationale[:700] or None,
        quality=dict(pi.quality),
        inferred_at=now, updated_at=now,
    )


def build_user_model(
    rows: list[dict],
    accounts: list[Evidence],
    llm: InterestLLM,
    cfg: FilterConfig,
    cache_dir,
    progress: Callable[[str], None] | None = None,
    rejected: list[str] | None = None,
    takeout_at: datetime | None = None,
    now: datetime | None = None,
    guard: WriteGuard | None = None,
    pending: dict[str, PendingDescription] | None = None,
) -> tuple[UserModel, list[Evidence]]:
    """Runs the profiler on the stored inputs and returns the new model and the evidence rows it references.

    With `pending` (a dict to fill), the description calls are left out (pipeline `defer_descriptions`): the model
    comes back with evidence summaries as descriptions and `pending` maps each of its interest ids to the call to ask
    later (`pipeline.describe_pending`, then `apply_descriptions`)."""
    started = time.perf_counter()
    now = now or datetime.now(timezone.utc)
    events = to_watch_events(rows)
    explicit = explicit_items(accounts)
    if not events and not explicit:
        raise ValueError("no_items")
    res: InferenceResult = infer_interests(events, llm, cache_dir=cache_dir, progress=progress, explicit=explicit,
                                           chunk_size=CHUNK_SIZE, guard=guard, defer_descriptions=pending is not None)
    by_key = {a.evidence_id: a for a in accounts}
    names = {pi.id: pi.name for pi in res.interests}
    rejected_keys = {norm_key(r) for r in (rejected or [])}
    info = BuildInfo(model=llm.model_id, prompt_versions={"profiler": PROMPTS, "source": SOURCE},
                     weights_version=conf.PROFILER_WEIGHTS_VERSION, analyzed_items=sum(res.input_sizes.values()),
                     llm_chunks=res.llm_calls, dropped_unsupported=len(res.dropped_interests), engine=ENGINE,
                     period=[str(cfg.start), str(cfg.end)], input_items=dict(res.input_sizes), watch_events=len(events),
                     account_records=len(accounts), llm_calls=res.llm_calls,
                     llm_calls_by_stage=dict(res.calls_by_schema),
                     llm_seconds_by_stage={k: round(v, 1) for k, v in res.seconds_by_schema.items()},
                     llm_retries=sum(getattr(llm, "retries", {}).values()), split_calls=res.split_fallbacks)
    interests: dict[str, Interest] = {}
    owner: dict[str, str] = {}  # app interest id -> the profiler interest it was made from
    records: dict[str, Evidence] = {}
    for pi in res.interests:
        if sensitive_reason(pi.name):
            info.excluded_sensitive += 1  # counted, never stored
            continue
        if norm_key(pi.name) in rejected_keys:
            continue  # the person deleted this interest earlier; a rebuild does not bring it back
        evs = [r for r in (evidence_record(e, takeout_at, by_key) for e in pi.evidence) if r is not None]
        if not evs:
            info.dropped_unsupported += 1
            continue
        for r in evs:
            records[r.evidence_id] = r
        ids = list(dict.fromkeys(r.evidence_id for r in evs))
        interest = to_interest(pi, ids, [records[i] for i in ids], names, now)
        prev = interests.get(interest.interest_id)
        if prev is not None:  # the same name twice (e.g. a culture roll-up and a music taste): keep the stronger
            if (prev.support_days or 0) >= (interest.support_days or 0):
                continue
        interests[interest.interest_id] = interest
        owner[interest.interest_id] = pi.id
    if pending is not None:
        pending.update({iid: res.pending_descriptions[pid] for iid, pid in owner.items() if pid in res.pending_descriptions})
    out = sorted(interests.values(), key=lambda i: (-i.confidence, -(i.support_days or 0), i.canonical_name))
    used = {e for i in out for e in i.evidence_ids}
    for i in out:
        for e in i.evidence_ids:
            if i.canonical_name not in records[e].extracted_topics:
                records[e].extracted_topics.append(i.canonical_name)
    times = [e.watched_at for e in events]
    info.data_first = min(times) if times else None
    info.data_last = max(times) if times else None
    info.duration_ms = round((time.perf_counter() - started) * 1000)
    product = Counter(e.product for e in events)
    via = Counter(a.source_type for a in accounts)
    sources = [
        SourceStatus(source_type="watch_history", available=product["youtube"] > 0, records=product["youtube"],
                     note="Takeout 시청 기록(YouTube). 분석 기간 안의 기록만, 광고·삭제된 영상 제외."),
        SourceStatus(source_type="music_history", available=product["youtube_music"] > 0, records=product["youtube_music"],
                     note="Takeout 시청 기록(YouTube Music). 아티스트 단위로 묶어서 분석."),
        *[SourceStatus(source_type=st, available=via[st] > 0, records=via[st], note=note)  # type: ignore[arg-type]
          for st, note in (("liked_video", "YouTube 계정 연결: 좋아요한 영상 (좋아요 시각은 API에 없음)."),
                           ("playlist_item", "YouTube 계정 연결: 내 재생목록 영상."),
                           ("subscription", "YouTube 계정 연결: 구독 채널."))],
    ]
    model = UserModel(created_at=now, updated_at=now, sources=sources, build=info, interests=out,
                      rejected=list(rejected or []))
    return model, [records[e] for e in records if e in used]


def apply_descriptions(interests: list[Interest], pending: dict[str, PendingDescription],
                       texts: dict[str, tuple[str, str]]) -> tuple[list[Interest], int]:
    """Fills in the descriptions a deferred build asked after saving, as the inline build would have shown them: the
    model's description unless it only echoes the name (then the evidence summary stays and the quality flag
    `description_echo` too), and its rationale. Interests the person removed meanwhile are simply absent; nothing
    else of an interest (answers, names, edits) is touched. Returns the list and how many interests changed."""
    out, changed = [], 0
    for i in interests:
        if i.interest_id in texts and i.interest_id in pending:
            description, rationale = texts[i.interest_id]
            quality = dict(i.quality or {})
            update: dict = {"rationale": rationale[:700] or None}
            if description.strip() and not description_echoes(pending[i.interest_id].name, description):
                update["description"] = description[:500]
                quality["flags"] = [f for f in quality.get("flags", []) if f != "description_echo"]
            update["quality"] = quality
            i = i.model_copy(update=update)
            changed += 1
        out.append(i)
    return out, changed
