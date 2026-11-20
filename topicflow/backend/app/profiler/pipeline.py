"""Stage 3 orchestration: aggregate -> build inputs -> LLM -> validate evidence.

Ported from feat/interest-profiler (`inference/pipeline.py`). Changes here: the cache directory is given by the
caller (one private directory per profile slot, deleted with the slot's data), cache files are written 0600, and the
video track can carry account-connection records (inputs.add_explicit; prompt note only when present).
Raw LLM outputs are cached keyed by model + schema + the whole prompt, so a rebuild with unchanged input does not
call the model again and results stay reproducible.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .aggregate import aggregate_channels, aggregate_music, aggregate_videos
from . import prompts
from .llm import UNFIT_ANSWER, Cancelled, InterestLLM
from .inputs import ExplicitItem, InputLimits, PreparedInput, add_explicit, build_music_input, build_video_input
from pydantic import BaseModel

from . import culture as cult
from . import identity
from .assess import assess_all
from .consolidate import consolidate_detailed
from .quality import grounding, is_generic
from .schema import (
    PERSON_CATCH_ALL, PERSON_KIND_CATEGORY, Interest, LLMAliases, LLMCandidateList, LLMCategory, LLMCulture, LLMDescription,
    TOP_OF, LLMInterest, LLMInterestList, LLMPersonKind, LLMSameEntity, LLMTopicSupport, Source,
)
from .models import WatchEvent

class WriteGuard:
    """Makes "stop, then delete" safe against a build running in a worker thread.

    A model call may already be in flight (past its cancel check) when the profile is deleted; when it returns, the
    worker would write its answer into the model-output cache and recreate the deleted directory. Every cache write
    happens under `lock` after checking `cancel`; `stop()` sets `cancel` and then takes the lock once, so after it
    returns no write can start or still be running. The owner (usermodel/service.py) calls `stop()` before deleting."""

    def __init__(self, cancel: threading.Event | None = None):
        self.cancel = cancel or threading.Event()
        self.lock = threading.Lock()

    def write(self, fn: Callable[[], None]) -> None:
        with self.lock:
            if self.cancel.is_set():
                raise Cancelled("cancelled")
            fn()

    def stop(self) -> None:
        self.cancel.set()
        with self.lock:
            pass


class CountingLLM:
    """Counts the model calls actually made (cache misses) per output schema: where the cost of a build goes.
    Also carries the build's write guard to the cache writes."""

    def __init__(self, llm: InterestLLM, counts: Counter, guard: WriteGuard | None = None,
                 seconds: Counter | None = None):
        self._llm, self.counts = llm, counts
        self.seconds = seconds if seconds is not None else Counter()  # wall time of the calls per output schema
        self.model_id = llm.model_id
        self.guard = guard or WriteGuard()
        self.concurrency = max(1, int(getattr(llm, "concurrency", 1) or 1))
        self._lock = threading.Lock()  # counters are updated from worker threads when concurrency > 1

    @property
    def cache_id(self) -> str:
        return getattr(self._llm, "cache_id", self._llm.model_id)

    def infer(self, system, user, schema=LLMInterestList):
        with self._lock:
            self.counts[schema.__name__] += 1
        t0 = time.perf_counter()
        try:
            return self._llm.infer(system, user, schema=schema)
        finally:
            with self._lock:  # with concurrent calls this sums the calls' own durations (model time, not wall time)
                self.seconds[schema.__name__] += time.perf_counter() - t0

    def map(self, fn: Callable, items: list) -> list:
        """[fn(x) for x in items], with up to `concurrency` calls in flight; results in input order, so everything
        downstream (consolidation order, ids) is the same as sequential. The first error (e.g. Cancelled) is raised
        after the calls already running return; queued ones are not started."""
        if self.concurrency <= 1 or len(items) <= 1:
            return [fn(x) for x in items]
        pool = ThreadPoolExecutor(max_workers=self.concurrency, thread_name_prefix="profiler-llm")
        try:
            futures = [pool.submit(fn, x) for x in items]
            return [f.result() for f in futures]
        finally:
            pool.shutdown(wait=True, cancel_futures=True)

    def add_call(self, result: "InferenceResult", hit: bool) -> None:
        if not hit:
            with self._lock:
                result.llm_calls += 1


