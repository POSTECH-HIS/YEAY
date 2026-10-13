"""Optional browser smoke test for the running app (backend :8000 + Vite :5173 with a live Ollama).

Not a project dependency. Setup (outside the repo):
    python3 -m venv /tmp/pw && /tmp/pw/bin/pip install playwright
    /tmp/pw/bin/playwright install chromium-headless-shell   # needs Chromium system libs
Run:
    /tmp/pw/bin/python scripts/ui_smoke.py /tmp/topicflow-shots
Checks: A/B auto toggle, topic cards, IME Enter guard, double-submit guard,
HTML rendered as text, debug panel, LLM error hint, network error banner, new session.
Screenshots (ui_*.png) are written to the given directory.
"""

import json
import os
import sys
from playwright.sync_api import sync_playwright

S = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(S, exist_ok=True)
URL = "http://127.0.0.1:5173/"
results = {}
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    dialogs = []
    def on_dialog(d):
        dialogs.append(d.message)
        d.dismiss()
    page.on("dialog", on_dialog)
    page.goto(URL)
    page.wait_for_selector(".status--ok", timeout=15000)
    page.screenshot(path=f"{S}/ui_0_empty.png")
    inp = page.locator(".composer__input")

    def say(text):
        inp.fill(text)
        inp.press("Enter")
        page.wait_for_function("() => !document.querySelector('.bubble--pending')", timeout=120000)

    # speaker auto toggles A -> B -> A ...
    for t in ["요즘 주말에는 주로 뭐 하세요?", "저는 최근에 러닝을 시작했어요.", "오 저도 러닝 좋아해요. 어디서 뛰세요?", "주로 강변에서 뛰는데 여행 가서도 뛰어보고 싶어요."]:
        say(t)
    results["speakers"] = page.locator(".bubble__speaker").all_inner_texts()
    results["cards"] = page.locator(".card").all_inner_texts()
    results["current"] = page.locator(".topics__current").inner_text()
    results["reason_hidden_by_default"] = page.locator(".debug").count() == 0
    page.screenshot(path=f"{S}/ui_1_suggestions.png")

    # IME: Enter during composition must not submit
    n = page.locator(".bubble").count()
    inp.fill("조합 중인 글자")
    inp.evaluate("el => el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', keyCode: 229, isComposing: true, bubbles: true}))")
    page.wait_for_timeout(500)
    results["ime_enter_ignored"] = page.locator(".bubble").count() == n and inp.input_value() == "조합 중인 글자"

    # Double submit: two rapid Enters -> one turn
    inp.fill("<img src=x onerror=alert(1)> 테스트")
    inp.press("Enter"); inp.press("Enter")
    page.wait_for_function("() => !document.querySelector('.bubble--pending')", timeout=120000)
    results["double_submit_one_turn"] = page.locator(".bubble").count() == n + 1
    results["html_rendered_as_text"] = "<img" in page.locator(".bubble__text").last.inner_text() and page.locator(".bubble img").count() == 0
    results["no_dialogs"] = dialogs == []

    # Debug panel
    page.get_by_role("button", name="디버그").click()
    results["debug_panel"] = page.locator(".debug").inner_text().replace("\n", " | ")[:300]
    page.screenshot(path=f"{S}/ui_2_debug.png", full_page=True)
    page.get_by_role("button", name="디버그").click()

    # Simulated LLM failure (response mocked at the network layer): previous cards kept + error hint
    def llm_down(route):
        resp = route.fetch()
        body = resp.json()
        body["recommendation"] = {**body["recommendation"], "status": "error", "error_type": "llm_unavailable",
                                  "message": "추천 모델에 연결할 수 없어요. 대화는 저장되었습니다."}
        route.fulfill(response=resp, json=body)
    page.route("**/api/sessions/*/turns", llm_down)
    say("다음엔 제주도 가보고 싶어요.")
    results["llm_error_hint"] = page.locator(".topics__hint").inner_text()
    page.screenshot(path=f"{S}/ui_3_llm_error.png")
    page.unroute("**/api/sessions/*/turns")

    # Backend unreachable -> banner, typed text kept
    page.route("**/api/sessions/*/turns", lambda r: r.abort())
    inp.fill("네트워크 실패 테스트")
    inp.press("Enter")
    page.wait_for_selector(".alert")
    results["network_error_banner"] = page.locator(".alert").inner_text()
    results["text_kept_after_error"] = inp.input_value() == "네트워크 실패 테스트"
    page.unroute("**/api/sessions/*/turns")

    # Desktop layout
    page.set_viewport_size({"width": 1280, "height": 800})
    page.screenshot(path=f"{S}/ui_4_desktop.png")

    # New conversation (confirm dialog accepted)
    page.remove_listener("dialog", on_dialog)
    page.once("dialog", lambda d: d.accept())
    page.get_by_role("button", name="새 대화").click()
    page.wait_for_selector(".conversation--empty")
    results["new_session_empty"] = True
    b.close()
print(json.dumps(results, ensure_ascii=False, indent=1))
