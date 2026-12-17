"""Talk <-> interest links on a synthetic, hand-labelled set (tests/fixtures/semantic_links.json): word matching alone vs
word matching + meaning links (topics/semantic.py). Needs the embedding model (scripts/fetch_embedder.py).

    cd backend
    .venv/bin/python ../scripts/semantic_eval.py                 # current thresholds
    .venv/bin/python ../scripts/semantic_eval.py --sweep         # threshold grid
    .venv/bin/python ../scripts/semantic_eval.py --show          # every talk and its links

Link precision = links that go to an allowed interest / all links. Recall = talks that want a link and got at least one
allowed link / talks that want one. Small-talk links = links made in talks that want none.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from app.chat.schemas import Turn  # noqa: E402
from app.topics import retrieval, semantic  # noqa: E402
from app.usermodel.schemas import BuildInfo, Interest, UserModel  # noqa: E402

FIXTURE = BACKEND / "tests" / "fixtures" / "semantic_links.json"
NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)


def load():
    data = json.loads(FIXTURE.read_text())
    interests = [Interest(interest_id=f"i{k}", canonical_name=n, categories=["hobbies_activities"], related_topics=rel,
                          sub_category=sub, confidence=0.8, inferred_at=NOW, updated_at=NOW)
                 for k, (n, rel, sub) in enumerate(data["interests"])]
    model = UserModel(created_at=NOW, updated_at=NOW, sources=[], build=BuildInfo(engine="profiler-v1"), interests=interests)
    return model, data["talks"]


def run(model, talks, meaning: bool):
    if meaning:
        semantic.configure(True)
        if semantic.get_embedder() is None:
            sys.exit("embedding model not fetched: run scripts/fetch_embedder.py first")
    else:
        semantic.configure(False)
    rows = []
    for t in talks:
        turns = [Turn(speaker="AB"[i % 2], text=x, timestamp=NOW, source="text") for i, x in enumerate(t["turns"])]
        links, _ = retrieval.retrieve(model, turns, None)
        rows.append((t, [(lk.name, lk.connection_type, lk.similarity) for lk in links]))
    return rows


def score(rows):
    links = [(t, name) for t, ls in rows for name, _, _ in ls]
    good = sum(name in t["allowed"] for t, name in links)
    want = [(t, ls) for t, ls in rows if t["allowed"]]
    hit = sum(any(name in t["allowed"] for name, _, _ in ls) for t, ls in want)
    small = sum(len(ls) for t, ls in rows if not t["allowed"])
    return {"links": len(links), "precision": round(good / len(links), 3) if links else None,
            "recall": round(hit / len(want), 3), "talks_with_link_wanted": len(want), "small_talk_links": small}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()
    model, talks = load()
    print("word only      ", json.dumps(score(run(model, talks, False))))
    rows = run(model, talks, True)
    print("word + meaning ", json.dumps(score(rows)),
          f"(sim>={semantic.MIN_SIMILARITY}, margin>={semantic.MIN_MARGIN})")
    if args.show:
        for t, ls in rows:
            mark = "ok" if (not t["allowed"] and not ls) or any(n in t["allowed"] for n, _, _ in ls) else "--"
            print(f"  {mark} {t['id']:4s} {' / '.join(t['turns'])[:70]:70s} -> {ls}")
    if args.sweep:
        for sim in (0.25, 0.30, 0.35, 0.40):
            for margin in (0.10, 0.12, 0.15, 0.18, 0.20):
                semantic.MIN_SIMILARITY, semantic.MIN_MARGIN = sim, margin
                print(f"  sim>={sim:.2f} margin>={margin:.2f}", json.dumps(score(run(model, talks, True))))


if __name__ == "__main__":
    main()
