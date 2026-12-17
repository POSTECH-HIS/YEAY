"""Common ground by meaning between two profiles on a synthetic, hand-labelled set (tests/fixtures/semantic_pairs.json):
which A-B interest pairs topics/semantic.related_pairs accepts with the current thresholds, per split (dev = the cases
the thresholds were chosen on, test = held out, live = the two pairs of the first real-model check, added after it
showed a wrong pair). Needs the embedding model (scripts/fetch_embedder.py).

    cd backend
    .venv/bin/python ../scripts/pair_eval.py            # precision / recall per split
    .venv/bin/python ../scripts/pair_eval.py --show     # every accepted and every missed pair
    .venv/bin/python ../scripts/pair_eval.py --time     # cost of one pair computation (two 41-interest profiles)

Precision = accepted pairs that are labelled related / accepted pairs. Recall = labelled pairs accepted / labelled
pairs. "False common ground" = cases with no related pair in which at least one pair was accepted (the pair would wrongly
count as "shared").
"""
import argparse
import json
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from app.topics import semantic  # noqa: E402

FIXTURE = BACKEND / "tests" / "fixtures" / "semantic_pairs.json"


def evaluate(emb, cases, show=False):
    out = {}
    for split in ("dev", "test", "live"):
        tp = fp = pos = false_ground = empty = 0
        for c in (c for c in cases if c["split"] == split):
            av = semantic.pair_vectors(emb, [(n, rel) for n, rel, _ in c["a"]])
            bv = semantic.pair_vectors(emb, [(n, rel) for n, rel, _ in c["b"]])
            pairs = semantic.related_pairs(av, bv, semantic.pool_baseline(emb, av), semantic.pool_baseline(emb, bv))
            got = {(c["a"][i][0], c["b"][j][0]): s for i, j, s in pairs}
            want = {tuple(p) for p in c["related"]}
            tp += len(set(got) & want)
            fp += len(set(got) - want)
            pos += len(want)
            if not want:
                empty += 1
                false_ground += bool(got)
            if show:
                for p, s in got.items():
                    print(f"{split:4} {c['id']:14} {'ok   ' if p in want else 'WRONG'} {s:.3f}  {p[0]} / {p[1]}")
                for p in want - set(got):
                    print(f"{split:4} {c['id']:14} missed       {p[0]} / {p[1]}")
        out[split] = {"accepted": tp + fp, "correct": tp, "labelled": pos,
                      "precision": round(tp / (tp + fp), 2) if tp + fp else None, "recall": round(tp / pos, 2) if pos else None,
                      "false_common_ground": f"{false_ground}/{empty}"}
    return out


def timing(emb):
    from tests.universe_support import profile
    m, _ = profile("large")
    items = [(i.canonical_name, i.related_topics) for i in m.interests]
    other = [(f"{n} 이야기", rel) for n, rel in items]
    t0 = time.perf_counter()
    av, bv = semantic.pair_vectors(emb, items), semantic.pair_vectors(emb, other)
    t1 = time.perf_counter()
    semantic.related_pairs(av, bv, semantic.pool_baseline(emb, av), semantic.pool_baseline(emb, bv))
    t2 = time.perf_counter()
    semantic.pair_vectors(emb, items), semantic.pair_vectors(emb, other)
    t3 = time.perf_counter()
    return {"interests": [len(items), len(other)], "encode_ms": round((t1 - t0) * 1000), "match_ms": round((t2 - t1) * 1000, 1),
            "encode_again_ms (embedder cache)": round((t3 - t2) * 1000, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--time", action="store_true")
    args = ap.parse_args()
    semantic.configure(True)
    emb = semantic.get_embedder()
    if emb is None:
        sys.exit("embedding model not fetched: run scripts/fetch_embedder.py first")
    cases = json.loads(FIXTURE.read_text())["cases"]
    print(json.dumps({"thresholds": {"similarity": semantic.PAIR_MIN_SIMILARITY, "score": semantic.PAIR_MIN_SCORE,
                                     "gap": semantic.PAIR_MIN_GAP, "min_interests": semantic.PAIR_MIN_INTERESTS},
                      **evaluate(emb, cases, args.show)}, ensure_ascii=False, indent=1))
    if args.time:
        print(json.dumps(timing(emb), ensure_ascii=False))


if __name__ == "__main__":
    main()
