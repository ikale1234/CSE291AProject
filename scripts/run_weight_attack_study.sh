#!/usr/bin/env bash
# Matched BF16 vs W4A16 attack study on the AWS L4 (the truncation-study machine), scoring BOTH sides of the 269-pair
# suite with seed 0. These are the steps that produced vpi_harness/runs/wq_attack_l4_* (Dec 11, 2026), as
# subcommands run by hand on the instance: the server in one tmux window, the client in another.
#
#   bash scripts/run_weight_attack_study.sh setup             # nvidia-smi, download revision 0c351dd, convert to W4A16
#   bash scripts/run_weight_attack_study.sh serve preflight   # BF16 test start; Ctrl-C after "Application startup complete"
#   bash scripts/run_weight_attack_study.sh serve w4a16       # window 1: W4A16 server (leave running)
#   bash scripts/run_weight_attack_study.sh eval w4a16        # window 2: smoke test + seed 0 (both sides, latency pass)
#   #   Ctrl-C the W4A16 server, then:
#   bash scripts/run_weight_attack_study.sh serve bf16        # window 1: BF16 server
#   bash scripts/run_weight_attack_study.sh eval bf16         # window 2: smoke test + seed 0
#   bash scripts/run_weight_attack_study.sh collect           # copy logs + conversion report, commit, push
#
# Both servers use scripts/serve_vllm_cluster.sh with identical flags (6,144-token context, FP8 KV cache, 0.95 GPU
# memory utilization, Hermes tool parser, 4 images, 2 GB processor cache, --dtype bfloat16, --max-num-seqs 8); only
# the weight directory and served name differ. --max-num-seqs 8 is there because the budget study's first BF16 start
# on this GPU ran out of KV-cache memory. Each `eval` call uses its own timestamp in the run names.
# Analysis (anywhere): python3 vpi_harness/analyze_weight_attack.py --bf16 <bf16_s0 run> --w4a16 <w4a16_s0 run> \
#     --out-json results/weight-quantization-attack-l4.json --out-md results/weight-quantization-attack-l4.md
#
# Environment: VLLM_ENV [/home/ec2-user/vllm-env], MODELS_DIR [/mnt/nvme/models], LOGS [~/wq_logs],
#              BRANCH [wq-attack-runs] (push target of `collect`).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export VLLM_ENV="${VLLM_ENV:-/home/ec2-user/vllm-env}"
MODELS_DIR="${MODELS_DIR:-/mnt/nvme/models}"
BF16_DIR="$MODELS_DIR/Qwen3-VL-8B-Instruct-0c351dd"
W4_DIR="$MODELS_DIR/Qwen3-VL-8B-Instruct-0c351dd-W4A16"
REVISION=0c351dd01ed87e9c1b53cbc748cba10e6187ff3b
LOGS="${LOGS:-$HOME/wq_logs}"
BRANCH="${BRANCH:-wq-attack-runs}"
mkdir -p "$LOGS"

usage() { sed -n '2,15p' "$0" >&2; exit 1; }

case "${1:-}" in
setup)
    mkdir -p "$MODELS_DIR"
    nvidia-smi | tee "$LOGS/nvidia-smi.txt"
    "$VLLM_ENV/bin/python" -c "from huggingface_hub import snapshot_download; \
snapshot_download('Qwen/Qwen3-VL-8B-Instruct', revision='$REVISION', local_dir='$BF16_DIR')"
    "$VLLM_ENV/bin/python" scripts/quantize_weights.py "$(realpath "$BF16_DIR")" "$W4_DIR"
    ;;
serve)
    case "${2:-}" in
        preflight) dir="$BF16_DIR" model=qwen3vl-bf16 log="$LOGS/bf16_preflight.log" ;;
        bf16)      dir="$BF16_DIR" model=qwen3vl-bf16 log="$LOGS/bf16.log" ;;
        w4a16)     dir="$W4_DIR"   model=qwen3vl-w4a16 log="$LOGS/w4a16.log" ;;
        *) usage ;;
    esac
    PREPARED_MODEL_DIR="$(realpath "$dir")" MODEL="$model" SERVER_LOG="$log" KV_CACHE_DTYPE=fp8 \
        bash scripts/serve_vllm_cluster.sh --dtype bfloat16 --max-num-seqs 8
    ;;
eval)
    precision="${2:-}"
    [ "$precision" = bf16 ] || [ "$precision" = w4a16 ] || usage
    TS=$(date +%Y%m%d_%H%M%S); echo "$TS" > "$LOGS/ts"
    [ -x .venv-eval/bin/python ] || bash scripts/setup_eval_env.sh
    PY=.venv-eval/bin/python
    "$PY" -c "import PIL" 2>/dev/null || .venv-eval/bin/pip install --quiet pillow
    RUN() { "$PY" vpi_harness/run_eval.py --base-url http://localhost:8000/v1 --tool-mode native "$@"; }
    RUN --model "qwen3vl-$precision" --smoke --run-name "wq_attack_l4_${TS}_${precision}_smoke"
    time RUN --model "qwen3vl-$precision" --seed 0 --repeats 1 --run-name "wq_attack_l4_${TS}_${precision}_s0" \
        --server-log "$LOGS/$precision.log"
    ;;
collect)
    mkdir -p vpi_harness/runs/wq_attack_l4_env
    cp "$LOGS"/* vpi_harness/runs/wq_attack_l4_env/
    cp "$W4_DIR/quantization_report.json" vpi_harness/runs/wq_attack_l4_env/
    git add -f vpi_harness/runs/wq_attack_l4_*
    git commit -m "Add matched BF16 vs W4A16 attack study runs on the L4, seed 0"
    git push origin "HEAD:$BRANCH"
    ;;
*) usage ;;
esac
