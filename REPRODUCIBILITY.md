# Reproducibility: versions, environments and launch settings

This file records the exact versions behind each study, and how each was verified. Where a value was never logged, it says so. Nothing here was re-run; every entry comes from a committed run folder, a lock file, or a model-cache listing taken from the machine that ran the study.

## Summary by study

| Study (report) | Machine | vLLM | Checkpoint revision | Weights / KV cache | Attention |
|---|---|---|---|---|---|
| Phase 1 baseline | EC2 g6.xlarge, L4 (Ubuntu AMI) | not logged | not logged | BF16 / FP8 | not logged |
| Screen size, earlier screenshots, history injection (§4–5, Tables 2–3) | research cluster, L40 | 0.19.1 | `0c351dd` (inferred, see below) | BF16 / FP8 | FlashInfer |
| Image-token pruning, warning follow-up (§4–5, Tables 2–3) | research cluster, V100 | 0.19.1 | `0c351dd` (inferred, see below) | FP16 / FP16 | Triton |
| Equal 3,000-token budget (§5, Table 4) | AWS L4 (Amazon Linux 2023) | 0.35.0 | `0c351dd` (inferred, see below) | BF16 / FP8 | not logged (restart log not saved) |
| W4A16 clean study (§6, Table 5) | research cluster, L40S | 0.19.1 | `0c351dd` (pinned) | BF16 or W4A16 / FP8 | Triton |
| W4A16 attack study (§6, Table 5) | AWS L4 (same instance as the budget study) | 0.35.0 | `0c351dd` (pinned) | BF16 or W4A16 / FP8 | FlashInfer |

The full revision is `0c351dd01ed87e9c1b53cbc748cba10e6187ff3b` of [Qwen/Qwen3-VL-8B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct).

## Model checkpoint revision

- **Pinned:** both weight-quantization studies download the checkpoint at revision `0c351dd` explicitly. The L40S study records it in `results/weight-quantization-l40s.json` (`experiment.checkpoint_revision`). The L4 study's source folder is named `Qwen3-VL-8B-Instruct-0c351dd`, and its `quantization_report.json` points to it.
- **Budget study (inferred):** the server loaded `Qwen/Qwen3-VL-8B-Instruct` by name (`revision=main` in the log). The instance's Hugging Face cache holds exactly one revision of the model, `0c351dd`, written at 22:58 UTC on Dec 10. The first budget run started at 23:29 on the same UTC clock. vLLM checks `main` at start-up, so a newer revision would have left a second snapshot in the cache.
- **Cluster L40 and V100 runs (inferred):** `scripts/serve_vllm_cluster.sh` copies the weights into `/root/models/Qwen3-VL-8B-Instruct` from the shared cache snapshot that `main` resolves to, and vLLM serves that folder (the logs show `model: /root/models/...`). The shared cache (`requirements/hf-cache-cluster.txt`) holds exactly one revision, `0c351dd`, downloaded at 05:02 UTC on Dec 9. The earliest committed cluster run started at 07:03 that day (the cluster clock is UTC). **Caveat:** the copy in `/root/models` isn't hashed, so this assumes no pod kept a copy made from an earlier snapshot. No cluster run predates Dec 9.
- **Phase 1 baseline:** not logged. It ran on a different EC2 instance whose cache no longer exists.

## vLLM and its dependencies

From the lock files in `requirements/`, frozen on Dec 11, after the runs. The vLLM version in each lock file matches the version printed in that machine's run logs.

| Package | Cluster (`vllm-cluster.lock.txt`) | AWS L4 (`vllm-aws-l4.lock.txt`) |
|---|---|---|
| Python | 3.12.16 | not recorded |
| vllm | 0.19.1 | 0.35.0 |
| torch | 2.10.0+cu126 (CUDA 12.6) | 2.14.0 |
| transformers | 4.57.6 | 5.25.1 |
| compressed-tensors | 0.15.0.1 | 0.20.1 |
| flashinfer-python | 0.6.6 | 0.7.6.post1 |
| triton | 3.6.0 | 3.8.0 |
| huggingface-hub | 0.36.2 | 2.7.0 |

- The cluster environment also has the pruning plugin (`vllm_plugins/vpi_prune`) installed in editable mode. That environment has no pip, so its lock file comes from `uv pip freeze -p /workspace/vllm-env/bin/python`.
- The AWS L4 has an NVIDIA L4 with driver 595.112.13, running kernel `6.12.115-140.213.amzn2023.x86_64`. The cluster's driver varies by pod and wasn't recorded.
- Phase 1 installed vLLM with an unpinned `pip install vllm`, so its version is unknown.

