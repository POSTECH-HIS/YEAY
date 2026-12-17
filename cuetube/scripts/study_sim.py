"""SIMULATED two-person study (a proxy, not a user study): replay existing dialogues turn by turn through the real
recommendation path (ConversationService, the local Ollama model) under the study's two conditions and measure what
the cards would have offered.

    cd backend
    .venv/bin/python ../scripts/study_sim.py --out /scratch/sim.json \
        [--topical /scratch/tc/test_freq.json --topical-n 4] [--ko-conv /path/ko_conv_1.json ...] [--golden] \
        [--pairs personas,none,related] [--slot-a DIR --slot-b DIR] [--reasons] [--max-turns 12]

Conditions (the `condition` field the study panel uses): context_only (conversation only; the same for every profile
pair, so it runs once per dialogue) and context_youtube (with interests; once per profile pair).

Per condition: rounds; share of rounds with an eligible interest link; interest cards (a card whose provenance has a
verified interest); on-flow proxy for "이 얘기 했어요" = cosine similarity (topics/semantic.py model) of the card topic to
the next 1-3 real turns of the dialogue, as the max over them (share >= 0.45, rank.FIT_CLOSE); ranking rejections by
reason. --reasons also runs the reason call and counts reasons that mention a turn not shown to the model.

Profile pairs: synthetic only by default (personas = tests/fixtures/personas.json; none = no common ground; related =
common ground only by meaning). --slot-a / --slot-b use two existing profile slot directories (user_model.json): local
model only, nothing leaves the server, and the output holds counts only (no interest names, no topics) unless
--show-cards. Never commit the output.
"""
import argparse
import asyncio
import json
import statistics
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND.parent / "scripts"))

from app.chat.participants import Participant  # noqa: E402
from app.chat.service import ConversationService  # noqa: E402
from app.chat.session_store import SessionStore  # noqa: E402
from app.config import Settings  # noqa: E402
from app.ollama_client import OllamaClient  # noqa: E402
from app.topics import semantic  # noqa: E402
from app.topics.recommender import TopicRecommendationService  # noqa: E402
from app.usermodel.schemas import Evidence, Interest, UserModel  # noqa: E402

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)
ON_FLOW = 0.45
LOOKAHEAD = 3


# ---------- dialogues ----------


def golden_dialogue():
    from term_golden import CONVERSATION
    return [("golden_ko", [(s, t) for s, t in CONVERSATION])]


def topical(path: Path, n: int, max_turns: int):
    data = json.loads(path.read_text())
    out = []
    for key in sorted(data)[:n]:  # deterministic: the first n conversation ids
        turns = [("A" if m["agent"] == "agent_1" else "B", m["message"].strip()) for m in data[key]["content"]]
        out.append((f"topical_{len(out) + 1}", [(s, t[:300]) for s, t in turns if t][:max_turns]))
    return out


def ko_conv(paths: list[Path], max_turns: int):
    out = []
    for p in paths:
        d = json.loads(p.read_text())
        turns = [(seg["speaker"], seg["text"]) for seg in d["segments"] if seg.get("kind") == "turn" and seg.get("text")]
        out.append((p.stem, turns[:max_turns]))
    return out


# ---------- profiles ----------


class Src:
    def __init__(self, model: UserModel, evidence: dict[str, Evidence]):
        self.m, self.ev = model, evidence

    def model(self, slot=None):
        return self.m

    def evidence_by_ids(self, ids):
        return [self.ev[i] for i in ids if i in self.ev]


def synthetic(prefix: str, rows) -> Src:
    interests, ev = [], {}
    for k, (name, cat, related) in enumerate(rows):
        iid = f"i_{prefix}{k:06d}"
        eids = []
        for j in range(3):
            eid = f"{iid}_e{j}"
            ev[eid] = Evidence(evidence_id=eid, source_type="watch_history", title=f"{name} {j + 1}", channel_title=f"{name} 채널",
                               active_days=j + 1)
            eids.append(eid)
        interests.append(Interest(interest_id=iid, canonical_name=name, categories=[cat], related_topics=related, evidence_ids=eids,
                                  evidence_count=3, confidence=0.7, inferred_at=NOW, updated_at=NOW))
    return Src(UserModel(created_at=NOW, updated_at=NOW, sources=[], build={}, interests=interests), ev)


def persona_pair():
    from tests.persona_support import persona
    out = []
    for name in ("persona_a", "persona_b"):
        m, ev = persona(name)
        out.append(Src(m, {e.evidence_id: e for e in ev}))
    return tuple(out)


