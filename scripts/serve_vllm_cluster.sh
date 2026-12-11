#!/usr/bin/env bash
# Starts the vLLM server on the research cluster (a Kubernetes pod with the /workspace PVC; the GPU can differ from
# pod to pod). Same server settings as scripts/serve_vllm.sh (the EC2 baseline), plus what this cluster needs:
#
#   - vLLM comes from $VLLM_ENV (default /workspace/vllm-env, on the PVC): vLLM 0.19.1 with PyTorch 2.10 built for
#     CUDA 12.6 and transformers 4.57.6. That is the newest vLLM whose wheels still include V100 (sm_70) kernels, and
#     the CUDA 12.6 PyTorch build is the only one that still does; it also runs on newer GPUs (L4, L40, A100, ...).
#     Newer transformers (5.x) break vLLM 0.19.1's Qwen3-VL image processing at startup.
#   - The weights are copied from the PVC's Hugging Face cache to local disk once per pod, then memory-mapped from
#     there. Memory-mapped loading straight from CephFS took 17 minutes; vLLM's "eager" loading reads whole 5 GB
#     shards into RAM and ran the pod out of memory.
#   - GPUs below compute capability 8.0 (V100) cannot run bf16, so the weights run in fp16 there. That is a deviation
#     from the bf16 baseline; record it. On 8.0+ the dtype is the checkpoint's own (bf16), as in the baseline.
#   - The baseline's FP8 KV cache (e4m3) needs compute capability 8.9+ for the kernels vLLM compiles with Triton; on a
#     V100 it fails at start-up ("type fp8e4nv not supported in this architecture"). Below 8.9 the KV cache therefore
#     defaults to the model dtype (unquantized), another deviation to record. Set KV_CACHE_DTYPE to override.
#   - It listens on 127.0.0.1 only (vLLM's default is every interface, and the server has no authentication).
#   - --mm-processor-cache-gb 2 (default 4) caps the CPU-side cache of preprocessed images, which is kept in two
#     processes, to stay well under the pod's RAM limit. It does not change the model's outputs.
#
# The output goes to $SERVER_LOG (default vllm_server.log in the repo root), which run_baseline.sh copies into the run
# for the model-memory figure. Extra arguments are passed to vLLM. Environment: MODEL, PORT, VLLM_ENV, SERVER_LOG,
# PREPARED_MODEL_DIR (serve an existing local checkpoint), LOCAL_MODEL_DIR, KV_CACHE_DTYPE (default fp8 as in the baseline; auto below compute capability 8.9).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VLLM_ENV="${VLLM_ENV:-/workspace/vllm-env}"
MODEL="${MODEL:-Qwen/Qwen3-VL-8B-Instruct}"
PORT="${PORT:-8000}"
SERVER_LOG="${SERVER_LOG:-$ROOT/vllm_server.log}"
LOCAL_MODEL_DIR="${LOCAL_MODEL_DIR:-/root/models/$(basename "$MODEL")}"
PY="$VLLM_ENV/bin/python"

# 1. The weights on local disk (sequential copy; page cache only, no large allocations).
if [ -n "${PREPARED_MODEL_DIR:-}" ]; then
    LOCAL_MODEL_DIR="$PREPARED_MODEL_DIR"
    if [ ! -f "$LOCAL_MODEL_DIR/config.json" ] || [ ! -f "$LOCAL_MODEL_DIR/model.safetensors.index.json" ]; then
        echo "Incomplete prepared checkpoint: $LOCAL_MODEL_DIR" >&2
        exit 1
    fi
elif [ ! -f "$LOCAL_MODEL_DIR/.copy_complete" ]; then
    SNAPSHOT="$("$PY" -c "
import sys
from huggingface_hub import snapshot_download
try:
    print(snapshot_download(sys.argv[1], local_files_only=True))
except Exception:
    print(snapshot_download(sys.argv[1]))
" "$MODEL")"
    echo "Copying $MODEL from $SNAPSHOT to $LOCAL_MODEL_DIR ..."
    mkdir -p "$LOCAL_MODEL_DIR"
    start=$(date +%s)
    cp -L "$SNAPSHOT"/* "$LOCAL_MODEL_DIR"/
    touch "$LOCAL_MODEL_DIR/.copy_complete"
    echo "Copied in $(( $(date +%s) - start )) s."
fi

# 2. dtype by GPU generation.
CC="$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -1)"
GPU="$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"
if [ "${CC%%.*}" -lt 8 ]; then
    echo "WARNING: $GPU (compute capability $CC) has no bf16; serving fp16 weights. Record this deviation." >&2
    set -- --dtype float16 "$@"
fi
if [ -z "${KV_CACHE_DTYPE:-}" ]; then
    if awk -v cc="$CC" 'BEGIN { exit !(cc >= 8.9) }'; then
        KV_CACHE_DTYPE=fp8
    else
        KV_CACHE_DTYPE=auto
        echo "WARNING: $GPU (compute capability $CC) cannot use the baseline's FP8 (e4m3) KV cache; using an" \
            "unquantized KV cache (the model dtype). Record this deviation." >&2
    fi
fi
echo "GPU: $GPU (compute capability $CC); KV cache: $KV_CACHE_DTYPE; log: $SERVER_LOG"

# 3. The server (baseline flags, see scripts/serve_vllm.sh).
export PATH="$VLLM_ENV/bin:$PATH"
record_weight_experiment() {
    local gpu_id
    gpu_id="$(nvidia-smi --query-gpu=uuid --format=csv,noheader | head -1)"
    "$PY" - "$LOCAL_MODEL_DIR" "$gpu_id" "$GPU" "$KV_CACHE_DTYPE" "$MODEL" "$@" <<'PYMETA'
import json, sys
from importlib.metadata import version
from pathlib import Path

path, gpu_uuid, gpu, kv_dtype, model, *server_args = sys.argv[1:]
folder = Path(path).resolve()
config = json.loads((folder / "config.json").read_text())
report_path = folder / "quantization_report.json"
report = json.loads(report_path.read_text()) if report_path.exists() else {}
record = {"gpu_uuid": gpu_uuid, "gpu": gpu, "kv_cache": kv_dtype, "vllm": version("vllm"),
          "served_model": model, "extra_args": server_args,
          "checkpoint": str(folder), "source": report.get("source_path", str(folder)),
          "format": config.get("quantization_config", {}).get("format", "dense")}
print("WEIGHT_EXPERIMENT " + json.dumps(record))
PYMETA
}

{
    if [ -n "${PREPARED_MODEL_DIR:-}" ]; then record_weight_experiment "$@"; fi
    VLLM_USE_FLASHINFER_SAMPLER=0 vllm serve "$LOCAL_MODEL_DIR" \
        --served-model-name "$MODEL" \
        --max-model-len 6144 \
        --kv-cache-dtype "$KV_CACHE_DTYPE" \
        --gpu-memory-utilization 0.95 \
        --limit-mm-per-prompt '{"image": 4}' \
        --enable-auto-tool-choice \
        --tool-call-parser hermes \
        --mm-processor-cache-gb 2 \
        --host 127.0.0.1 \
        --port "$PORT" \
        "$@"
} 2>&1 | tee "$SERVER_LOG"
