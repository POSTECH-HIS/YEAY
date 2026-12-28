"""Renders the illustrated demo video frame by frame from stage90.html (no real-time capture, so no judder).

  python compose90.py <out.mp4> [--preview t1,t2,...]

Needs, all private and git-ignored: cap90/ (from capture90.py), ill90/ (illustrations, ill.json, quads.json) and
data/demo.json, which holds everything about the two participants:
  {"profiles": {"A": "<profile id>", "B": "<profile id>"}, "pick": "<interest of A to open on the map>",
   "lines": [["A", "<text>"], ["B", "<text>"]], "hot": ["<interest to highlight>"],
   "people": {"A": {"total": 12, "names": ["<interest>"]}, "B": {"total": 9, "names": ["<interest>"]}}}
Serve this folder first: python3 -m http.server 8765 --bind 127.0.0.1 (another port: CUE_PORT).
CUE_LANG=en for English overlay text, CUE_RANGE=start,end (seconds) for a clip.
"""
import json, os, subprocess, sys
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
OUT = Path(sys.argv[1])
PREVIEW = [float(x) for x in sys.argv[3].split(",")] if len(sys.argv) > 3 and sys.argv[2] == "--preview" else None
FPS = 30
meta = json.loads((HERE / "cap90" / "meta.json").read_text())
ill_cfg = json.loads((HERE / "ill90" / "ill.json").read_text())
DEMO = json.loads((HERE / "data" / "demo.json").read_text())


def matrix3d(w, h, quad):
    """CSS matrix3d that maps a w x h element onto quad (4 points, element px)."""
    src = [(0, 0), (w, 0), (w, h), (0, h)]
    A, B = [], []
    for (x, y), (u, v) in zip(src, quad):
        A += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        B += [u, v]
    M = [row + [rhs] for row, rhs in zip(A, B)]          # Gauss-Jordan, 8x8
    for c in range(8):
        piv = max(range(c, 8), key=lambda r: abs(M[r][c])); M[c], M[piv] = M[piv], M[c]
        for r in range(8):
            if r != c:
                f = M[r][c] / M[c][c]; M[r] = [a - f * b for a, b in zip(M[r], M[c])]
    h0, h1, h2, h3, h4, h5, h6, h7 = [M[i][8] / M[i][i] for i in range(8)]
    m = [h0, h3, 0, h6, h1, h4, 0, h7, 0, 0, 1, 0, h2, h5, 0, 1]
    return "matrix3d(" + ",".join(f"{v:.10f}" for v in m) + ")"


# the drawn laptop screen (illustration px, 2000x1500 shown at 0.72 from x=240): the real upload page sits on it, sharp at any zoom
_q = json.loads((HERE / "ill90" / "quads.json").read_text())
ill_cfg["laptop"]["cup"] = "ill90/s1_cup.png"
ill_cfg["laptop"]["quad"] = _q["laptop"]
gens = [r["generation_ms"] for r in meta["rounds"] if r["generation_ms"]]
avg = sum(gens) / len(gens) / 1000

CFG = {
    "cap": "cap90/",
    "ill": ill_cfg,
    "rounds": meta["rounds"],
    "llm": "Claude Haiku 5.5",
    "truth": "실제 시스템 화면 · 대화는 텍스트로 입력",
    "btn": {"up": [132, 326], "qr": [973, 108]},
    "mapFocus": [360, 420, 560, 340],
    "pickFocus": [600, 320, 680, 440],
    "people": DEMO["people"],
    "hot": DEMO["hot"],
    "side": {
        "upload": '<div class="it"><h3>Google Takeout → CueTube</h3><p>받은 zip을 그대로 올리면 분석 기간 안의 <b>영상 제목·채널·날짜만</b> 남기고 원본은 바로 지워요.</p></div>'
                  '<div class="it"><h3>관심사 찾기</h3><p>서버의 모델이 시청 기록에서 <b>관심사</b>를 찾아요. 관심사마다 <b>근거가 된 영상</b>이 붙어요.</p></div>',
        "map": '<div class="it"><p>분석이 끝나면 (시간 생략)</p></div>'
               '<div class="it"><h3>분야별 지역</h3><p>하는 것 · 보는 것 · 배우는 것 · <b>문화 취향</b> · 생활</p></div>'
               '<div class="it"><h3>원과 점</h3><p>원이 클수록 <b>많은 날</b> 본 관심사, 점 하나는 <b>실제 시청 기록</b> 한 번</p></div>'
               '<div class="it"><h3>누르면 근거</h3><p>근거 기록을 보고 <b>맞아요 / 아니에요</b>로 직접 고쳐요</p></div>',
        "qr": '<div class="it"><h3>대시보드에서 “휴대폰 연결”</h3><p>이 대화 하나에만, <b>한 번만</b> 쓸 수 있는 QR이 떠요.</p></div>',
    },
    "facts": f"<div>발화 → 카드 평균 <b>{avg:.1f}초</b></div><div>화면과 카드는 모두 <b>실제 시스템 출력</b></div><div>대화는 텍스트로 입력 · 업로드는 <b>가상 데이터</b></div>",
    # overlay text; the app screens are never changed. person/personSub/pop/popSmall are JS template bodies over a, b
    "tx": {
        "cap_meet": "처음 만난 두 사람, <b>무슨 얘기를 하지?</b>", "cap_laptop": "먼저 각자의 <b>YouTube 시청 기록</b>으로",
        "cap_scan": "휴대폰으로 <b>QR</b>을 찍으면 연결", "cap_happy": "대화가 <b>이어집니다</b>",
        "file": "시연용 가상 시청 기록", "k_upload": "각자 YouTube 시청 기록을 올려요", "k_map": "관심사 지도", "k_qr": "휴대폰으로 QR 찍어 연결",
        "people": "두 사람의 관심사 프로필", "peopleTruth": "실제 참가자 A·B의 프로필 (동의 받음)", "main": "휴대폰을 가운데 두고 대화",
        "tag": "처음 만난 사이에도, <b>이야기가 끊기지 않게</b>",
        "person": "참가자 ${a}", "personSub": "시청 기록에서 찾은 관심사 ${a}개 중 일부",
        "pop": "새 추천 ${a}장${b ? ` · 관심사 연결 ${b}장` : ''}", "popSmall": "발화 → 카드 ${a}초 · ${b}",
    },
}

