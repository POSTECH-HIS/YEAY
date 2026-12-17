#!/usr/bin/env bash
# Starts a PRIVATE Ollama instance for the recommendation model, pinned to one GPU, on loopback only.
# The system Ollama service (127.0.0.1:11434, pinned to GPU 0) is not touched; this instance reads the same model
# files. Measured on this server: qwen2.5:7b-instruct 100% on GPU 2 at ~100 tok/s vs ~18 tok/s on the system
# service (69% CPU because GPU 0 is nearly full). The very first load after a start can take ~1 min.
#
#   scripts/run_llm.sh                # GPU 2, port 11435 (foreground; Ctrl-C stops it and frees the GPU memory)
#   LLM_GPU=1 LLM_PORT=11436 scripts/run_llm.sh
#   LLM_MODEL=qwen3:8b LLM_NICE=10 scripts/run_llm.sh   # profile builds: lower CPU priority, so a build whose model
#                                                        # partly runs on the CPU does not starve live recommendations
#   LLM_MODEL=qwen3:8b LLM_GPU=1,2 scripts/run_llm.sh    # profile builds split over two GPUs: 34/37 layers on GPU,
#                                  # 3.6-4.7x faster (docs/TESTING.md §4). Only while no voice stack (STT GPU 1) runs;
#                                  # stop it (Ctrl-C) before a live session: the model would hold GPU 1 for 30 min
#
# Then in backend/.env: OLLAMA_BASE_URL=http://127.0.0.1:11435
set -euo pipefail
GPU="${LLM_GPU:-2}"
PORT="${LLM_PORT:-11435}"
MODELS="${OLLAMA_MODELS:-/usr/share/ollama/.ollama/models}"
MODEL="${LLM_MODEL:-qwen2.5:7b-instruct}"
NICE="${LLM_NICE:-0}"  # 0..19; CPU priority of this instance (the system Ollama / recommender keeps its own)
PARALLEL="${LLM_PARALLEL:-1}"  # requests decoded together (profile builds: PROFILE_LLM_CONCURRENCY uses it)
# MiB per GPU that Ollama leaves free when it places layers (OLLAMA_GPU_OVERHEAD): headroom for the live voice stack
# on a shared GPU (faster-whisper allocates working memory per decode, the diarization worker per chunk)
RESERVE="${LLM_RESERVE_MIB:-0}"
# flash attention + 8-bit KV cache: about half the KV memory and smaller compute buffers, so more layers fit in the
# same free VRAM (KV_CACHE_TYPE needs flash attention). Off by default; see docs/TESTING.md for the measured effect.
FLASH="${LLM_FLASH:-0}"
KV="${LLM_KV:-f16}"
NEED_MIB=6000  # model at num_ctx 8192 (the recommender's context) + CUDA context

die() { echo "run_llm: $*" >&2; exit 1; }

command -v ollama >/dev/null || die "ollama binary not found in PATH"
if curl -s "http://127.0.0.1:${PORT}/api/tags" >/dev/null 2>&1; then
  die "something is already listening on 127.0.0.1:${PORT} (an instance may already be running: curl 127.0.0.1:${PORT}/api/ps)"
fi
[ -r "${MODELS}/manifests" ] || die "model directory not readable: ${MODELS} (set OLLAMA_MODELS)"
name="${MODEL%%:*}"; tag="${MODEL#*:}"
[ -e "${MODELS}/manifests/registry.ollama.ai/library/${name}/${tag}" ] || die "model ${MODEL} not found in ${MODELS} (ollama pull it with the system service first)"
if command -v nvidia-smi >/dev/null; then
  # LLM_GPU may be a list ("1,2"): the model is split across them, so their free memory adds up
  free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i "${GPU}" 2>/dev/null | awk '{s+=$1} END {print s+0}') || die "GPU ${GPU} not found"
  if [ "${free:-0}" -lt "${NEED_MIB}" ]; then
    echo "run_llm: warning: GPU ${GPU} has ${free} MiB free, ~${NEED_MIB} MiB needed; the model may partly run on CPU (slow)" >&2
  fi
fi

echo "Private LLM: ${MODEL} on GPU ${GPU}, http://127.0.0.1:${PORT}, nice ${NICE}, parallel ${PARALLEL}, reserve ${RESERVE} MiB/GPU, models from ${MODELS}"
case "${NICE}" in ''|*[!0-9]*) die "LLM_NICE must be 0..19";; esac
case "${PARALLEL}" in [1-4]) ;; *) die "LLM_PARALLEL must be 1..4";; esac
case "${KV}" in f16|q8_0|q4_0) ;; *) die "LLM_KV must be f16, q8_0 or q4_0";; esac
case "${RESERVE}" in ''|*[!0-9]*) die "LLM_RESERVE_MIB must be a number of MiB";; esac
exec nice -n "${NICE}" env CUDA_VISIBLE_DEVICES="${GPU}" OLLAMA_HOST="127.0.0.1:${PORT}" OLLAMA_MODELS="${MODELS}" \
  OLLAMA_NUM_PARALLEL="${PARALLEL}" OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE=30m \
  OLLAMA_GPU_OVERHEAD=$((RESERVE * 1024 * 1024)) OLLAMA_FLASH_ATTENTION="${FLASH}" OLLAMA_KV_CACHE_TYPE="${KV}" ollama serve