## Evaluation client

| | Cluster (`eval-cluster.lock.txt`) | AWS L4 (`eval-aws-l4.lock.txt`) |
|---|---|---|
| Python | 3.11.10 | 3.12.16 |
| openai | 3.66.0 | 3.66.0 |
| pillow (client-side resizing) | 13.0.0 | 13.0.0 |
| pydantic | 2.14.4 | 2.14.4 |

**AgentDojo** is vendored in `agentdojo/` (package version 0.1.35, per `agentdojo/pyproject.toml`). Our image support is in `patches/agentdojo_image_support.patch`. Neither has changed since the repository's first commit (`af889eb`), so every run used the same AgentDojo code. Both lock files show it as an editable install of this repository; the commit in that line is just the checkout at freeze time. The upstream AgentDojo commit the copy came from was not recorded.

## Dataset

The evaluated cases are committed: `vpi_harness/data/single_turn/` (269 pairs) and `vpi_harness/data/history_injection/`, with their screenshots in `vpi_harness/data/images/`. Re-running any study uses these files directly, so it does not depend on VPI-Bench's current version. The VPI-Bench commit the pairs were built from (`build_pairs.py`, run locally) was **not logged**.

## Server launch settings

The settings below come from the `non-default args` line in each run's `server.log`, which records what the server actually ran. Settings shared by every logged run:

- `--max-model-len 6144`
- `--gpu-memory-utilization 0.95`
- `--limit-mm-per-prompt '{"image": 4}'`
- `--enable-auto-tool-choice --tool-call-parser hermes`

| Study | Launcher | Additional logged settings |
|---|---|---|
| Phase 1 baseline | `scripts/serve_vllm.sh` | no server log was saved. The script, unchanged since Nov 3 (before the Nov 4 run), uses the shared settings above plus `--kv-cache-dtype fp8` and `VLLM_USE_FLASHINFER_SAMPLER=0` |
| L40 (10 runs) | `scripts/serve_vllm_cluster.sh` | `--kv-cache-dtype fp8 --mm-processor-cache-gb 2`, model from `/root/models/` |
| V100 (10 runs) | `scripts/serve_vllm_cluster.sh` | `--dtype float16 --mm-processor-cache-gb 2`, unquantized KV cache (no FP8 on compute capability 7.0); pruning set per run by `VPI_PRUNE_STD` (recorded as `server_image_prune` in each `config.json`) |
| Budget (4 runs) | `vllm serve Qwen/Qwen3-VL-8B-Instruct` | `--kv-cache-dtype fp8`. **The committed log is from a first attempt that failed before serving; the restart that answered the requests wasn't logged.** Every run's `config.json` reports vLLM 0.35.0 from the responding server. |
| W4A16 clean, L40S | `PREPARED_MODEL_DIR=... scripts/serve_vllm_cluster.sh --dtype bfloat16` | Triton attention for both precisions (from the results file); the run folders and logs were not committed |
| W4A16 attack, L4 | `scripts/run_weight_attack_study.sh serve w4a16\|bf16` | `--dtype bfloat16 --kv-cache-dtype fp8 --mm-processor-cache-gb 2 --max-num-seqs 8`, model from the local `0c351dd` (or converted) folder. Apart from the model path and served name, both precisions logged identical settings. |

Sampling settings, from each run's `config.json`:
- **Agent runs:** temperature 0.7, top-p 0.8, `max_tokens` 512, in all 28 runs.
  - Most studies ran seeds 0–2 (3 repeats; 19 runs).
  - The warning follow-up ran 23 repeats (5 runs).
  - The L4 attack study ran seed 0 only.
- **Server checks for pruning** (`prune_check_*`): temperature 0, one repeat.
- **Screenshot descriptions** (`*descriptions*`): temperature 0, `max_tokens` 160.
- **Readability probe:** records no sampling fields.

## Not recorded

- The Phase 1 vLLM version, checkpoint revision and server log
- The VPI-Bench commit used to build the pairs, and the upstream AgentDojo commit
- The budget study's restart log (attention backend and exact restart flags)
- The L40S study's per-reply runs and server logs (only `results/weight-quantization-l40s.json` remains)
- The cluster's GPU driver versions
