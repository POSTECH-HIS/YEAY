"""Descriptions after the save (2026-11-20): a build saves the profile without its description calls (the most
expensive stage), then asks them and writes one more version. The profile is the same as an inline build in every
field, the descriptions are the same answers (same prompts, same cache), and the saved profile can be used and
answered while they are written."""

import asyncio
import threading
from datetime import date, datetime, timezone

from app.profile.store import ProfileLibrary
from app.profiler import adapter
from app.profiler.adapter import apply_descriptions, build_user_model, event_rows
from app.profiler.filtering import FilterConfig
from app.profiler.pipeline import describe_pending
from app.profiler.schema import LLMDescription
from app.usermodel.jobs import read_job
from app.usermodel.schemas import InterestPatch
from app.usermodel.service import ProfileEngine, UserModelService
from tests.profiler_support import FakeProfilerLLM, takeout_html
from tests.test_profiler_concurrency import ConcurrentFake, _events

NOW = datetime(2026, 11, 20, tzinfo=timezone.utc)
CFG = FilterConfig(start=date(2026, 7, 1), end=date(2026, 10, 31))


class RichFake(ConcurrentFake):
    """Some descriptions say something (kept), others only repeat the name (replaced by the evidence summary)."""

    def _answer(self, user, schema):
        if schema is LLMDescription:
            first = user.split("\n")[0].split(": ", 1)[-1].split(" (")[0]
            if len(first) % 2:
                return LLMDescription(description=f"{first}", rationale="")
            return LLMDescription(description=f"{first} 관련 영상을 주말마다 꾸준히 찾아봤어요",
                                  rationale="세 채널에서 여러 날 반복해서 나와요")
        return super()._answer(user, schema)


class Counting:
    def __init__(self, llm):
        self._llm, self.schemas = llm, []
        self.model_id = llm.model_id

    def infer(self, system, user, schema=None):
        self.schemas.append(schema.__name__)
        return self._llm.infer(system, user, schema=schema)


def test_deferred_descriptions_give_exactly_the_inline_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(adapter, "CHUNK_SIZE", 3)  # the chunked path (describe calls) on a small fixture
    rows = event_rows(_events())
    inline_llm = Counting(RichFake(1))
    inline, inline_ev = build_user_model(rows, [], inline_llm, CFG, tmp_path / "inline", now=NOW)
    assert inline_llm.schemas.count("LLMDescription") >= 8

    pending: dict = {}
    llm = Counting(RichFake(1))
    first, first_ev = build_user_model(rows, [], llm, CFG, tmp_path / "deferred", now=NOW, pending=pending)
    assert "LLMDescription" not in llm.schemas  # nothing written before the save
    assert len(llm.schemas) == len(inline_llm.schemas) - inline_llm.schemas.count("LLMDescription")
    assert len(pending) == inline_llm.schemas.count("LLMDescription")  # one per described interest (incl. roll-up)
    strip = lambda m: [i.model_dump(exclude={"description", "rationale", "quality"}) for i in m.interests]
    assert strip(first) == strip(inline) and first_ev == inline_ev  # same profile: ids, names, categories, evidence
    assert all(i.description for i in first.interests)  # meanwhile: the evidence summary

    texts = describe_pending(llm, pending, tmp_path / "deferred")
    assert llm.schemas.count("LLMDescription") == len(pending)
    done, changed = apply_descriptions(first.interests, pending, texts)
    assert changed == len(pending)
    assert [i.model_dump() for i in done] == [i.model_dump() for i in inline.interests]
    flags = [i.quality["flags"] for i in done]
    assert any("description_echo" in f for f in flags) and any("description_echo" not in f for f in flags)

    # same prompts -> same cache: the inline build's cache answers every deferred description
    again = Counting(RichFake(1))
    assert describe_pending(again, pending, tmp_path / "inline") == texts and again.schemas == []


