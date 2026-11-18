"""YEAY interest profiler UI: upload -> analysis -> review -> export, per participant.

    .venv/bin/streamlit run app.py

Flow for one participant (ID like P01, chosen by the researcher in the sidebar):
1. upload a Takeout .zip (or the watch-history .html); only the history file is kept
2. parse + filter summary (seconds): record counts, study-period coverage
3. analysis in a background process (local model: ~15-20 min), progress shown here
4. Keep / Hide / Not me review, then Keep-only JSON export
All files live under data/participants/<ID>/ (gitignored).
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from yeay_profiler.export import build_profile, write_profile
from yeay_profiler.filtering import STUDY_END, STUDY_START
from yeay_profiler.inference.schema import TOP_CATEGORIES, TOP_CATEGORY_KO, Interest
from yeay_profiler.jobs import cancel_job, progress_fraction, read_status, running_job, start_job
from yeay_profiler.participants import (
    Participant, UploadError, list_participants, save_upload, summarize, valid_pid,
)
from yeay_profiler.review import DECISION_LABELS, ReviewState
from yeay_profiler.universe import universe_html

CONF_LABEL = {"high": "확신 높음", "medium": "확신 보통", "low": "확신 낮음"}
OPTIONS = list(DECISION_LABELS)
NEW = "＋ 새 참여자"

st.set_page_config(page_title="YEAY 관심사 검토", page_icon="🎬", layout="centered")


# ---------- participant selection ----------

def select_participant() -> Participant | None:
    with st.sidebar:
        st.header("참여자")
        existing = list_participants()
        options = existing + [NEW]
        # after a refresh (new session), land on the participant whose analysis is running
        current = st.session_state.get("pid") or running_job()
        choice = st.selectbox("참여자 ID", options,
                              index=options.index(current) if current in options else len(options) - 1)
        if choice != NEW:
            st.session_state.pid = choice
            return Participant(choice)
        new_id = st.text_input("새 참여자 ID", placeholder="예: P01",
                               help="이름 대신 영문·숫자 코드를 써 주세요. 폴더 이름과 내보내기 파일에 들어갑니다.")
        if st.button("만들기", disabled=not new_id):
            if not valid_pid(new_id):
                st.error("영문, 숫자, -, _ 만 쓸 수 있어요 (32자 이내).")
            elif new_id in existing:
                st.error("이미 있는 ID예요. 위 목록에서 고르세요.")
            else:
                Participant(new_id).dir.mkdir(parents=True, exist_ok=True)
                st.session_state.pid = new_id
                st.rerun()
    return None


# ---------- 1-2. upload + summary ----------

COVERAGE_KO = [
    (re.compile(r"history starts (\S+), after study start"), "기록이 {}부터 시작해요. 연구 기간 앞부분이 비어 있을 수 있어요."),
    (re.compile(r"history ends (\S+), before study end"), "기록이 {}에 끝나요. 연구 기간 뒷부분이 비어 있을 수 있어요."),
    (re.compile(r"no events in file"), "읽은 기록이 없어요."),
]


def coverage_ko(msg: str) -> str:
    for pat, ko in COVERAGE_KO:
        m = pat.search(msg)
        if m:
            return ko.format(*m.groups())
    return msg


GUIDE = Path(__file__).parent / "docs" / "takeout_guide.md"


def takeout_guide(expanded: bool) -> None:
    with st.expander("📦 YouTube 시청 기록 받는 방법 (Google 테이크아웃)", expanded=expanded):
        st.markdown(GUIDE.read_text(encoding="utf-8"))


def upload_view(p: Participant) -> None:
    st.subheader("1. 시청 기록 올리기")
    st.caption("Google Takeout에서 받은 zip 파일을 그대로 올리거나, 그 안의 `시청 기록.html` 파일을 올려 주세요.")
    takeout_guide(expanded=True)
    f = st.file_uploader("Takeout 파일", type=["zip", "html"], label_visibility="collapsed")
    if f is not None and st.session_state.get(f"uploaded_{p.pid}") != f.file_id:
        try:
            with st.spinner("시청 기록을 읽는 중..."):
                save_upload(p, f.name, f)
                summarize(p)
            st.session_state[f"uploaded_{p.pid}"] = f.file_id
            st.rerun()
        except UploadError as exc:
            p.summary_path.unlink(missing_ok=True)
            st.error(str(exc))


def summary_view(p: Participant, summary: dict, status: dict | None) -> None:
    st.subheader("2. 기록 확인")
    music = summary["kept_by_product"].get("youtube_music", 0)
    video = summary["kept_by_product"].get("youtube", 0)
    c1, c2, c3 = st.columns(3)
    c1.metric("연구 기간 기록", f"{summary['kept']:,}")
    c2.metric("YouTube 영상", f"{video:,}")
    c3.metric("YouTube Music", f"{music:,}")
    first, last = (s[:10] if s else "-" for s in (summary["earliest"], summary["latest"]))
    st.caption(f"연구 기간 {summary['period'][0]} ~ {summary['period'][1]} · 파일 전체 기록 {first} ~ {last} "
               f"({summary['parsed']:,}건)")
    for w in summary["coverage_warnings"]:
        st.warning(coverage_ko(w))

    if status and status.get("state") == "failed":
        st.error(f"분석에 실패했어요: {status.get('error')}")
    elif status and status.get("state") == "cancelled":
        st.info("분석을 취소했어요.")

    if summary["kept"] == 0:
        st.error("연구 기간 안의 시청 기록이 없어서 분석할 수 없어요. Takeout을 다시 받아 주세요.")
        return
    other = running_job()
    if other and other != p.pid:
        st.info(f"참여자 {other}의 분석이 진행 중이에요. 한 번에 한 명씩 분석합니다.")
    if st.button("관심사 분석 시작", type="primary", disabled=bool(other), use_container_width=True,
                 help="로컬 모델로 약 15~20분 걸려요. 창을 닫아도 분석은 계속됩니다."):
        try:
            start_job(p)
            st.rerun()
        except RuntimeError as exc:
            st.error(str(exc))
    with st.expander("다른 파일 올리기"):
        upload_view(p)


# ---------- 3. progress ----------

def stage_ko(msg: str | None) -> str:
    if not msg:
        return "준비 중"
    track = "음악" if msg.startswith("youtube_music") else "영상"
    m = re.search(r"(\d+/\d+)", msg)
    n = f" ({m.group(1)})" if m else ""
    if ": part" in msg:
        return f"{track} 기록에서 관심사 후보 찾는 중{n}"
    if "candidates ->" in msg:
        return f"{track} 관심사 후보 정리 중"
    if msg.startswith("culture: tagging"):
        return f"문화권·장르 분류 중{n}"
    if msg.startswith("culture: describing"):
        return "문화·장르 취향 정리 중"
    if "describing" in msg:
        return f"{track} 관심사 설명 쓰는 중{n}"
    return msg


def elapsed(status: dict) -> str:
    try:
        secs = (datetime.now(timezone.utc) - datetime.fromisoformat(status["started"])).total_seconds()
    except (KeyError, ValueError):
        return ""
    return f"{int(secs // 60)}분 {int(secs % 60)}초 경과"


@st.fragment(run_every=3)
def progress_view(p: Participant) -> None:
    status = read_status(p) or {}
    if status.get("state") != "running":
        st.rerun()  # finished / failed: redraw the whole page
    st.subheader("3. 관심사 분석 중")
    msg = status.get("message")
    frac = progress_fraction(msg)
    st.progress(frac if frac is not None else 0.0, text=stage_ko(msg))
    st.caption(f"{elapsed(status)} · 보통 15~20분 걸려요. 이 창을 닫거나 새로고침해도 분석은 계속됩니다.")


def running_view(p: Participant) -> None:
    progress_view(p)
    if st.button("분석 취소"):
        cancel_job(p)
        st.rerun()


# ---------- 4. review + export ----------

@st.cache_data
def load_interests(path: str, mtime: float) -> list[Interest]:
    return [Interest.model_validate(d) for d in json.loads(Path(path).read_text(encoding="utf-8"))]


def get_review(p: Participant) -> ReviewState:
    key = f"review_{p.pid}"
    if key not in st.session_state:
        st.session_state[key] = ReviewState.load(p.review_path)
    return st.session_state[key]


def on_decide(p: Participant, interest_id: str) -> None:
    review = get_review(p)
    if review.set(interest_id, st.session_state[f"dec_{p.pid}_{interest_id}"]):
        review.save(p.review_path)


SOURCE_KO = {"youtube": "YouTube", "youtube_music": "YouTube Music", "mixed": "YouTube · Music"}


def render_interest(p: Participant, i: Interest, review: ReviewState, names: dict[str, str]) -> None:
    with st.container(border=True):
        head, badge = st.columns([4, 1])
        tags = " · ".join(t for t in (i.sub_category, i.culture if i.culture != i.sub_category else None,
                                      SOURCE_KO.get(i.source)) if t)
        aka = f"  \n:gray[다른 표기: {', '.join(i.aliases)}]" if i.aliases else ""
        head.markdown(f"**{i.name}**  \n:gray[{tags}]{aka}")
        badge.caption(CONF_LABEL[i.confidence])
        if i.description:
            st.write(i.description)
        if i.member_ids:
            st.caption("포함된 관심사: " + ", ".join(names[m] for m in i.member_ids if m in names))
        with st.expander(f"왜 이렇게 추론했나요? (근거 {len(i.evidence)}개)"):
            if i.rationale:
                st.write(i.rationale)
            for e in i.evidence:
                label = f"[{e.label}]({e.url})" if e.url else e.label
                detail = f"  \n:gray[{e.detail}]" if e.detail else ""
                st.markdown(f"- {label} · {e.active_days}일 {'청취' if e.kind == 'artist' else '시청'}{detail}")
        key = f"dec_{p.pid}_{i.id}"  # per participant: interest ids (y1, m1...) repeat across participants
        if key not in st.session_state:
            st.session_state[key] = review.decisions.get(i.id)
        st.segmented_control(
            "판정", OPTIONS, format_func=DECISION_LABELS.get, key=key,
            on_change=on_decide, args=(p, i.id), label_visibility="collapsed",
        )


def make_profile(p: Participant, interests: list[Interest], review: ReviewState, status: dict | None) -> dict:
    profile = build_profile(interests, review, (STUDY_START, STUDY_END), model=(status or {}).get("model"))
    return {"participant_id": p.pid, **profile}


def view_key(p: Participant) -> str:
    return f"view_{p.pid}"


VIEWS = {"universe": "🌌 My Interest Universe", "review": "검토", "profile": "내 프로필"}


def go(p: Participant, view: str) -> None:
    st.session_state[view_key(p)] = view


def universe_view(p: Participant, interests: list[Interest], review: ReviewState) -> None:
    # animate the reveal once per session; afterwards draw it settled (다시 보기 replays)
    seen = f"universe_seen_{p.pid}"
    components.html(universe_html(interests, review.decisions, animate=not st.session_state.get(seen)),
                    height=640)
    st.session_state[seen] = True
    st.caption("시청 기록에서 찾은 관심사들이에요. 큰 별일수록 여러 날에 걸쳐 자주 본 관심사예요. "
               "다음 단계에서 하나씩 맞는지 확인해 주세요.")
    st.button("관심사 검토 시작하기 →", type="primary", use_container_width=True,
              on_click=go, args=(p, "review"))


def review_view(p: Participant, status: dict | None) -> None:
    interests = load_interests(str(p.interests_path), p.interests_path.stat().st_mtime)
    review = get_review(p)
    counts = review.counts([i.id for i in interests])
    profile = make_profile(p, interests, review, status)

    key = view_key(p)
    if key not in st.session_state:  # first visit: reveal the universe before any review
        st.session_state[key] = "universe" if not review.decisions else "review"
    st.segmented_control("화면", list(VIEWS), format_func=VIEWS.get, key=key, label_visibility="collapsed")
    view = st.session_state[key] or "review"
    if view == "universe":
        universe_view(p, interests, review)
    elif view == "profile":
        profile_view(p, profile, counts)
    else:
        decide_view(p, interests, review, counts)

    with st.sidebar:
        st.header("내 프로필")
        st.caption("Keep으로 고른 관심사만 프로필에 들어갑니다. Hide · Not me 항목은 이름도 포함되지 않습니다.")
        with st.expander("JSON 미리보기 (연구자용)"):
            st.json(profile, expanded=False)
        researcher_tools(p)


def decide_view(p: Participant, interests: list[Interest], review: ReviewState, counts: dict) -> None:
    st.info(
        "각 관심사를 확인하고 하나를 골라주세요.\n\n"
        "- **Keep**: 맞아요. 대화 주제로 써도 돼요\n"
        "- **Hide**: 맞지만 대화 주제로 쓰고 싶지 않아요\n"
        "- **Not me**: 제 관심사가 아니에요 (잘못된 추론)"
    )
    decided = len(interests) - counts["undecided"]
    st.progress(decided / max(len(interests), 1),
                text=f"{decided}/{len(interests)}개 검토 · Keep {counts['keep']} · Hide {counts['hide']} · Not me {counts['not_me']}")
    only_undecided = st.toggle("아직 검토하지 않은 것만 보기")

    shown = [i for i in interests if not only_undecided or i.id not in review.decisions]
    names = {i.id: i.name for i in interests}
    by_top: dict[str, list[Interest]] = defaultdict(list)
    for i in shown:
        by_top[i.category].append(i)
    tabs = st.tabs([f"{TOP_CATEGORY_KO[c]} ({len(by_top[c])})" for c in TOP_CATEGORIES])
    for tab, top in zip(tabs, TOP_CATEGORIES):
        with tab:
            st.caption(top)
            for i in sorted(by_top[top], key=lambda x: (-x.support_days, x.name)):
                render_interest(p, i, review, names)
            if not by_top[top]:
                st.caption("표시할 관심사가 없습니다.")

    st.divider()
    label = "검토 완료 · 내 프로필 보기" if not counts["undecided"] else f"내 프로필 보기 (남은 관심사 {counts['undecided']}개)"
    st.button(label, type="primary", use_container_width=True, on_click=go, args=(p, "profile"))


def profile_view(p: Participant, profile: dict, counts: dict) -> None:
    """What will be handed to the conversation-topic module, in readable form.
    Rendered from the export dict itself, so the screen and the saved file can't differ."""
    st.header("내 관심사 프로필")
    items = profile["interests"]
    st.caption("대화 상대에게 추천할 주제로 쓰일 관심사예요. 아래 내용만 저장되고 전달됩니다.")
    if counts["undecided"]:
        st.warning(f"아직 검토하지 않은 관심사가 {counts['undecided']}개 있어요. 검토하지 않은 관심사는 프로필에 들어가지 않아요.")
    left_out = counts["hide"] + counts["not_me"]
    if left_out:
        st.caption(f"Hide · Not me로 고른 {left_out}개는 프로필에 들어가지 않아요.")

    if not items:
        st.info("아직 Keep으로 고른 관심사가 없어요. 검토 화면에서 대화 주제로 써도 되는 관심사를 Keep으로 골라 주세요.")
    by_top: dict[str, list[dict]] = defaultdict(list)
    for it in items:
        by_top[it["category"]].append(it)
    for top in TOP_CATEGORIES:
        if not by_top[top]:
            continue
        st.subheader(f"{TOP_CATEGORY_KO[top]} ({len(by_top[top])})")
        st.caption(top)
        for it in by_top[top]:
            with st.container(border=True):
                tags = " · ".join(t for t in (it["sub_category"],
                                              it["culture"] if it["culture"] != it["sub_category"] else None) if t)
                aka = f" · {', '.join(it['aliases'])}" if it.get("aliases") else ""
                st.markdown(f"**{it['name']}**{aka}  \n:gray[{tags}]")
                if it["description"]:
                    st.write(it["description"])
                if it["includes"]:
                    st.caption("함께 고른 관심사: " + ", ".join(it["includes"]))

    st.divider()
    back, save = st.columns(2)
    back.button("← 검토로 돌아가기", use_container_width=True, on_click=go, args=(p, "review"))
    disabled = not items
    if save.button("이 프로필 저장", type="primary", disabled=disabled, use_container_width=True):
        write_profile(profile, p.export_path)
        st.success("저장했어요.")
        st.caption(f"저장 위치: {p.export_path}")
    payload = json.dumps(profile, ensure_ascii=False, indent=2)
    if st.download_button("JSON 파일로 받기", payload, file_name=f"interest_profile_{p.pid}.json",
                          mime="application/json", disabled=disabled, use_container_width=True):
        write_profile(profile, p.export_path)