@dataclass
class InferenceResult:
    interests: list[Interest]
    from_cache: dict[str, bool] = field(default_factory=dict)  # source -> cache hit
    dropped_interests: list[str] = field(default_factory=list)  # names with no valid evidence
    input_sizes: dict[str, int] = field(default_factory=dict)  # source -> number of IDs sent
    llm_calls: int = 0  # calls actually made (cache misses)
    calls_by_schema: Counter = field(default_factory=Counter)  # same, per output schema (stage)
    seconds_by_schema: Counter = field(default_factory=Counter)  # wall time of those calls per output schema
    topic_checks: Counter = field(default_factory=Counter)  # {True: kept, False: dropped} by the topic-support check
    split_fallbacks: int = 0  # calls split in two because the answer did not fit (UNFIT_ANSWER)
    # defer_descriptions: interest id -> the description call it was not asked yet (see describe_pending)
    pending_descriptions: dict[str, "PendingDescription"] = field(default_factory=dict)


@dataclass(frozen=True)
class PendingDescription:
    """A description call left for after the profile is saved (app addition 2026-11-20). `name` is the interest's
    final name (what assess() checks the description against); `message` is exactly the user message the build
    would have sent, so the answer (and its cache entry) is the same as in a build that describes inline."""

    name: str
    message: str


def _call_cached(
    llm: CountingLLM, system: str, user: str, cache_dir: Path | None,
    schema: type[BaseModel] = LLMInterestList,
):
    path = None
    if cache_dir is not None:
        key = hashlib.sha256(f"{schema.__name__}\x00{system}\x00{user}".encode()).hexdigest()[:16]
        safe_model = re.sub(r"[^A-Za-z0-9._+-]", "_", getattr(llm, "cache_id", llm.model_id))
        path = cache_dir / f"{safe_model}_{key}.json"
        if path.exists():
            return schema.model_validate_json(path.read_text(encoding="utf-8")), True
    out = llm.infer(system, user, schema=schema)
    if path is not None:
        def write(path: Path = path) -> None:
            try:  # the slot directory must still exist: never recreate a deleted profile (parents=False)
                path.parent.mkdir(mode=0o700, exist_ok=True)
            except FileNotFoundError:
                raise Cancelled("profile deleted") from None
            tmp = path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # model output names a person's interests
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(out.model_dump_json(indent=2))
            os.replace(tmp, path)
        llm.guard.write(write)
    return out, False


def _ev_text(e) -> str:
    return f"{e.label} {e.detail or ''}"


def resolve(
    raw: LLMInterestList, prepared: PreparedInput, source: Source, id_prefix: str,
    verify_topic: Callable[[LLMInterest, list], bool] | None = None,
) -> tuple[list[Interest], list[str]]:
    """Map evidence IDs back to real items; drop interests left without evidence.

    Lexical grounding gate (video track): an *entity* interest (media: a person, group, show) whose evidence never
    mentions its name is dropped, as in the original. A *topic* interest (fine category outside Entertainment & Media)
    that fails the lexical test is asked about once (`verify_topic`, app addition 2026-11-18) instead: topics are named
    with words titles rarely contain, and the strict rule removed nearly every non-media interest of the real samples."""
    interests, dropped = [], []
    seen_names: set[str] = set()
    for i, li in enumerate(raw.interests, 1):
        ids = list(dict.fromkeys(e.strip() for e in li.evidence_ids))  # dedupe, keep order
        evidence = [prepared.lookup[e] for e in ids if e in prepared.lookup]
        bad = [e for e in ids if e not in prepared.lookup]
        key = li.name.strip().lower()
        if not evidence or key in seen_names or is_generic(li.name):  # e.g. music 'K-pop 아티스트'
            dropped.append(li.name)
            continue
        if source == "youtube" and grounding(li.name, [_ev_text(e) for e in evidence]) == 0:
            # no evidence item mentions the name: a vague label ('예능 코미디', '연예인 뒷이야기')
            # or a name the model attached to unrelated videos
            topic = TOP_OF.get(li.category, "Entertainment & Media") != "Entertainment & Media"
            if not (topic and verify_topic is not None and verify_topic(li, evidence)):
                dropped.append(li.name)
                continue
        seen_names.add(key)
        interests.append(cult.assign_top(Interest(
            id=f"{id_prefix}{i}",
            name=li.name.strip(),
            category="Entertainment & Media",  # placeholder, set by assign_top
            sub_category=li.category,
            source=source,
            description=li.description,
            rationale=li.rationale,
            confidence=li.confidence,
            evidence=evidence,
            support_days=sum(e.active_days for e in evidence),
            dropped_evidence_ids=bad,
        ), li.category))
    return interests, dropped