# English overlay text (for the English slides); the app screens stay as they are
EN = {
    "truth": "Real system screens · dialogue typed as text",
    "side": {
        "upload": '<div class="it"><h3>Google Takeout → CueTube</h3><p>Upload the zip as it is. Only <b>video titles, channels and dates</b> in the analysis period are kept; the file is deleted at once.</p></div>'
                  '<div class="it"><h3>Finding interests</h3><p>A model on our server finds <b>interests</b> in the watch history. Each interest comes with <b>the videos behind it</b>.</p></div>',
        "map": '<div class="it"><p>Once the analysis is done (time skipped)</p></div>'
               '<div class="it"><h3>Category regions</h3><p>do · watch · learn · <b>cultural taste</b> · lifestyle</p></div>'
               '<div class="it"><h3>Circles and dots</h3><p>Bigger circle = watched on <b>more days</b>; one dot = <b>one real play</b></p></div>'
               '<div class="it"><h3>Click for evidence</h3><p>See the records behind it and fix it yourself: <b>that\'s me / not me</b></p></div>',
        "qr": '<div class="it"><h3>“Connect phone” on the dashboard</h3><p>A QR code for this talk only, usable <b>once</b>.</p></div>',
    },
    "facts": f"<div>Speech → card in <b>{avg:.1f} s</b> on average</div><div>Screens and cards are <b>real system output</b></div><div>Dialogue typed as text · upload uses <b>sample data</b></div>",
    "tx": {
        "cap_meet": "Two people just met. <b>What do we talk about?</b>", "cap_laptop": "First, each person's <b>YouTube watch history</b>",
        "cap_scan": "Scan the <b>QR</b> with a phone to join", "cap_happy": "And the talk <b>keeps going</b>",
        "file": "sample watch history for the demo", "k_upload": "Each person uploads their YouTube history", "k_map": "Interest map", "k_qr": "Join by scanning a QR code",
        "people": "Two people's interest profiles", "peopleTruth": "Real profiles of participants A and B (with consent)", "main": "Talking with the phone between them",
        "tag": "So the talk keeps going, <b>even between people who just met</b>",
        "person": "Participant ${a}", "personSub": "Some of the ${a} interests found in the watch history",
        "pop": "${a} new cards${b ? ` · ${b} from interests` : ''}", "popSmall": "speech → cards ${a} s · ${b}",
    },
}
LANG = os.environ.get("CUE_LANG", "ko")
if LANG == "en":
    CFG.update(EN)
RANGE = [float(x) for x in os.environ["CUE_RANGE"].split(",")] if os.environ.get("CUE_RANGE") else None


def main():
    frames = HERE / ("frames90" if LANG == "ko" else f"frames90_{LANG}"); frames.mkdir(exist_ok=True)
    for f in frames.glob("*.jpg"): f.unlink()
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1920, "height": 1080})
        page.goto(f"http://127.0.0.1:{os.environ.get('CUE_PORT', '8765')}/stage90.html")
        page.evaluate("(c) => setup(c)", CFG)
        page.wait_for_timeout(500)
        total = page.evaluate("timeline()")
        a, z = RANGE or (0, total)
        times = PREVIEW if PREVIEW is not None else [i / FPS for i in range(int(round(a * FPS)), int(z * FPS))]
        for i, t in enumerate(times):
            page.evaluate(f"render({t})")
            name = f"p_{t:06.2f}.jpg" if PREVIEW is not None else f"{i:06d}.jpg"
            page.screenshot(path=str(frames / name), type="jpeg", quality=92)
        b.close()
    print("total", round(total, 1), "s", len(times), "frames")
    if PREVIEW is not None:
        return
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(frames / "%06d.jpg"),
                    "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(OUT)], check=True)
    print("video:", OUT)


if __name__ == "__main__":
    main()
