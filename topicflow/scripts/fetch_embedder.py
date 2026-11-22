"""Fetch the sentence-embedding model for meaning links (backend/app/topics/semantic.py) into the local Hugging Face
cache: a pinned revision, only the ONNX weights and the tokenizer (~470 MB). Run once; the server never downloads.

    cd backend && .venv/bin/python ../scripts/fetch_embedder.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from huggingface_hub import snapshot_download  # noqa: E402

from app.topics import semantic  # noqa: E402

path = snapshot_download(semantic.MODEL_REPO, revision=semantic.MODEL_REVISION, allow_patterns=list(semantic.MODEL_FILES))
print(path)
semantic.configure(True)
print("meaning links:", "ready" if semantic.get_embedder() is not None else "off")