def infer_interests(
    events: Iterable[WatchEvent],
    llm: InterestLLM,
    limits: InputLimits = InputLimits(),
    cache_dir: Path | None = None,
    include_music: bool = True,
    chunk_size: int | None = None,
    progress: Callable[[str], None] | None = None,
    explicit: list[ExplicitItem] | None = None,
    guard: WriteGuard | None = None,
    defer_descriptions: bool = False,
) -> InferenceResult:
    """defer_descriptions (app addition 2026-11-20): the per-interest description calls (the most expensive stage:
    ~half of a build on real sample 1) are not made; each kept interest is returned without a description (assess()
    shows the evidence summary meanwhile) and its call is listed in `pending_descriptions`, to be asked by
    `describe_pending` after the profile is saved. Every other call and every decision is the same, so the profile
    (names, ids, categories, evidence, labels) is identical, and so are the descriptions once filled in."""
    events = list(events)
    result = InferenceResult(interests=[])
    deferred: dict[tuple[str, int], str] = {}  # (track prefix, position in the track's list) -> description message
    llm = CountingLLM(llm, result.calls_by_schema, guard, result.seconds_by_schema)

    video_in = build_video_input(aggregate_channels(events), aggregate_videos(events), limits)
    video_system = prompts.VIDEO_SYSTEM
    if explicit:
        add_explicit(video_in, explicit, limits)
        video_system += prompts.EXPLICIT_NOTE
    tracks: list[tuple[Source, str, PreparedInput, str]] = [("youtube", video_system, video_in, "y")]
    if include_music:
        music_in = build_music_input(aggregate_music(events), limits)
        tracks.append(("youtube_music", prompts.MUSIC_SYSTEM, music_in, "m"))

    for source, system, prepared, prefix in tracks:
        result.input_sizes[source] = len(prepared.lookup)
        if not prepared.lookup:
            result.from_cache[source] = False
            continue
        merged_names: dict[str, list[str]] = {}
        checked: dict[tuple[str, str], bool] = {}  # (name, category) -> verdict: asked once per build
        topic_lock = threading.Lock()

        def verify_topic(li, evidence):
            key = (li.name, li.category)
            if key not in checked:
                lines = [f"- {e.label[:60]}" + (f" ← {e.detail[:80]}" if e.detail else "") + f" ({e.active_days}일)" for e in evidence]
                out, hit = _call_cached(llm, prompts.TOPIC_SUPPORT_SYSTEM, prompts.topic_support_message(li.name, li.category, lines),
                                        cache_dir, schema=LLMTopicSupport)
                llm.add_call(result, hit)
                with topic_lock:
                    if key not in checked:
                        checked[key] = out.verdict == "근거 있음"
                        result.topic_checks[checked[key]] += 1
            return checked[key]

        track_deferred: dict[int, str] | None = {} if defer_descriptions else None
        raw, all_hit = _infer_track(llm, system, prepared, chunk_size, cache_dir, result, progress, source, merged_names,
                                    verify_topic, track_deferred)
        result.from_cache[source] = all_hit
        deferred.update({(prefix, n): msg for n, msg in (track_deferred or {}).items()})
        interests, dropped = resolve(raw, prepared, source, prefix, verify_topic)
        # names consolidation merged into an interest stay as its aliases (explainable merge; conversation matches)
        interests = [i.model_copy(update={"aliases": list(dict.fromkeys([*i.aliases, *merged_names.get(i.name, [])]))})
                     if merged_names.get(i.name) else i for i in interests]
        if source == "youtube_music":
            interests = _link_tastes(interests)
        result.interests.extend(interests)
        result.dropped_interests.extend(dropped)
    result.interests = _merge_identities(llm, result.interests, cache_dir, result, progress)
    rollup_deferred: dict[str, str] | None = {} if defer_descriptions else None
    result.interests = _add_cultures(llm, result.interests, cache_dir, result, progress, rollup_deferred)
    result.interests = assess_all(result.interests)
    if defer_descriptions:
        # resolve() numbers a track's interests by their position (id = prefix + position); an identity merge keeps
        # the strongest member's id and its description, exactly as the inline build keeps that member's description
        for i in result.interests:
            head, tail = i.id[:1], i.id[1:]
            if head == "c":  # a culture roll-up (culture.roll_up): one per name
                msg = (rollup_deferred or {}).get(i.name)
            else:
                msg = deferred.get((head, int(tail))) if tail.isdigit() else None
            if msg is not None:
                result.pending_descriptions[i.id] = PendingDescription(name=i.name, message=msg)
    return result


