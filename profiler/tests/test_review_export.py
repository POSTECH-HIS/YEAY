from datetime import date, datetime, timezone

from yeay_profiler.export import build_profile
from yeay_profiler.inference.schema import Evidence, Interest
from yeay_profiler.review import ReviewState


def interest(iid, name, days):
    ev = Evidence(ref_id="c1", kind="channel", label=f"{name} 채널", url="https://x", plays=3, active_days=days)
    return Interest(id=iid, name=name, category="Hobbies & Activities", sub_category="게임", source="youtube", description="d", rationale="r",
                    confidence="high", evidence=[ev], support_days=days)


def test_review_set_history_and_counts():
    r = ReviewState()
    assert r.set("y1", "keep") and r.set("y1", "hide")
    assert not r.set("y1", "hide")  # no-op not logged
    assert r.set("y2", "not_me") and r.set("y2", None)
    assert r.decisions == {"y1": "hide"}
    assert [(e.interest_id, e.decision) for e in r.history] == [
        ("y1", "keep"), ("y1", "hide"), ("y2", "not_me"), ("y2", None)]
    assert r.counts(["y1", "y2", "y3"]) == {"keep": 0, "hide": 1, "not_me": 0, "undecided": 2}


def test_review_roundtrip(tmp_path):
    r = ReviewState()
    r.set("y1", "keep")
    p = tmp_path / "review.json"
    r.save(p)
    assert ReviewState.load(p) == r
    assert ReviewState.load(tmp_path / "missing.json") == ReviewState()


def test_export_only_keep_and_no_leak():
    items = [interest("y1", "롤", 3), interest("y2", "비밀취미", 9), interest("y3", "틀린추론", 5),
             interest("y4", "미정", 1), interest("m1", "IU", 7)]
    r = ReviewState()
    r.set("y1", "keep"); r.set("y2", "hide"); r.set("y3", "not_me"); r.set("m1", "keep")
    prof = build_profile(items, r, (date(2026, 7, 13), date(2026, 10, 13)), model="m",
                         now=datetime(2026, 11, 17, tzinfo=timezone.utc))
    assert [i["name"] for i in prof["interests"]] == ["IU", "롤"]  # sorted by support_days
    text = str(prof)
    assert "비밀취미" not in text and "틀린추론" not in text and "미정" not in text
    assert prof["review_summary"] == {"keep": 2, "hide": 1, "not_me": 1, "undecided": 1}
    assert prof["period"] == {"start": "2026-07-13", "end": "2026-10-13"}
    first = prof["interests"][0]
    assert first["rationale"] == "r"
    assert first["evidence"][0] == {"kind": "channel", "label": "IU 채널", "detail": None,
                                    "active_days": 7, "plays": 3, "url": "https://x"}
