"""Captures still images of the real app for the illustrated demo video (compose90.py animates them).

  python capture90.py <workdir with token and takeout-sample.zip> <llm choice>

Test server :8001 only (copies of the consented profiles A/B). Every screen and card saved here is real app output;
the conversation is typed line by line through the API, as in the earlier recordings.
Needs data/demo.json (profile ids, interest to pick, dialogue). Writes <workdir>/cap/*.png and cap/meta.json: copy them
to cap90/ here for compose90.py. They show real profiles: never commit them.
"""
import json, sys, time, urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

W = Path(sys.argv[1]); LLM = sys.argv[2]
CAP = W / "cap"; CAP.mkdir(exist_ok=True)
TOKEN = (W / "token").read_text().strip(); API = "http://127.0.0.1:8001/api"; APP = "http://127.0.0.1:8001"
DEMO = json.loads((Path(__file__).parent / "data" / "demo.json").read_text())  # private, git-ignored (see compose90.py)
A_ID, B_ID, PICK, LINES = DEMO["profiles"]["A"], DEMO["profiles"]["B"], DEMO["pick"], DEMO["lines"]
DASH = {"width": 1280, "height": 760}
PHONE = {"width": 404, "height": 824}


def api(method, path, body=None):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read() or b"null")


def main():
    meta = {"rounds": []}
    init = f"""localStorage.setItem('cuetube.access_token', {json.dumps(TOKEN)}); localStorage.setItem('cuetube.live_view', 'people')"""
    demo_slot = api("POST", "/profiles", {"name": "새 참가자"})["active_id"]
    joins = []
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            dctx = b.new_context(viewport=DASH, device_scale_factor=1.5, locale="ko-KR")
            dctx.add_init_script(init)
            d = dctx.new_page()
            d.on("response", lambda r: joins.append(r.json()["join_token"]) if r.url.endswith("/join-token") and r.request.method == "POST" else None)

            # 1. upload: the new (empty) profile's Takeout card, then the real analysis starting
            d.goto(APP + "/#operator/profile")
            go = d.get_by_role("button", name="데이터 올리러 가기").first
            go.wait_for(timeout=20000); go.click()
            card = d.get_by_text("Google Takeout 시청 기록").first
            card.wait_for(timeout=10000); card.evaluate("e => { e.scrollIntoView({block: 'start'}); window.scrollBy(0, -140) }"); d.wait_for_timeout(600)
            d.screenshot(path=str(CAP / "up_before.png"))
            d.locator("input[type=file]").set_input_files(str(W / "takeout-sample.zip"))
            d.get_by_text("분석 중").first.wait_for(timeout=15000)
            d.evaluate("() => window.scrollTo(0, 0)"); d.wait_for_timeout(2500)
            d.screenshot(path=str(CAP / "up_busy.png"))
            api("POST", "/usermodel/rebuild/cancel")

            # 2. A's interest map, then one interest picked (the map zooms to it and the detail panel opens)
            d.get_by_text("참가자 A").first.click(); d.wait_for_timeout(800)
            d.get_by_text("관심사 지도").first.click()
            d.locator("canvas.uv__canvas").wait_for(timeout=15000); d.wait_for_timeout(3500)
            d.screenshot(path=str(CAP / "map_full.png"))
            fig = d.locator("figure.uv").bounding_box()
            meta["map_box"] = fig
            d.locator(".uv__search input").fill(PICK.split("·")[0]); d.wait_for_timeout(700)
            d.locator(".uv__results button").first.click(); d.wait_for_timeout(2600)
            d.screenshot(path=str(CAP / "map_pick.png"))
            d.screenshot(path=str(CAP / "map_pick_full.png"), full_page=True)
            # the picked interest's place in the full map: centre of the figure after the zoom
            meta["pick"] = PICK

            # 3. live dashboard + QR
            sid = api("POST", "/shared", {"A": A_ID, "B": B_ID, "llm": LLM, "display": "cards"})["session_id"]
            meta["session"] = sid
            d.goto(APP + "/#operator/live"); d.locator(".sbar__view").wait_for(timeout=20000); d.wait_for_timeout(1500)
            d.screenshot(path=str(CAP / "dash_idle.png"))
            d.get_by_text("휴대폰 연결").first.click()
            d.locator("svg.qr").wait_for(timeout=10000); d.wait_for_timeout(1200)
            d.screenshot(path=str(CAP / "dash_qr.png"))
            d.locator("svg.qr").screenshot(path=str(CAP / "qr.png"))

            # 4. the phone joins with that QR's own token
            pctx = b.new_context(viewport=PHONE, device_scale_factor=2, locale="ko-KR", is_mobile=True, has_touch=True)
            ph = pctx.new_page()
            ph.goto(f"http://localhost:8001/#join={joins[-1]}")
            ph.locator(".ph-cards").wait_for(timeout=20000)
            ph.add_style_tag(content=".ph-guide, .alert, .ph-error { display: none !important; }")  # "voice off on this test server"
            d.locator(".qr-modal__done").wait_for(timeout=20000); d.wait_for_timeout(900)
            d.screenshot(path=str(CAP / "dash_joined.png"))
            if d.locator(".qr-modal").count():
                d.locator(".qr-modal__backdrop").first.click(force=True)
            d.wait_for_timeout(1200); ph.wait_for_timeout(800)
            d.screenshot(path=str(CAP / "dash_r0.png")); ph.screenshot(path=str(CAP / "phone_r0.png"))

            # 5. the conversation, one typed line at a time; capture both screens after each round settles
            shown = ()
            for i, (sp, text) in enumerate(LINES, 1):
                t0 = time.time()
                api("POST", f"/shared/{sid}/turns", {"speaker": sp, "text": text})
                k = len(api("GET", f"/shared/{sid}")["turns"])
                s = None
                while time.time() - t0 < 40:
                    s = api("GET", f"/shared/{sid}"); pr = s.get("progress") or {}
                    pending = any(((x.get("rationale") or {}).get("status") == "pending") for x in s.get("suggestions", []))
                    if pr.get("turn_count", 0) >= k and pr.get("stage") in ("held", "done") and not pending:
                        break
                    time.sleep(0.3)
                time.sleep(1.5)  # let both screens render the new state
                pr = (s or {}).get("progress") or {}
                ids = tuple(x.get("id") for x in (s or {}).get("suggestions", []))
                new = bool(ids and ids != shown and pr.get("generation_ms"))
                if new:
                    shown = ids
                common = sum(1 for x in (s or {}).get("suggestions", []) if ((x.get("provenance") or {}).get("verified") or {}).get("interest"))
                d.screenshot(path=str(CAP / f"dash_r{i}.png")); ph.screenshot(path=str(CAP / f"phone_r{i}.png"))
                meta["rounds"].append({"speaker": sp, "text": text, "new_cards": new, "cards": len(ids), "interest_cards": common,
                                       "generation_ms": pr.get("generation_ms") if new else None})
                print(i, sp, meta["rounds"][-1])
            # the "Why?" sheet of the first card, as the phone shows it
            why = ph.get_by_text("왜?").first
            if why.count():
                why.click(); ph.wait_for_timeout(1200); ph.screenshot(path=str(CAP / "phone_why.png"))
            b.close()
    finally:
        api("DELETE", f"/profiles/{demo_slot}")
    meta["spent_today_usd"] = api("GET", "/llm")["spent_today_usd"]
    (CAP / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print("done", meta["spent_today_usd"])


if __name__ == "__main__":
    main()