class SlowDescriptions(FakeProfilerLLM):
    """Description calls wait until the test lets them through."""

    release = threading.Event()
    entered = threading.Event()

    def infer(self, system, user, schema=None):
        if schema is LLMDescription:
            self.entered.set()
            self.release.wait(5)
        return super().infer(system, user, schema=schema)


def test_the_saved_profile_is_usable_while_descriptions_are_written(tmp_path):
    SlowDescriptions.release, SlowDescriptions.entered = threading.Event(), threading.Event()
    lib = ProfileLibrary(tmp_path)
    svc = UserModelService(lib, ProfileEngine(base_url="http://unused", model="fake-8b",
                                              llm_factory=lambda cancel: SlowDescriptions(cancel=cancel)))

    async def go():
        f = tmp_path / "u.html"
        f.write_bytes(takeout_html())
        await svc.import_takeout(f)
        while not SlowDescriptions.entered.is_set():
            await asyncio.sleep(0.01)
        # the profile is saved and in use; the job says what is left
        job = read_job(lib.store(lib.active_id()).dir)
        assert job.status == "running" and [s.key for s in job.stages if s.state == "active"] == ["explain"]
        model = svc.model()
        assert model is not None and model.revision == 1
        kpop = next(i for i in model.interests if i.categories == ["cultural"])
        assert "기록" in kpop.description and kpop.rationale is None  # evidence summary until the answer arrives
        svc.patch_interest(kpop.interest_id, InterestPatch(validation="confirmed"))  # answers are not locked
        SlowDescriptions.release.set()
        await svc.wait()
        return kpop.interest_id

    iid = asyncio.run(go())
    model = svc.model()
    kpop = next(i for i in model.interests if i.interest_id == iid)
    assert kpop.description == "여러 가수를 즐겨 들어요" and kpop.rationale == "같은 문화권 관심사가 여럿이에요"
    assert kpop.validation == "confirmed"  # the answer given meanwhile stays
    assert [v["action"] for v in svc.versions()] == ["describe", "patch", "build"]
    job = read_job(lib.store(lib.active_id()).dir)
    assert job.status == "done" and {s.key: s.state for s in job.stages}["explain"] == "done"


def test_a_failure_while_describing_keeps_the_saved_profile(tmp_path):
    from app.profiler.llm import LLMUnavailable

    class Down(FakeProfilerLLM):
        def infer(self, system, user, schema=None):
            if schema is LLMDescription:
                raise LLMUnavailable("ConnectError")
            return super().infer(system, user, schema=schema)

    lib = ProfileLibrary(tmp_path)
    svc = UserModelService(lib, ProfileEngine(base_url="http://unused", model="fake-8b",
                                              llm_factory=lambda cancel: Down(cancel=cancel)))

    async def go():
        f = tmp_path / "u.html"
        f.write_bytes(takeout_html())
        await svc.import_takeout(f)
        await svc.wait()
    asyncio.run(go())
    assert svc.job.status == "done" and svc.model() is not None
    assert [v["action"] for v in svc.versions()] == ["build"]  # summaries stay as descriptions


def test_cancel_while_describing_keeps_the_saved_profile(tmp_path):
    SlowDescriptions.release, SlowDescriptions.entered = threading.Event(), threading.Event()
    lib = ProfileLibrary(tmp_path)
    svc = UserModelService(lib, ProfileEngine(base_url="http://unused", model="fake-8b",
                                              llm_factory=lambda cancel: SlowDescriptions(cancel=cancel)))

    async def go():
        f = tmp_path / "u.html"
        f.write_bytes(takeout_html())
        await svc.import_takeout(f)
        while not SlowDescriptions.entered.is_set():
            await asyncio.sleep(0.01)
        cancel = asyncio.create_task(svc.cancel_active())
        await asyncio.sleep(0.05)
        SlowDescriptions.release.set()
        await cancel
        await svc.wait()
    asyncio.run(go())
    assert svc.job.status == "cancelled"
    assert [v["action"] for v in svc.versions()] == ["build"] and svc.model().revision == 1