SYNTHETIC = {
    "none": (  # nothing in common, not even by meaning
        [("K-pop", "entertainment_media", ["아이돌", "걸그룹"]), ("메이크업 튜토리얼", "lifestyle", ["화장", "뷰티"]),
         ("한국 드라마 리뷰", "entertainment_media", ["드라마", "넷플릭스 드라마"])],
        [("파이썬 프로그래밍", "learning", ["코딩", "개발"]), ("우주 다큐멘터리", "learning", ["우주", "천문학"]),
         ("바다낚시", "hobbies_activities", ["낚시", "루어"])]),
    "related": (  # common ground only by meaning (캠핑 / 등산, not in the bridge table)
        [("캠핑", "lifestyle", ["차박", "캠핑 장비", "텐트"]), ("K-pop", "entertainment_media", ["아이돌", "걸그룹"]),
         ("경제 뉴스 해설", "learning", ["경제", "금리"])],
        [("등산", "hobbies_activities", ["산행", "트레킹", "국립공원"]), ("파이썬 프로그래밍", "learning", ["코딩", "개발"]),
         ("메이크업 튜토리얼", "lifestyle", ["화장", "뷰티"])]),
}


def slot_pair(a: Path, b: Path):
    from app.usermodel.store import UserModelStore
    out = []
    for d in (a, b):
        store = UserModelStore(d)
        model = store.load()
        if model is None:
            sys.exit(f"no profile in {d}")
        out.append(Src(model, {e.evidence_id: e for e in store.evidence()}))
    return tuple(out)


# ---------- one run ----------


