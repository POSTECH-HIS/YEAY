"""Interest profiler: YouTube Takeout watch history (+ account-connection records) -> interests with real evidence.

Ported from the teammate branch `feat/interest-profiler` (e3bbdc2, `profiler/src/yeay_profiler`), which is the one
interest-inference implementation of the project since 2026-11-18 (docs/ARCHITECTURE.md §8). Unchanged apart from
import paths: models, takeout (parser), filtering, aggregate, consolidate, quality, identity, culture. Changed on
purpose: llm (local Ollama only, httpx, cancellable), pipeline (per-slot private cache, account records), inputs and
prompts (account-record sections, used only when present), schema (evidence kinds of account records). New: upload
(Takeout file -> events of the analysis period; the file is not kept) and adapter (-> usermodel.schemas.UserModel, the
contract the recommender reads). Not ported (replaced by the app): Streamlit UI, Universe HTML, review/export files,
job/worker processes, hosted LLM providers.
"""
