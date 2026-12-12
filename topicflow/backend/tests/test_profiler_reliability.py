"""Long-running analysis: answers that do not fit are split instead of failing the build, the job is persisted and
survives a reload / restart truthfully, a live conversation pauses the build between calls, cancel and failure keep
the last completed profile, duplicate starts are refused, and the job file never holds names."""

import asyncio
import json
import re
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.main import create_app
from app.profile.service import ProfileService
from app.profile.store import ProfileLibrary
from app.profiler.llm import LLMUnavailable, OutputCapped
from app.profiler.schema import LLMCandidate, LLMCandidateList, LLMInterestList
from app.usermodel.jobs import JOB_FILE, read_job
from app.usermodel.service import Busy, ProfileEngine, UserModelService
from tests.conftest import make_settings
from tests.profiler_support import MUSIC_ARTISTS, FakeProfilerLLM, takeout_html

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class CappedMusicLLM(FakeProfilerLLM):
    """The whole music list never fits (like real sample 2's 25-interest answer at the token cap); its halves do."""

    def infer(self, system, user, schema=LLMInterestList):
        if schema is LLMInterestList and "YouTube Music" in system:
            self.calls.append("capped")
            raise OutputCapped("cap")
        if schema is LLMCandidateList and "YouTube Music" in system:
            self.calls.append(schema.__name__)
            ids = re.findall(r"(?m)^(a\d+) \|", user)
            return LLMCandidateList(interests=[LLMCandidate(name=f"가수{n}", category="음악", evidence_ids=[i])
                                               for n, i in enumerate(ids)])
        return super().infer(system, user, schema)


def service(tmp_path, llm_cls=FakeProfilerLLM, **fake):
    lib = ProfileLibrary(tmp_path)
    made = []

    def factory(cancel):
        made.append(llm_cls(cancel=cancel, **fake))
        return made[-1]
    return UserModelService(lib, ProfileEngine(base_url="http://unused", model="fake-8b", llm_factory=factory)), lib, made


async def upload(svc, tmp_path, html=None):
    f = tmp_path / "u.html"
    f.write_bytes(html or takeout_html())
    await svc.import_takeout(f)


def test_a_whole_list_that_does_not_fit_is_split_not_failed(tmp_path):
    svc, lib, made = service(tmp_path, llm_cls=CappedMusicLLM)

    async def go():
        await upload(svc, tmp_path)
        await svc.wait()
    asyncio.run(go())
    assert svc.job.status == "done", svc.job
    model = svc.model()
    assert model.build.split_calls >= 1 and "capped" in made[0].calls and "LLMCandidateList" in made[0].calls
    music = [i for i in model.interests if i.source == "youtube_music"]
    assert music, "the music track still produced interests through the chunked path"
    assert len(MUSIC_ARTISTS) >= 2


def test_job_is_persisted_with_real_stages_and_no_names(tmp_path):
    svc, lib, _ = service(tmp_path)

    async def go():
        await upload(svc, tmp_path)
        await svc.wait()
    asyncio.run(go())
    slot = lib.active_id()
    job = read_job(lib.store(slot).dir)
    assert job.status == "done" and job.finished_at and job.model_calls > 0
    states = {s.key: s.state for s in job.stages}
    assert states["prepare"] == "done" and states["save"] == "done" and states["music"] == "done"
    assert all(s.state in ("done", "skipped") for s in job.stages)
    text = (lib.store(slot).dir / JOB_FILE).read_text(encoding="utf-8")
    for i in svc.model().interests:
        assert i.canonical_name not in text
    assert oct((lib.store(slot).dir / JOB_FILE).stat().st_mode & 0o777) == "0o600"
    # another process (a restarted server, another browser) reads the same outcome
    again = UserModelService(lib, None)
    assert again.state()["job"]["status"] == "done"