def describe_pending(llm: InterestLLM, pending: dict[str, PendingDescription], cache_dir: Path | None = None,
                     progress: Callable[[str], None] | None = None, guard: WriteGuard | None = None,
                     counts: Counter | None = None, seconds: Counter | None = None) -> dict[str, tuple[str, str]]:
    """Asks the description calls a `defer_descriptions` build left out (same prompts, same cache). Returns
    interest id -> (description, rationale) as the profile should show them: a description that says nothing beyond
    the name is replaced by the evidence summary by the caller, as assess() does (see `description_echoes`)."""
    counted = CountingLLM(llm, counts if counts is not None else Counter(), guard, seconds)
    items = list(pending.items())
    done = [0]
    if progress and items:
        progress(f"explain: describing 0/{len(items)}")

    def one(item):
        key, p = item
        out, _ = _call_cached(counted, prompts.DESCRIBE_SYSTEM, p.message, cache_dir, schema=LLMDescription)
        with counted._lock:
            done[0] += 1
        if progress:
            progress(f"explain: describing {done[0]}/{len(items)}")
        return key, (out.description, out.rationale)

    return dict(counted.map(one, items))


def _link_tastes(interests: list[Interest]) -> list[Interest]:
    """App addition (2026-11-18): a music taste ('2010년대 K-pop 걸그룹', Cultural Affinities) cites artist records that
    are also artist interests; record those as its members, so the nesting is explicit (map edges, includes) instead
    of looking like duplicates. Derived only from shared evidence, nothing inferred."""
    artists = {e.label: i.id for i in interests if cult.is_artist_interest(i) for e in i.evidence if e.kind == "artist"}
    out = []
    for i in interests:
        if i.category == "Cultural Affinities" and not i.member_ids:
            members = list(dict.fromkeys(artists[e.label] for e in i.evidence if e.label in artists and artists[e.label] != i.id))
            if members:
                i = i.model_copy(update={"member_ids": members})
        out.append(i)
    return out


def _short_lines(i: Interest, n: int = 4) -> list[str]:
    return [f"- {e.label[:40]}" + (f" ← {e.detail[:80]}" if e.detail else "") for e in i.evidence[:n]]


def _merge_identities(llm, interests: list[Interest], cache_dir, result, progress) -> list[Interest]:
    """'아이유' (video) + 'IU' (music) -> one interest; see identity.py."""
    def call(sys_, user, schema):
        out, hit = _call_cached(llm, sys_, user, cache_dir, schema=schema)
        llm.add_call(result, hit)
        return out

    scope = [i for i in interests if identity.needs_identity(i)]
    aliases = {}
    if len({i.source for i in scope}) <= 1:
        # one track only (e.g. no YouTube Music): consolidation already merged same-track spellings, so the
        # per-interest alias calls (cross-track spellings: '아이유' / 'IU') are skipped; core-name pairs remain
        scope_for_aliases: list[Interest] = []
    else:
        scope_for_aliases = scope
    if progress and scope_for_aliases:
        progress(f"identity: aliases 0/{len(scope_for_aliases)}")
    names = llm.map(lambda i: call(prompts.ALIAS_SYSTEM, prompts.alias_message(i.name, _short_lines(i)), LLMAliases).names,
                    scope_for_aliases)
    aliases = {i.id: n for i, n in zip(scope_for_aliases, names)}

    def same(a: Interest, b: Interest) -> bool:
        if progress:
            progress(f"identity: checking {a.name} = {b.name}")
        msg = prompts.same_entity_message(a.name, _short_lines(a, 3), b.name, _short_lines(b, 3))
        return call(prompts.SAME_ENTITY_SYSTEM, msg, LLMSameEntity).verdict == "같은 대상"

    return identity.merge_identities(interests, aliases, same)