class NoReasons:
    """The recommender without its reason step (faster; reasons are not what most measures look at)."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        if name == "explain":
            raise AttributeError(name)
        return getattr(self._inner, name)


async def run(dialogue, condition, pair, client, reasons: bool, settings):
    rec = TopicRecommendationService(client, settings.context_window_turns, settings.ollama_max_retries)
    svc = ConversationService(SessionStore(5, 3600), settings, rec if reasons else NoReasons(rec))
    session = svc.create_session()
    if pair is not None:
        for s, src in zip("AB", pair):
            session.participants[s] = Participant(speaker=s, kind="imported", ref=f"sim_{s}", label=s, source=src)
    session.condition = condition
    rounds, n_traces = [], 0
    t0 = time.perf_counter()
    for k, (sp, text) in enumerate(dialogue):
        await svc.add_turn(session.id, sp, text)
        new, n_traces = session.traces[n_traces:], len(session.traces)
        ran = [tr for tr in new if not tr.get("held")]
        if not ran:
            continue
        tr, info = ran[-1], session.recommendation
        cards = [{"topic": c.topic, "interest": bool(((c.provenance or {}).get("verified") or {}).get("interest")),
                  "rationale": c.rationale} for c in session.suggestions]
        rounds.append({"after_turn": k + 1, "status": info.status if info else None, "pair_state": tr.get("pair_state"),
                       "error": tr.get("error"), "empty_answer": "ranking" in tr and not tr["ranking"],
                       "eligible_links": sum(1 for x in tr.get("links", []) if x.get("eligible")),
                       "rejected": [x["rejected"] for x in tr.get("ranking", []) if x.get("rejected")], "cards": cards})
    return rounds, time.perf_counter() - t0


def score(rounds, dialogue, emb):
    """Adds the on-flow proxy to every card: max cosine similarity of its topic to the next 1-3 real turns."""
    for r in rounds:
        nxt = [t for _, t in dialogue[r["after_turn"]: r["after_turn"] + LOOKAHEAD]]
        for c in r["cards"]:
            if not nxt:
                c["next_sim"] = None
                continue
            v = emb.encode([c["topic"], *nxt])
            c["next_sim"] = round(float((v[1:] @ v[0]).max()), 3)


def future_turn_claims(rounds, n_turns_seen):
    """Reasons that cite a turn token beyond the turns the round saw, or describe a turn that has not happened."""
    bad = total = 0
    for r in rounds:
        for c in r["cards"]:
            why = c.get("rationale") or {}
            if why.get("status") != "ready":
                continue
            total += 1
            text = " ".join(str(why.get(k) or "") for k in ("conversation", "interests", "why_now"))
            refs = why.get("refs") or {}
            beyond = any(v.get("kind") == "turn" and v.get("n", 0) > r["after_turn"] for v in refs.values())
            if beyond or "다음 발화" in text or "next turn" in text.lower():
                bad += 1
    return bad, total


def summary(runs):
    rounds = [r for run_ in runs for r in run_["rounds"]]
    cards = [c for r in rounds for c in r["cards"]]
    sims = [c["next_sim"] for c in cards if c.get("next_sim") is not None]
    rej = Counter(x for r in rounds for x in r["rejected"])
    out = {"runs": len(runs), "rounds": len(rounds), "ok_rounds": sum(r["status"] == "ok" for r in rounds),
           "rounds_with_interest_link": f"{sum(r['eligible_links'] > 0 for r in rounds)}/{len(rounds)}",
           "cards": len(cards), "interest_cards": sum(c["interest"] for c in cards),
           "on_flow_share": round(sum(s >= ON_FLOW for s in sims) / len(sims), 2) if sims else None,
           "next_sim_median": round(statistics.median(sims), 3) if sims else None,
           "rejections": dict(rej.most_common()), "seconds": round(sum(r["seconds"] for r in runs))}
    pair_states = Counter(r["pair_state"] for r in rounds)
    out["pair_states"] = dict(pair_states)
    claims = [future_turn_claims(r["rounds"], 0) for r in runs]
    if any(t for _, t in claims):
        out["reasons_with_future_turns"] = f"{sum(b for b, _ in claims)}/{sum(t for _, t in claims)}"
    return out


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--endpoint", default="http://127.0.0.1:11434")
    ap.add_argument("--model", default="qwen3:8b")
    ap.add_argument("--golden", action="store_true")
    ap.add_argument("--topical", type=Path)
    ap.add_argument("--topical-n", type=int, default=4)
    ap.add_argument("--ko-conv", type=Path, nargs="*", default=[])
    ap.add_argument("--max-turns", type=int, default=12)
    ap.add_argument("--pairs", default="personas,none,related")
    ap.add_argument("--slot-a", type=Path)
    ap.add_argument("--slot-b", type=Path)
    ap.add_argument("--reasons", action="store_true")
    ap.add_argument("--no-context-only", action="store_true", help="skip the conversation-only runs (already measured)")
    ap.add_argument("--show-cards", action="store_true", help="keep topics in the output (synthetic profiles only)")
    args = ap.parse_args()
    if args.max_turns > 18:
        sys.exit("--max-turns above 18: the session keeps only its last 20 traces, rounds would be missed")

    dialogues = (golden_dialogue() if args.golden else []) + (topical(args.topical, args.topical_n, args.max_turns) if args.topical else []) \
        + ko_conv(args.ko_conv, args.max_turns)
    pairs = {}
    for p in [x for x in args.pairs.split(",") if x and x != "-"]:
        pairs[p] = persona_pair() if p == "personas" else tuple(synthetic(p[:2] + str(k), rows) for k, rows in enumerate(SYNTHETIC[p]))
    real = args.slot_a is not None and args.slot_b is not None
    if real:
        pairs["real_samples"] = slot_pair(args.slot_a, args.slot_b)

    semantic.configure(True)
    emb = semantic.get_embedder()
    if emb is None:
        sys.exit("embedding model not fetched: run scripts/fetch_embedder.py first")
    settings = Settings(voice_enabled=False, diar_enabled=False, max_turn_chars=400, max_turns_per_session=200)
    client = OllamaClient(args.endpoint, args.model, 180, 1)
    results = {"conditions": {}, "runs": []}
    for name, dialogue in dialogues:
        plan = ([] if args.no_context_only else [("context_only", "-", None)]) + [("context_youtube", p, pr) for p, pr in pairs.items()]
        for condition, pname, pair in plan:
            rounds, secs = await run(dialogue, condition, pair, client, args.reasons, settings)
            score(rounds, dialogue, emb)
            entry = {"dialogue": name, "condition": condition, "pair": pname, "rounds": rounds, "seconds": secs}
            results["runs"].append(entry)
            print(json.dumps({"dialogue": name, "condition": condition, "pair": pname, "rounds": len(rounds), "s": round(secs)}), flush=True)
    groups: dict[str, list] = {}
    for r in results["runs"]:
        groups.setdefault(r["condition"], []).append(r)
        if r["condition"] == "context_youtube":
            groups.setdefault(f"context_youtube/{r['pair']}", []).append(r)
    results["conditions"] = {k: summary(v) for k, v in groups.items()}
    if real and not args.show_cards:  # counts only: no topics / reasons of a real person's profile pair in the file
        for r in results["runs"]:
            for rd in r["rounds"]:
                rd["cards"] = [{"interest": c["interest"], "next_sim": c.get("next_sim")} for c in rd["cards"]]
    args.out.write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str))
    print(json.dumps(results["conditions"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
