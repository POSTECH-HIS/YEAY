import json
import re

from yeay_profiler.inference.schema import Evidence, Interest
from yeay_profiler.universe import universe_data, universe_html


def mk(iid, name, cat, days, members=()):
    ev = Evidence(ref_id="c1", kind="channel", label=f"{name}</script><img src=x onerror=alert(1)>",
                  plays=days, active_days=days)
    return Interest(id=iid, name=name, category=cat, sub_category="음악", source="youtube", description="d",
                    rationale="r", confidence="low", evidence=[ev], support_days=days, member_ids=list(members))


ITEMS = [mk("y1", "에스파", "Entertainment & Media", 5), mk("y2", "오버워치", "Hobbies & Activities", 30),
         mk("c1", "K-pop", "Cultural Affinities", 5, ["y1"])]


def test_data_sorted_with_decisions():
    d = universe_data(ITEMS, {"y1": "hide"})
    assert [n["id"] for n in d["nodes"]] == ["y2", "c1", "y1"]  # strongest first; ties by name
    assert {n["id"]: n["decision"] for n in d["nodes"]} == {"y2": None, "c1": None, "y1": "hide"}
    assert [c["key"] for c in d["categories"]][3] == "Cultural Affinities"


def test_html_embeds_data_safely():
    html = universe_html(ITEMS, animate=False)
    script = html.split("<script>", 1)[1]
    assert script.count("</script>") == 1  # watch-history text can't close the script tag
    data = json.loads(re.search(r"const DATA = (.*);\nconst ANIMATE", script).group(1).replace("<\\/", "</"))
    assert data["nodes"][2]["evidence"][0].startswith("에스파</script>")  # intact after unescaping
    assert "const ANIMATE = false" in html and "innerHTML" not in html
