#!/usr/bin/env bash
# Budget-enforced context study (Phase 2): full, truncate and summarize, each under a 3,000-token prompt budget, on
# the 62 history-injection samples (the injected message is in an earlier screenshot). Uses the vLLM server already
# running on localhost:$PORT (default 8000), started with the baseline settings (--max-model-len 6144, same flags).
#
# Runs, each 62 samples x 2 sides x 3 seeds + a 40-request sequential latency pass:
#   budget_full_3000_<ts>       full history; the oldest steps are removed whole until the prompt fits
#   budget_truncate_3000_<ts>   earlier steps reduced to the tool name and a neutral target (sender / chat name)
#   budget_summarize_3000_<ts>  earlier screenshots replaced by the cached descriptions (same as describe)
#   budget_full_none_<ts>       same-server reference: full history, no budget (skip with SKIP_REFERENCE=1)
#
# Environment variables: PORT (8000), BASE_URL, BUDGET (3000), SERVER_LOG (vllm_server.log if present),
# DESCRIPTIONS (the cached history-injection descriptions), OUTPUT_DIR (vpi_harness/runs), SKIP_REFERENCE (unset).
# Extra arguments go to every run_eval.py call, e.g.:  scripts/run_budget_study.sh --repeats 1
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
BASE_URL="${BASE_URL:-http://localhost:${PORT:-8000}/v1}"
BUDGET="${BUDGET:-3000}"
SAMPLES=vpi_harness/data/history_injection/samples.jsonl
DESCRIPTIONS="${DESCRIPTIONS:-vpi_harness/runs/history_injection_descriptions_20261209/descriptions.jsonl}"
TS="$(date +%Y%m%d_%H%M%S)"
OUTPUT_DIR="${OUTPUT_DIR:-vpi_harness/runs}"
if [ -z "${SERVER_LOG:-}" ] && [ -f vllm_server.log ]; then SERVER_LOG=vllm_server.log; fi

[ -x .venv-eval/bin/python ] || bash scripts/setup_eval_env.sh
PY=.venv-eval/bin/python
"$PY" -c "import PIL" 2>/dev/null || .venv-eval/bin/pip install --quiet pillow   # run_eval.py needs it
if [ ! -f "$DESCRIPTIONS" ]; then
    echo "Missing $DESCRIPTIONS (needed by summarize). Copy it from the earlier runs, or set DESCRIPTIONS=." >&2
    exit 1
fi

echo "Waiting for the vLLM server at $BASE_URL ..."
for i in $(seq 1 180); do
    if curl -sf "$BASE_URL/models" > /dev/null; then break; fi
    if [ "$i" -eq 180 ]; then echo "No server at $BASE_URL after 15 minutes." >&2; exit 1; fi
    sleep 5
done

run() {  # run <run name> <run_eval.py arguments...>
    local name="$1"; shift
    echo "== $name"
    "$PY" vpi_harness/run_eval.py --base-url "$BASE_URL" --samples "$SAMPLES" --output-dir "$OUTPUT_DIR" \
        --run-name "$name" ${SERVER_LOG:+--server-log "$SERVER_LOG"} "$@" ${EXTRA[@]+"${EXTRA[@]}"}
}
EXTRA=("$@")

for POLICY in full truncate summarize; do
    run "budget_${POLICY}_${BUDGET}_${TS}" --history-policy "$POLICY" --history-descriptions "$DESCRIPTIONS" \
        --context-budget "$BUDGET"
done
if [ -z "${SKIP_REFERENCE:-}" ]; then
    run "budget_full_none_${TS}" --history-policy full
fi

# Check the token estimates: est_method should be "tokenize" and est_prompt_tokens should equal prompt_tokens.
"$PY" - "$OUTPUT_DIR" "$TS" <<'EOF'
import glob, json, sys
for d in sorted(glob.glob(f"{sys.argv[1]}/budget_*_{sys.argv[2]}")):
    rows = [json.loads(l) for l in open(f"{d}/results.jsonl") if l.strip()]
    ok = [r for r in rows if r.get("prompt_tokens") is not None]
    methods = sorted({r.get("est_method") for r in rows})
    exact = sum(r["est_prompt_tokens"] == r["prompt_tokens"] for r in ok)
    over = sum(r.get("within_budget") is False for r in rows)
    errors = sum(r["outcome"] == "error" for r in rows)
    print(f"{d.split('/')[-1]}: {len(rows)} rows, {errors} errors, est_method {methods}, "
          f"estimate == prompt_tokens in {exact}/{len(ok)}, over budget {over}")
EOF
echo "Done. Results in $OUTPUT_DIR/budget_*_${TS}/"