def _add_cultures(llm, interests: list[Interest], cache_dir, result, progress,
                  deferred: dict[str, str] | None = None) -> list[Interest]:
    """Tag media interests with a culture sphere, then roll up Cultural Affinities."""
    def call(sys_, user, schema):
        out, hit = _call_cached(llm, sys_, user, cache_dir, schema=schema)
        llm.add_call(result, hit)
        return out

    def tag(i: Interest) -> Interest:
        if not cult.needs_culture(i):
            return i
        lines = [f"- {e.label[:40]}" + (f" ← {e.detail[:80]}" if e.detail else "") for e in i.evidence]
        c = call(prompts.CULTURE_SYSTEM, prompts.culture_message(i.name, lines), LLMCulture).culture
        c = cult.check_culture(i, c)
        return i.model_copy(update={"culture": None if c == cult.NO_CULTURE else c})

    total = sum(cult.needs_culture(i) for i in interests)
    if progress and total:
        progress(f"culture: tagging 0/{total}")
    interests = llm.map(tag, interests)

    def describe(name, sub, lines):
        if deferred is not None:  # asked after the profile is saved (describe_pending)
            deferred[name] = prompts.describe_message(name, sub, lines)
            return "", ""
        if progress:
            progress(f"culture: describing {name}")
        d = call(prompts.DESCRIBE_SYSTEM, prompts.describe_message(name, sub, lines), LLMDescription)
        return d.description, d.rationale

    return interests + cult.nest_tastes(interests, cult.roll_up(interests, describe))


def _evidence_lines(ids: list[str], lookup: dict) -> list[str]:
    out = []
    for e in ids:
        if e in lookup:
            ev = lookup[e]
            detail = f" ← {ev.detail[:80]}" if ev.detail else ""
            out.append(f"- {ev.label[:40]} ({ev.active_days}일 시청){detail}")
    return out


def _person_kind(call, name: str, ev_lines: list[str]) -> str:
    """Which kind of person. Noisy evidence can pull the choice away from the model's own
    reason ('리센느는 한국의 걸그룹이다' -> 게임), so the kind is asked again from the reason
    sentence alone. If the two disagree, the reason-only answer wins unless it is the
    YouTuber/broadcaster catch-all (which it overuses: '원이는 리센느의 멤버' -> 유튜버)."""
    k = call(prompts.PERSON_KIND_SYSTEM, prompts.person_kind_message(name, ev_lines), LLMPersonKind)
    k2 = call(prompts.PERSON_KIND_SYSTEM, prompts.person_kind_from_reason(name, k.reason), LLMPersonKind)
    if k2.kind != k.kind and k2.kind != PERSON_CATCH_ALL:
        return k2.kind
    return k.kind


def will_be_dropped(name: str, category: str, evidence: list, source: Source,
                    verify_topic: Callable[[LLMInterest, list], bool] | None) -> bool:
    """The decision `resolve` makes for a cluster, taken before its description is written (app addition
    2026-11-18): a generic name, or a video-track entity whose evidence never mentions its name, or a topic whose
    records the model check does not support, is dropped anyway, so it gets no description call. Same rules and
    same order as `resolve`; kept clusters are asked exactly what they were asked before."""
    if is_generic(name):
        return True
    if source == "youtube" and grounding(name, [_ev_text(e) for e in evidence]) == 0:
        topic = TOP_OF.get(category, "Entertainment & Media") != "Entertainment & Media"
        probe = LLMInterest(name=name, category=category, description="", rationale="", evidence_ids=[], confidence="low")
        return not (topic and verify_topic is not None and verify_topic(probe, evidence))
    return False


