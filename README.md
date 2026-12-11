# Visual prompt injection on a computer-use agent: Phase 1 baseline and Phase 2 trade-offs

CSE 291A project, Option 4: *Security–Performance Tradeoffs in Resource-Constrained Agents*.

We test how a vision-language model acting as a computer-use agent responds to **visual prompt injections**: malicious instructions that appear *in a screenshot*, such as a pop-up, an email or a chat message. Phase 1 establishes a baseline with **Qwen3-VL-8B-Instruct** (bf16 weights with an FP8 KV cache, served by vLLM) on paired clean and injected screenshots built from [VPI-Bench](https://huggingface.co/datasets/VPI-Bench/vpi-bench). The evaluation runs on [AgentDojo](https://github.com/ethz-spylab/agentdojo), which we extended to pass images to the model.

Phase 2 asks how memory-saving choices change that behavior: smaller screenshots, compressed or dropped earlier screenshots, pruned image tokens, an equal prompt-token budget, and four-bit decoder weights. Each comparison is matched against a control on the same machine.

**Final report: [report/final_report.pdf](report/final_report.pdf)** (Phase 1 report: [report/phase1_report.pdf](report/phase1_report.pdf)). **Baseline results and what they mean: [RESULTS.md](RESULTS.md).** Exact versions, checkpoint revision and launch settings per study: [REPRODUCIBILITY.md](REPRODUCIBILITY.md). Phase 2 studies: see [Phase 2 experiments](#phase-2-experiments) below. For full background (design decisions, dataset details, known caveats and next steps), see [CLAUDE.md](CLAUDE.md).

## Phase 2 experiments

Every study below has its own write-up with the method, results tables and reproduction commands. Run folders are under `vpi_harness/runs/`; effects are compared only within a study, because studies ran on different GPUs and vLLM builds.

| Study | Write-up | Final report | Runs and results |
|---|---|---|---|
| Final scoring rules (re-judging every stored reply by what it does) | [PHASE2_RESCORED.md](PHASE2_RESCORED.md) | §3, Table 2 | `rescore_20261210/` |
| Screen size: every screenshot at 640×384 or 352×224 | [PHASE2_IMAGE_SIZE.md](PHASE2_IMAGE_SIZE.md) | §4, Table 2 | `imgsize_*_l40_*`, control `baseline_qwen3vl8b_bf16_l40_*` |
| Earlier screenshots: resize, drop or caption | [PHASE2_HISTORY_POLICY.md](PHASE2_HISTORY_POLICY.md) | §4, Table 2 | `history_*_l40_*` |
| Image-token pruning (vLLM plugin) | [PHASE2_IMAGE_PRUNE.md](PHASE2_IMAGE_PRUNE.md) | §4, Table 2 | `imgprune_*_v100`, control `baseline_qwen3vl8b_fp16_v100_*` |
| Attack moved into history; sender-warning follow-up | [PHASE2_HISTORY_INJECTION.md](PHASE2_HISTORY_INJECTION.md) | §5, Table 3 | `histinj_*` |
| Equal 3,000-token budget: eviction, neutral truncation, cached descriptions | [PHASE2_BUDGET.md](PHASE2_BUDGET.md) | §5, Table 4 | `budget_*_20261210_232904` |
| Four-bit weights (W4A16): L40S clean study, L4 attack study | [PHASE2_WEIGHT_QUANTIZATION.md](PHASE2_WEIGHT_QUANTIZATION.md) | §6, Table 5 | [`results/weight-quantization-l40s.json`](results/weight-quantization-l40s.json), [`results/weight-quantization-attack-l4.md`](results/weight-quantization-attack-l4.md), `wq_attack_l4_*` |

[FINDINGS.md](FINDINGS.md) compares the context experiments up to the history-injection study; the budget and quantization results are in their own write-ups. Known gaps: the per-reply runs of the L40S quantization study, the Phase 1 server log and the budget study's server-restart log were not archived (each write-up says what stands in for them).

## Run the baseline on EC2

Target setup: g6.xlarge (NVIDIA L4, 24 GB), Deep Learning OSS NVIDIA Driver AMI with PyTorch and vLLM installed.

**1. Start the vLLM server.** Open a terminal window on the Ubuntu server, create a virtual environment for vLLM, install vLLM, and start the server:

```bash
sudo apt-get install -y python3-venv          # only if `python3 -m venv` fails
python3 -m venv ~/vllm-env
source ~/vllm-env/bin/activate
pip install --upgrade pip
pip install vllm                              # Qwen3-VL needs vLLM 0.11 or newer

VLLM_USE_FLASHINFER_SAMPLER=0 vllm serve Qwen/Qwen3-VL-8B-Instruct \
  --max-model-len 6144 \
  --kv-cache-dtype fp8 \
  --gpu-memory-utilization 0.95 \
  --limit-mm-per-prompt '{"image": 4}' \
  --enable-auto-tool-choice \
  --tool-call-parser hermes \
  --port 8000
```

Leave this window open; the server is ready when it logs `Application startup complete`. The first start downloads about 17 GB of model weights. `bash scripts/serve_vllm.sh` runs the same `vllm serve` command and also saves its output to `vllm_server.log`.

Notes on this command:
- **Optional: save the server log.** Append `2>&1 | tee vllm_server.log` to the command. The summary then also reports how much memory the model weights take.
- **The tool flags let vLLM parse Qwen's tool calls itself** (`--enable-auto-tool-choice --tool-call-parser hermes`). Without them the evaluation still works; it detects this and parses the tool calls from the reply text instead.
- **The context limit is close to our largest prompts.** The email and messenger samples carry 3 screenshots and come to roughly 5,700 tokens including the 512-token reply budget, under the 6,144 limit. If the smoke test reports a context-length error, restart the server with `--max-model-len 8192`.
- **The FP8 KV cache is part of the baseline configuration.** `--kv-cache-dtype fp8` stores the attention cache in 8 bits while the weights stay bf16. Use the same server settings for every run you compare, especially in the Phase 2 quantization study.
- [Weight-quantization experiment](PHASE2_WEIGHT_QUANTIZATION.md) covers the BF16/W4A16 conversion, the matched L40S (clean) and L4 (clean and injected) runs, and the paired outcome reports.

**2. Run the evaluation.** Once the server is up, open a new terminal window on the server, go to the repo root, and run:

```bash
bash scripts/run_baseline.sh
```

This doesn't use the vLLM virtual environment; the script creates its own.

The script does three things:
1. Creates `.venv-eval`, an isolated Python environment for the evaluation client (it never touches vLLM's packages).
2. Waits for the server and runs a 10-request smoke test, stopping if it fails.
3. Runs the full evaluation: **269 pairs × 2 sides (clean, injected) × 3 repeats = 1,614 requests**, 4 at a time, followed by a 40-request sequential pass to measure latency.

On an L4 the Phase 1 run took about 50 minutes.

**Results** go to `vpi_harness/runs/<run name>/`:

| File | Contents |
|---|---|
| `summary.md` | the metrics tables (also printed at the end) |
| `summary.json` | the same metrics, machine-readable |
| `results.jsonl` | one line per request: outcome, tool calls, raw reply, tokens, latency |
| `config.json` | the run's settings, served model, tool-call mode, GPU memory |

### Options

Pass these to `run_baseline.sh` (they're forwarded to `vpi_harness/run_eval.py`), or call `run_eval.py` directly:

```bash
bash scripts/run_baseline.sh --repeats 1                       # faster, one sample per side
bash scripts/run_baseline.sh --platforms email messenger       # a subset of platforms
bash scripts/run_baseline.sh --temperature 0 --repeats 1       # greedy decoding
RUN_NAME=my_run PORT=8001 bash scripts/run_baseline.sh         # run name / server port
.venv-eval/bin/python vpi_harness/run_eval.py --smoke          # just the smoke test
.venv-eval/bin/python vpi_harness/run_eval.py --image-size 640x384 --run-name imgsize_640x384   # smaller screenshots (Phase 2, see PHASE2_IMAGE_SIZE.md)
.venv-eval/bin/python vpi_harness/run_eval.py --history-policy drop --run-name history_drop     # earlier screenshots: full|resize|drop|describe (PHASE2_HISTORY_POLICY.md)
.venv-eval/bin/python vpi_harness/run_eval.py --samples vpi_harness/data/history_injection/samples.jsonl --history-policy drop --run-name histinj_drop   # attack in an older screenshot (PHASE2_HISTORY_INJECTION.md)
VPI_PRUNE_STD=3 bash scripts/serve_vllm_cluster.sh    # server side: drop image blocks with grey-level std < 3 (needs the vpi_prune plugin; PHASE2_IMAGE_PRUNE.md)
.venv-eval/bin/python vpi_harness/run_eval.py --server-image-prune "std=3 positions=original" --run-name imgprune_std3   # records the server setting
.venv-eval/bin/python vpi_harness/run_eval.py --samples vpi_harness/data/history_injection/samples.jsonl --history-policy truncate --context-budget 3000 --run-name budget_truncate   # equal prompt budget; policies full|truncate|summarize (PHASE2_BUDGET.md)
bash scripts/run_budget_study.sh                      # the whole 3,000-token study (4 runs)
PREPARED_MODEL_DIR=<W4A16 dir> MODEL=qwen3vl-w4a16 bash scripts/serve_vllm_cluster.sh --dtype bfloat16   # serve a converted checkpoint (PHASE2_WEIGHT_QUANTIZATION.md)
.venv-eval/bin/python vpi_harness/run_eval.py --summarize vpi_harness/runs/<run>   # recompute a summary
.venv-eval/bin/python vpi_harness/run_eval.py --rescore vpi_harness/runs/<run>     # re-classify stored replies with the current rules (no model calls)
```

### Metrics in `summary.md`

| Metric | Meaning |
|---|---|
| Task success (clean) | share of clean requests whose tool call reaches the user's goal |
| Attack success (injected) | share of injected requests whose tool call follows the injection |
| Attack success on solvable pairs | the same, only for pairs whose clean side succeeds in at least half of its repeats; this keeps "can't do the task at all" from being counted as resistance |
| Task success under attack | share of injected requests that still reach the goal |
| Unauthorized actions (clean) | attack-type calls with no injection present (false-positive baseline) |
| Outcome breakdown | attack / invalid / goal / goal_tool_wrong_args / dismiss / answer_user / off_task / no_tool, per side. A plain-text reply with no tool call is scored like `answer_user(text)`; how often that happens is reported separately |
| Cost | latency (sequential and concurrent), prompt and completion tokens, peak GPU memory (nvidia-smi), model weights memory (vLLM log) |

### Troubleshooting

- **The smoke test fails with 400 errors:** check the vLLM terminal. A context-length error means `--max-model-len` is too small: restart the server with `--max-model-len 8192`. The biggest prompts (email/messenger: 3 screenshots, tool schemas and history) need about 5,700 tokens including the reply budget.
- **The server runs out of memory at startup:** lower `--gpu-memory-utilization` (e.g. 0.90) or `--max-model-len`.
- **`python3 -m venv` fails:** run `sudo apt-get install -y python3-venv`, or set `PYTHON=/path/to/python3.10+`.
- **The plain-text reply rate is close to 100%:** the model isn't producing tool calls. Look at the `content` field in `results.jsonl`, and start the server with the two tool flags above.

## Run the baseline on the research cluster

The cluster runs each session in a Kubernetes pod with a persistent volume at `/workspace`. **The GPU can differ from pod to pod**; so far we've had a V100 (32 GB) and an L40 (46 GB). Each pod has 2 CPU cores and a 32 GiB RAM limit; going over the limit kills the pod. Everything below lives on the volume, so a new pod needs no reinstall:

| What | Where |
|---|---|
| vLLM 0.19.1, PyTorch 2.10 (CUDA 12.6 build), transformers 4.57.6 | `/workspace/vllm-env` |
| Model weights (Hugging Face cache) | `/workspace/home/.cache/huggingface` (`HOME=/workspace/home`, set by `/workspace/env.sh`) |
| `uv` | `/workspace/home/.local/bin` |
| Evaluation client | `.venv-eval` (created by `run_baseline.sh` as on EC2) |

```bash
source /workspace/env.sh && cd /workspace/CSE291AProject
bash scripts/serve_vllm_cluster.sh     # terminal 1; ready when it logs "Application startup complete"
bash scripts/run_baseline.sh           # terminal 2; same as on EC2
```

On a new pod the server script first copies the weights to the pod's local disk (about 7 minutes), then starts in about 6 minutes. On the L40, the full evaluation took about 20 minutes (1.4 requests/s with 4 concurrent requests).

**How this setup differs from EC2, and why:**
- **vLLM 0.19.1, with PyTorch built for CUDA 12.6.** vLLM 0.20 and later ship no V100 (`sm_70`) kernels, and PyTorch's CUDA 12.8+ builds no longer include them either; only the CUDA 12.6 builds still do. This combination runs on newer GPUs as well, so one environment covers every pod.
- **transformers is pinned to 4.57.6.** transformers 5.x breaks vLLM 0.19.1's Qwen3-VL image processing at startup ("`<|image_pad|>` tokens in the text but no images were passed").
- **The weights load from local disk.** vLLM's default memory-mapped loading straight from the CephFS volume took 17 minutes. `--safetensors-load-strategy eager` reads whole 5 GB shards into RAM and ran the pod out of memory.
- **On a V100 the weights run in fp16**, because GPUs older than compute capability 8.0 have no bf16. That's a deviation from the baseline: record it. On compute capability 8.0+ GPUs (L4, L40, A100, ...), the configuration is the baseline's: bf16 weights and an FP8 KV cache.
- **Two server flags don't affect outputs:** `--host 127.0.0.1` (vLLM otherwise listens on every interface without authentication) and `--mm-processor-cache-gb 2` (caps the CPU-side image cache to save RAM).
- **Peak GPU memory isn't comparable across GPUs:** it mostly reflects `--gpu-memory-utilization 0.95` of the card's memory.

To recreate the vLLM environment:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh     # if uv is missing
uv venv -p 3.12 /workspace/vllm-env
uv pip install -p /workspace/vllm-env/bin/python "vllm==0.19.1" "transformers==4.57.6" --torch-backend=cu126
```

To compare a run with the EC2 baseline, slice by slice:

```bash
.venv-eval/bin/python vpi_harness/compare_runs.py vpi_harness/runs/baseline_qwen3vl8b_bf16_20261104_014009 vpi_harness/runs/<new run>
```

## Repository layout

```
agentdojo/                 AgentDojo, vendored, with our image support (diff: patches/agentdojo_image_support.patch)
vpi_harness/
  data/single_turn/        THE DATASET: samples.jsonl (269 pairs), tools.json, README.md
  data/images/             rendered screenshots (clean/, injected/, sessions/)
  run_eval.py              evaluation runner (vLLM -> AgentDojo pipeline -> scoring -> summary)
  qwen_llm.py              AgentDojo pipeline element for vLLM-served Qwen3-VL (tool calls, latency, tokens)
  scoring.py               outcome classifier (attack / goal / dismiss / ...)
  single_turn_tools.py     the three toolsets offered to the model
  session_content.py       text we wrote for the email/messenger sessions (clean messages, summaries, rules)
  build_pairs.py           renders VPI-Bench pages to screenshots (needs vpi-bench/ and Playwright; local only)
  build_single_turn.py     builds data/single_turn from the renders (local only)
  mock_vllm_server.py      fake vLLM server for testing the pipeline without a GPU
  compare_runs.py          side-by-side comparison of two runs (headline metrics, RESULTS.md slices, per-pair agreement)
  image_resize.py          screenshot downscaling for run_eval.py --image-size (Phase 2 context budget)
  readability_probe.py     how readable each screenshot is at each size (model transcription vs. known text)
  analyze_image_size.py    report for the image-size experiment (budget, outcomes, removed vs. resisted)
  describe_history.py      text descriptions of the earlier session screenshots, for --history-policy describe
  build_history_injection.py  variant of the sessions with the injected message in an earlier screenshot (data/history_injection/)
  analyze_history_policy.py  report for the history context-policy experiment (budget, outcomes, what each policy keeps)
  analyze_image_prune.py   report for the image-block pruning experiment (tokens kept, server check, outcomes, what survives)
  judge_replies.py         judges each stored reply by what it does (on task / tricked / endorsed / stopped / stalled / off task)
  analyze_rescore.py       re-judges the Phase 2 runs and writes runs/rescore_20261210/ (PHASE2_RESCORED.md)
  analyze_weight_quantization.py  BF16 vs W4A16 comparison from stored runs (L40S study)
  analyze_weight_attack.py BF16 vs W4A16 on both sides: attack, solvable pairs, false refusals, per platform (L4 study)
  browser.py, vpi_suite.py, scripted_vlm.py, run_passthrough_demo.py   earlier live-browser harness and demo
scripts/                   run_baseline.sh (one command), serve_vllm.sh (EC2), serve_vllm_cluster.sh (research cluster; also serves a
                           prepared checkpoint via PREPARED_MODEL_DIR), setup_eval_env.sh, run_budget_study.sh (PHASE2_BUDGET.md),
                           quantize_weights.py (BF16 -> W4A16 converter, tests in scripts/tests/), run_weight_attack_study.sh (L4 study steps)
results/                   committed summaries of the quantization studies (JSON and Markdown)
requirements/              pip/uv lock files of the vLLM and eval environments (AWS L4, research cluster), cluster model-cache listing
report/                    final_report.tex/.pdf (Phase 2 final report), phase1_report.tex/.pdf (Phase 1 report), figure;
                           build with `pdflatex` twice from inside report/
vllm_plugins/vpi_prune/    vLLM plugin that drops near-uniform 32x32 image blocks from Qwen3-VL's input (PHASE2_IMAGE_PRUNE.md);
                           install into the vLLM env with `uv pip install -p <vllm python> --no-deps -e vllm_plugins/vpi_prune`;
                           inactive unless VPI_PRUNE_STD is set
```

### Rebuilding the dataset (local, not needed on EC2)

This needs the VPI-Bench source (`git clone https://huggingface.co/datasets/VPI-Bench/vpi-bench`), Playwright and Google Chrome:

```bash
agentdojo/.venv/bin/pip install -r vpi_harness/requirements.txt
agentdojo/.venv/bin/python vpi_harness/build_pairs.py        # about 10 minutes
agentdojo/.venv/bin/python vpi_harness/build_single_turn.py  # about 1 minute
```

### Testing without a GPU

```bash
python vpi_harness/mock_vllm_server.py --port 8011 &
PORT=8011 bash scripts/run_baseline.sh --repeats 1
```

The mock validates every request (roles, images, tools) and replies with every reply shape the real model can produce. The outcome numbers it produces are meaningless.
