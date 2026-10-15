#!/usr/bin/env bash
# Starts a PRIVATE Ollama instance for the Cue Engine, pinned to one GPU, on loopback only.
# The system Ollama service (127.0.0.1:11434, pinned to GPU 0) is not touched; this instance reads the same model
# files. Measured on this server: qwen2.5:7b-instruct 100% on GPU 2 at ~100 tok/s vs ~18 tok/s on the system
# service (69% CPU because GPU 0 is nearly full). The first request after start takes ~1 min (load + CUDA warm-up).
#
#   scripts/run_cue_llm.sh            # GPU 2, port 11435 (foreground; Ctrl-C stops it)
#   CUE_GPU=1 CUE_PORT=11436 scripts/run_cue_llm.sh
#
# Then in backend/.env: CUE_OLLAMA_BASE_URL=http://127.0.0.1:11435
# Needs ~5 GB free on the GPU (check nvidia-smi; diarization on the same GPU needs ~1.3 GB more).
set -euo pipefail
GPU="${CUE_GPU:-2}"
PORT="${CUE_PORT:-11435}"
MODELS="${OLLAMA_MODELS:-/usr/share/ollama/.ollama/models}"
if curl -s "http://127.0.0.1:${PORT}/api/tags" >/dev/null 2>&1; then
  echo "something is already listening on 127.0.0.1:${PORT}" >&2
  exit 1
fi
echo "Cue LLM: GPU ${GPU}, http://127.0.0.1:${PORT}, models from ${MODELS}"
exec env CUDA_VISIBLE_DEVICES="${GPU}" OLLAMA_HOST="127.0.0.1:${PORT}" OLLAMA_MODELS="${MODELS}" \
  OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE=30m ollama serve