def test_a_job_running_when_the_server_stopped_reads_as_interrupted(tmp_path):
    gate = threading.Event()
    svc, lib, _ = service(tmp_path, gate=gate)

    async def go():
        await upload(svc, tmp_path)
        await asyncio.sleep(0.1)
        assert read_job(lib.store(lib.active_id()).dir).status == "running"
        threading.Timer(0.2, gate.set).start()  # lets the orphaned worker thread end quickly after the loop stops
    asyncio.run(go())  # the loop ends with the build task cancelled mid-way: like a server that was stopped
    restarted = UserModelService(lib, None)
    job = restarted.state()["job"]
    assert job["status"] == "interrupted" and job["error_code"] == "interrupted" and job["finished_at"]
    assert "running" not in {s["state"] for s in job["stages"]} and "active" not in {s["state"] for s in job["stages"]}


def test_a_live_conversation_pauses_the_build_between_calls_and_it_resumes(tmp_path):
    svc, lib, made = service(tmp_path)
    live = threading.Event()
    svc.live_conversation = live.is_set

    async def go():
        await upload(svc, tmp_path)
        live.set()  # a microphone starts streaming right after the build started
        for _ in range(100):
            await asyncio.sleep(0.05)
            if svc.job.waiting == "live_conversation":
                break
        assert svc.job.status == "running" and svc.job.waiting == "live_conversation"
        calls = len(made[0].calls)
        await asyncio.sleep(1.2)
        assert len(made[0].calls) == calls  # no model call while the conversation records
        live.clear()
        await svc.wait()
    asyncio.run(go())
    assert svc.job.status == "done" and svc.job.waiting is None


def test_cancel_and_failure_keep_the_last_profile_and_say_why(tmp_path):
    svc, lib, _ = service(tmp_path)

    async def first():
        await upload(svc, tmp_path)
        await svc.wait()
    asyncio.run(first())
    before = svc.model().model_dump()
    revisions = len(svc.versions())

    gate = threading.Event()
    svc.engine.llm_factory = lambda cancel: FakeProfilerLLM(cancel=cancel, gate=gate)
    svc._drop_cache(lib.active_id())  # so the rebuild really asks the (gated) model

    async def cancel():
        svc.rebuild()
        with pytest.raises(Busy):  # a second start while one runs is refused
            svc.rebuild()
        while svc.job.model_calls == 0:  # cancel while a model call is in flight
            await asyncio.sleep(0.01)
        task = asyncio.create_task(svc.cancel_active())
        await asyncio.sleep(0.05)
        assert svc.job.status == "cancelling"  # shown at once, while the call in flight returns
        gate.set()
        await task
    asyncio.run(cancel())
    assert svc.job.status == "cancelled" and svc.model().model_dump() == before and len(svc.versions()) == revisions

    svc.engine.llm_factory = lambda cancel: FakeProfilerLLM(cancel=cancel, fail=True)
    svc._drop_cache(lib.active_id())

    async def fail():
        svc.rebuild()
        await svc.wait()
    asyncio.run(fail())
    job = svc.state()["job"]
    assert job["status"] == "error" and job["error_code"] == "llm_unavailable" and "Ollama" in job["error"]
    assert svc.model().model_dump() == before


def test_job_endpoint_is_small_and_operator_only(tmp_path):
    settings = make_settings(profile_dir=tmp_path, access_token=TOKEN)
    lib = ProfileLibrary(tmp_path)
    um = UserModelService(lib, ProfileEngine(base_url="http://unused", model="fake-8b",
                                             llm_factory=lambda c: FakeProfilerLLM(cancel=c)))
    app = create_app(settings, ConversationService(SessionStore(5, 600), settings), None,
                     profiles=ProfileService(lib, enabled=True), usermodel=um)
    client = TestClient(app)
    assert client.get("/api/usermodel/job").status_code == 401
    r = client.get("/api/usermodel/job", headers=AUTH).json()
    assert r["job"]["status"] == "idle" and r["building_slot"] is None and "model" not in r
    assert set(json.dumps(r)) and LLMUnavailable  # imported names used


