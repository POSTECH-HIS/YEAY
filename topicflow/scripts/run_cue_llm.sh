#!/usr/bin/env bash
# Starts a PRIVATE Ollama instance for the Cue Engine, pinned to one GPU, on loopback only.
# The system Ollama service (127.0.0.1:11434, pinned to GPU 0) is not touched; this instance reads the same model
# files. Measured on this server: qwen2.5:7b-instruct 100% on GPU 2 at ~100 tok/s vs ~18 tok/s on the system
# service (69% CPU because GPU 0 is nearly full). The backend warms the model at startup (CUE_WARMUP) and, with
# CUE_KEEP_ALIVE=-1, keeps it loaded until this instance stops. The very first load after a start can take ~1 min.
#
#   scripts/run_cue_llm.sh            # GPU 2, port 11435 (foreground; Ctrl-C stops it and frees the GPU memory)
#   CUE_GPU=1 CUE_PORT=11436 scripts/run_cue_llm.sh
#
# Then in backend/.env: CUE_OLLAMA_BASE_URL=http://127.0.0.1:11435  (and CUE_KEEP_ALIVE=-1)
set -euo pipefail
GPU="${CUE_GPU:-2}"
PORT="${CUE_PORT:-11435}"
MODELS="${OLLAMA_MODELS:-/usr/share/ollama/.ollama/models}"
MODEL="${CUE_MODEL:-qwen2.5:7b-instruct}"
NEED_MIB=5500  # model (~4.7 GB at num_ctx 4096) + CUDA context

die() { echo "run_cue_llm: $*" >&2; exit 1; }

command -v ollama >/dev/null || die "ollama binary not found in PATH"
if curl -s "http://127.0.0.1:${PORT}/api/tags" >/dev/null 2>&1; then
  die "something is already listening on 127.0.0.1:${PORT} (an instance may already be running: curl 127.0.0.1:${PORT}/api/ps)"
fi
[ -r "${MODELS}/manifests" ] || die "model directory not readable: ${MODELS} (set OLLAMA_MODELS)"
name="${MODEL%%:*}"; tag="${MODEL#*:}"
[ -e "${MODELS}/manifests/registry.ollama.ai/library/${name}/${tag}" ] || die "model ${MODEL} not found in ${MODELS} (ollama pull it with the system service first)"
if command -v nvidia-smi >/dev/null; then
  free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i "${GPU}" 2>/dev/null | tr -d ' ') || die "GPU ${GPU} not found"
  if [ "${free:-0}" -lt "${NEED_MIB}" ]; then
    echo "run_cue_llm: warning: GPU ${GPU} has ${free} MiB free, ~${NEED_MIB} MiB needed; the model may partly run on CPU (slow)" >&2
  fi
fi

echo "Cue LLM: ${MODEL} on GPU ${GPU}, http://127.0.0.1:${PORT}, models from ${MODELS}"
exec env CUDA_VISIBLE_DEVICES="${GPU}" OLLAMA_HOST="127.0.0.1:${PORT}" OLLAMA_MODELS="${MODELS}" \
  OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE=30m ollama serve