def researcher_tools(p: Participant) -> None:
    with st.expander("연구자 도구"):
        if p.raw.exists():
            st.caption("분석이 끝났으면 원본 시청 기록을 지울 수 있어요. 추론 결과와 검토 기록은 남습니다. "
                       "지우면 다시 분석하려면 파일을 다시 올려야 해요.")
            sure = st.checkbox("원본 시청 기록을 지울게요")
            if st.button("원본 삭제", disabled=not sure):
                p.delete_raw()
                st.rerun()
            if st.button("다시 분석", help="새 결과는 관심사 구성이 달라지므로 지금 검토 기록은 백업하고 새로 시작해요."):
                try:
                    start_job(p)
                    if p.review_path.exists():  # decisions refer to the old result's interest ids
                        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                        p.review_path.rename(p.review_path.with_name(f"review.before-{stamp}.json"))
                    st.session_state.pop(f"review_{p.pid}", None)
                    for k in [k for k in st.session_state if k.startswith(f"dec_{p.pid}_")]:
                        del st.session_state[k]
                    st.rerun()
                except RuntimeError as exc:
                    st.error(str(exc))
        else:
            st.caption("원본 시청 기록은 삭제된 상태예요.")


# ---------- routing ----------

def main() -> None:
    st.title("내 관심사 검토")
    st.caption(f"{STUDY_START} ~ {STUDY_END} YouTube 시청 기록을 바탕으로 관심사를 추론합니다.")
    p = select_participant()
    if p is None:
        st.info("왼쪽에서 참여자를 고르거나 새 참여자 ID를 만들어 주세요.")
        takeout_guide(expanded=False)
        return
    st.caption(f"참여자 **{p.pid}**")

    status = read_status(p)
    state = (status or {}).get("state")
    if state == "running":
        running_view(p)
    elif p.interests_path.exists():
        review_view(p, status)
    elif (summary := p.summary()) is not None and p.raw.exists():
        summary_view(p, summary, status)
    else:
        upload_view(p)


main()