def test_two_instances_on_one_model_server_take_turns(tmp_path):
    """The user's instance and a test server share an Ollama endpoint: the second build waits (shown as queued) until
    the first one ends, instead of both running at half speed."""
    gate = threading.Event()
    a, lib_a, _ = service(tmp_path / "a", gate=gate)
    b, lib_b, made_b = service(tmp_path / "b")

    async def go():
        await upload(a, tmp_path / "a")
        while a.job.model_calls == 0:  # A holds the model server (its first call is in flight)
            await asyncio.sleep(0.01)
        await upload(b, tmp_path / "b")
        for _ in range(100):
            await asyncio.sleep(0.05)
            if b.job.waiting == "model_busy":
                break
        assert b.job.status == "running" and b.job.waiting == "model_busy" and made_b[0].calls == []
        gate.set()
        await a.wait()
        await b.wait()
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    asyncio.run(go())
    assert a.job.status == "done" and b.job.status == "done" and made_b[0].calls


class YieldingLLM(FakeProfilerLLM):
    """Like the streamed Ollama client: a call in flight checks yield_to() between tokens and is dropped when it says
    so; unload() is recorded."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.yield_to = None
        self.unloads = 0
        self.dropped = 0

    def unload(self):
        self.unloads += 1

    def infer(self, system, user, schema=LLMInterestList):
        from app.profiler.llm import Preempted
        for _ in range(20):  # ~0.2 s of "tokens"
            if self.yield_to is not None and self.yield_to():
                self.dropped += 1
                raise Preempted()
            time.sleep(0.01)
        return super().infer(system, user, schema)


def test_a_recording_drops_the_call_in_flight_frees_the_model_and_asks_again_after(tmp_path):
    svc, lib, made = service(tmp_path, llm_cls=YieldingLLM)
    live = threading.Event()
    svc.live_conversation = live.is_set

    async def go():
        await upload(svc, tmp_path)
        while svc.job.model_calls == 0:
            await asyncio.sleep(0.005)
        live.set()  # the microphone starts while a call is generating
        for _ in range(100):
            await asyncio.sleep(0.02)
            if svc.job.waiting == "live_conversation":
                break
        llm = made[0]
        assert llm.dropped >= 1 and llm.unloads == 1  # dropped mid-answer, model memory released once
        await asyncio.sleep(0.3)
        assert llm.unloads == 1  # not unloaded again while waiting
        live.clear()
        await svc.wait()
    asyncio.run(go())
    assert svc.job.status == "done" and svc.model().interests  # the dropped call was asked again


def test_claude_answers_cut_at_the_cap_fail_the_build_cleanly_and_keep_the_last_profile(tmp_path):
    from app.profiler.claude_llm import ClaudeInterestLLM
    from tests.test_profile_claude import client, reply

    svc, lib, _ = service(tmp_path)

    async def build():
        await upload(svc, tmp_path)
        await svc.wait()
    asyncio.run(build())
    before = svc.model().model_dump()
    revisions = len(svc.versions())

    class Capped:  # every answer stops at max_tokens (a cap too small for any answer)
        def __init__(self):
            self.messages = self
            self.calls = []

        def create(self, **kw):
            self.calls.append(kw["max_tokens"])
            return reply({"interests": []}, stop="max_tokens")

    sdk = Capped()
    svc.engine.llm_factory = lambda cancel: ClaudeInterestLLM(sdk, "claude-haiku-5-5", max_tokens=1024, cancel=cancel)
    svc._drop_cache(lib.active_id())

    async def rebuild():
        svc.rebuild()
        await svc.wait()
    asyncio.run(rebuild())
    job = svc.state()["job"]
    assert job["status"] == "error" and job["error_code"] == "output_capped"
    assert sdk.calls and set(sdk.calls) == {1024}  # the configured cap is what Claude was asked for
    assert svc.model().model_dump() == before and len(svc.versions()) == revisions  # nothing partial stored