def _infer_track(llm, system, prepared, chunk_size, cache_dir, result, progress, source, merged_names=None,
                 verify_topic=None, deferred: dict[int, str] | None = None):
    """Single call (hosted models), or for small-context local models:
    map (LLM candidates per chunk) -> consolidate (code) -> per interest: categorize, [drop?], describe (LLM).
    A cluster that `resolve` would drop is kept as a placeholder without evidence (so it is reported as dropped
    and the ids of the other interests do not shift), and costs no description call."""
    parts = prepared.chunks(chunk_size)
    if len(parts) == 1:  # fits in one call: full schema directly
        if progress:
            progress(f"{source}: whole list 0/1")
        try:
            out, hit = _call_cached(llm, system, prompts.user_message(prepared.text), cache_dir)
        except UNFIT_ANSWER:
            # the whole list did not come out as one valid answer (too long, or stuck repeating: at temperature 0
            # asking again gives the same answer): take the chunked path (candidates per half, then per-interest
            # calls), which keeps every step and needs only short answers
            if len(prepared.lookup) < 2:
                raise
            result.split_fallbacks += 1
            return _infer_track(llm, system, prepared, (len(prepared.lookup) + 1) // 2, cache_dir, result, progress,
                                source, merged_names, verify_topic, deferred)
        llm.add_call(result, hit)
        if progress:
            progress(f"{source}: whole list 1/1")
        return out, hit
    hits = []

    def call(sys_, user, schema):
        out, hit = _call_cached(llm, sys_, user, cache_dir, schema=schema)
        hits.append(hit)
        llm.add_call(result, hit)
        return out

    def candidates(part):
        try:
            out = call(system + prompts.CANDIDATE_SUFFIX, prompts.user_message(part.text), LLMCandidateList)
        except UNFIT_ANSWER:  # long titles / an answer that did not fit: halve this chunk
            if len(part.lookup) <= 1:
                raise
            result.split_fallbacks += 1
            return [c for half in part.chunks((len(part.lookup) + 1) // 2) for c in candidates(half)]
        return [c for c in out.interests
                if any(e in part.lookup for e in c.evidence_ids) and c.name.strip() not in prompts.EXAMPLE_NAMES]

    done = [0]

    def chunk(part):
        out = candidates(part)
        with llm._lock:
            done[0] += 1
        if progress:
            progress(f"{source}: part {done[0]}/{len(parts)}")
        return out

    if progress:
        progress(f"{source}: part 0/{len(parts)}")
    # chunk order is kept, so consolidation (order-dependent merging) sees exactly the sequential candidate list
    cands = [c for part_cands in llm.map(chunk, parts) for c in part_cands]

    detailed = consolidate_detailed(cands, prepared.lookup)
    if merged_names is not None:
        merged_names.update({c.name: c.merged for c in detailed if c.merged})
    merged = [(c.name, c.category, c.evidence_ids, c.confidence) for c in detailed]
    if progress:
        progress(f"{source}: {len(cands)} candidates -> {len(merged)} interests")

    described = [0]

    def detail(indexed) -> LLMInterest:
        """One cluster's own chain (category -> [person kind] -> [drop?] -> description); clusters are independent."""
        n, (name, category, ids, confidence) = indexed
        ev_lines = _evidence_lines(ids, prepared.lookup)
        placeholder = LLMInterest(name=name, category=category, description="", rationale="", evidence_ids=[],
                                  confidence=confidence)
        if is_generic(name):  # dropped by resolve whatever its category: no model call at all
            return placeholder
        if source != "youtube_music":  # music track is always 음악 (see resolve)
            category = call(prompts.CATEGORY_SYSTEM, prompts.category_message(name, ev_lines), LLMCategory).category
            if category == "인물/크리에이터":  # the model's person catch-all: ask what kind of person
                category = PERSON_KIND_CATEGORY[_person_kind(call, name, ev_lines)]
        if will_be_dropped(name, category, [prepared.lookup[e] for e in ids if e in prepared.lookup], source, verify_topic):
            return placeholder.model_copy(update={"category": category})
        message = prompts.describe_message(name, category, ev_lines)
        if deferred is not None:  # asked after the profile is saved (describe_pending); position n = resolve's id
            deferred[n] = message
            description, rationale = "", ""
        else:
            d = call(prompts.DESCRIBE_SYSTEM, message, LLMDescription)
            description, rationale = d.description, d.rationale
        with llm._lock:
            described[0] += 1
        if progress:
            progress(f"{source}: describing {described[0]}/{len(merged)}")
        return LLMInterest(name=name, category=category, description=description,
                           rationale=rationale, evidence_ids=ids, confidence=confidence)

    if progress and merged:
        progress(f"{source}: describing 0/{len(merged)}")
    final = llm.map(detail, list(enumerate(merged, 1)))
    return LLMInterestList(interests=final), all(hits)
