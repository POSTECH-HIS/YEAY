"""A synthetic YouTube Takeout zip (same HTML structure as Google's export; invented channels and titles) for the demo's
upload step. Nobody's real data."""
import io, random, sys, zipfile
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
CH = [("드라마리뷰룸", ["이번 주 드라마 명장면 모음", "의학드라마 OST 플레이리스트", "주말 드라마 결말 해석"]),
      ("오늘의요리", ["5분 컵라면 응용 레시피", "자취생 간단 야식", "매운 볶음면 꿀조합"]),
      ("야구하이라이트TV", ["오늘 경기 하이라이트", "끝내기 홈런 모음", "직관 브이로그 야구장 먹방"]),
      ("가요무대뒤", ["콘서트 비하인드", "라이브 클립 모음", "티켓팅 성공 후기"])]
cells = []
rnd = random.Random(7); n = 0
for day in range(60):
    for _ in range(rnd.randint(2, 6)):
        ch, titles = rnd.choice(CH); n += 1
        t = datetime(2026, 8, 1, 19, tzinfo=KST) + timedelta(days=day, minutes=rnd.randint(0, 240))
        h = t.hour % 12 or 12
        stamp = f"{t.year}. {t.month}. {t.day}. {'오후' if t.hour >= 12 else '오전'} {h}:{t.minute:02d}:00 KST"
        cells.append('<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp"><div class="mdl-grid">'
                     '<div class="header-cell mdl-cell mdl-cell--12-col"><p class="mdl-typography--title">YouTube<br></p></div>'
                     f'<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1"><a href="https://www.youtube.com/watch?v=d{n:010d}">{rnd.choice(titles)}</a>&nbsp;을(를) 시청했습니다.<br>'
                     f'<a href="https://www.youtube.com/channel/UC{ch.encode().hex()[:22]}">{ch}</a><br>{stamp}<br></div>'
                     '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1 mdl-typography--text-right"></div>'
                     '<div class="content-cell mdl-cell mdl-cell--12-col mdl-typography--caption"><b>제품:</b><br>&emsp;YouTube<br></div></div></div>')
html = ('<html><head><meta charset="utf-8"><title>시청 기록</title></head><body><div class="mdl-grid">' + "".join(cells) + "</div></body></html>")
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as zf:
    zf.writestr("Takeout/YouTube 및 YouTube Music/시청 기록/시청 기록.html", html)
open(sys.argv[1], "wb").write(buf.getvalue()); print(n, "events")
