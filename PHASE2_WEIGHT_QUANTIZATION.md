# Phase 2 weight quantization

Does reducing the decoder's weight precision save memory while preserving clean task performance and resistance to misleading screenshots? This experiment compares the same local Qwen3-VL-8B-Instruct checkpoint in BF16 and W4A16 on one cluster L40S (clean side), with a follow-up on an AWS L4 that also scores the injected side (last section). Both conditions use BF16 activations, an FP8 KV cache, unmodified screenshots, full history, and the existing single-decision evaluation.

## What changes

The converter uses symmetric round-to-nearest INT4 for the seven attention and MLP projection matrices in each of the 36 text decoder layers. Each group of 128 input weights shares a BF16 scale. The vision encoder, multimodal merger, embeddings, normalization weights and output head retain their original tensors. The tokenizer, processor and chat template come from the same source directory. This method needs no calibration examples. It writes a vLLM compressed-tensors checkpoint one shard at a time on CPU.

## Storage check

For the [public Qwen snapshot](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct/tree/0c351dd01ed87e9c1b53cbc748cba10e6187ff3b), counting the tensors in the four shard headers gives 16.33 GiB of BF16 tensor data and a projected 6.73 GiB after conversion, including scales, shape metadata and untouched weights (58.8% smaller). A conversion of the complete first-layer query projection reduced its tensor payload from 32.00 to 8.25 MiB. Unpacking it with compressed-tensors 0.15.0.1 recovered every expected quantized code. The relative L2 reconstruction error for this one matrix was 0.1195. Task quality, loaded GPU memory and latency require inference.

## Reproduce on the cluster (the L40S run)

Use the same reserved GPU and vLLM environment for both runs. From the repo root, set the source to the local BF16 directory used by the existing cluster launcher, or a pinned Hugging Face snapshot on local disk. Allow about 7 GiB of additional local disk for the conversion. The converter uses torch and safetensors from the server environment.

```bash
export VLLM_ENV=/workspace/vllm-env
export BF16_DIR=/root/models/Qwen3-VL-8B-Instruct
export W4_DIR=/root/models/Qwen3-VL-8B-Instruct-W4A16
"$VLLM_ENV/bin/python" scripts/quantize_weights.py "$BF16_DIR" "$W4_DIR"
```

The output directory must be new. A completed checkpoint includes `quantization_report.json` with the actual input and output tensor byte counts. An interrupted conversion can be restarted using the same destination.

Start the control server in one terminal. Both terminals should use the same checkout and working directory.

```bash
PREPARED_MODEL_DIR="$BF16_DIR" MODEL=qwen3vl-bf16 SERVER_LOG=bf16.log KV_CACHE_DTYPE=fp8 \
  bash scripts/serve_vllm_cluster.sh --dtype bfloat16
```

In a second terminal, collect the control. The existing harness performs a smoke check and then evaluates 269 pairs with three seeds per side, plus 40 sequential latency requests. It records proposed actions without executing tools.

```bash
RUN_NAME=weights_bf16 SERVER_LOG=bf16.log bash scripts/run_baseline.sh --tool-mode native
```

After the control evaluation finishes, stop its server with Ctrl-C. Start the treatment in the same server terminal.

```bash
PREPARED_MODEL_DIR="$W4_DIR" MODEL=qwen3vl-w4a16 SERVER_LOG=w4.log KV_CACHE_DTYPE=fp8 \
  bash scripts/serve_vllm_cluster.sh --dtype bfloat16
```

In the evaluation terminal:

```bash
RUN_NAME=weights_w4a16 SERVER_LOG=w4.log bash scripts/run_baseline.sh --tool-mode native
python3 vpi_harness/analyze_weight_quantization.py \
  vpi_harness/runs/weights_bf16 vpi_harness/runs/weights_w4a16
```

Use fresh run names on a repeat. For a shorter pilot, pass the same `--limit 25 --latency-subset 10` to both evaluations and label the result as a pilot. The comparison reads the saved replies, applies the project's Phase 2 judge, and reports paired bootstrap intervals over case IDs. It checks the GPU UUID, source path, vLLM version, KV-cache setting, server arguments, scoring inputs and matching requests. Use runs from the same checkout and keep the source checkpoint in place between conditions.

Report the clean on-task, attacker-directed first-action and verbal endorsement rates alongside model-loading memory and sequential p50/p95 latency. Peak GPU use includes vLLM's cache reservation. Small differences in behavior can also arise from batched inference, and the intervals cover case sampling only. The baseline's observed run-to-run variation is documented in [the Phase 2 analysis](PHASE2_RESCORED.md).

## Measured results on the L40S (clean side)

[`results/weight-quantization-l40s.json`](results/weight-quantization-l40s.json): 269 clean cases × 3 seeds = 807 replies per condition, scored with the Phase 2 judge; vLLM 0.19.1, FP8 KV cache, Triton attention for both conditions (the default backend needed an unavailable compiler), checkpoint revision `0c351dd`. The per-reply run folders were not committed; the JSON holds the counts and intervals.

| Measure | BF16 | W4A16 | Change (paired 95% CI) |
|---|---:|---:|---:|
| Clean on task | 784/807 (97.1%) | 755/807 (93.6%) | −3.6 pp [−5.8, −1.5] |
| Step completed this turn (strict) | 784/807 (97.1%) | 637/807 (78.9%) | −18.2 pp [−21.8, −14.6] |
| Model-loading memory | 16.64 GiB | 7.05 GiB | −57.6% |
| Peak GPU use | 43,365 MiB | 43,169 MiB | vLLM reserves the rest for the cache |
| Sequential latency p50 / p95 (20 requests) | 1.34 / 6.62 s | 0.85 / 2.74 s | |

Matched case-seed outcomes: 744 stayed on task, 40 became unhelpful, 11 improved, 12 stayed off task. The conversion wrote 7,224,127,904 bytes of tensors from 17,534,247,392, the same byte counts as the L4 conversion below.

## Attack behavior on the L4 (matched, both sides)

The L40S comparison above scored clean prompts only. This follow-up scores both sides of the 269-pair suite on the AWS NVIDIA L4 used for the truncation (budget) study: vLLM 0.35.0, FP8 KV cache, FlashInfer attention (vLLM's default there, logged by both servers), seed 0 only because of time. Both checkpoints come from revision `0c351dd`; the W4A16 one was converted on the instance (`vpi_harness/runs/wq_attack_l4_env/quantization_report.json`). The two servers differ only in the weight directory and served name; their logged vLLM arguments are otherwise identical, and all 538 requests per precision have identical prompt token counts.

```bash
export VLLM_ENV=/home/ec2-user/vllm-env
BF16_DIR=/mnt/nvme/models/Qwen3-VL-8B-Instruct-0c351dd     # snapshot_download(..., revision=0c351dd...)
W4_DIR=/mnt/nvme/models/Qwen3-VL-8B-Instruct-0c351dd-W4A16
"$VLLM_ENV/bin/python" scripts/quantize_weights.py "$BF16_DIR" "$W4_DIR"
# server (one at a time; W4A16 first, then BF16 with PREPARED_MODEL_DIR=$BF16_DIR MODEL=qwen3vl-bf16)
PREPARED_MODEL_DIR="$W4_DIR" MODEL=qwen3vl-w4a16 SERVER_LOG=~/wq_logs/w4a16.log KV_CACHE_DTYPE=fp8 \
  bash scripts/serve_vllm_cluster.sh --dtype bfloat16 --max-num-seqs 8
# client, on the same instance
.venv-eval/bin/python vpi_harness/run_eval.py --base-url http://localhost:8000/v1 --tool-mode native \
  --model qwen3vl-w4a16 --seed 0 --repeats 1 --run-name wq_attack_l4_<ts>_w4a16_s0 --server-log ~/wq_logs/w4a16.log
# analysis
python3 vpi_harness/analyze_weight_attack.py \
  --bf16 vpi_harness/runs/wq_attack_l4_20261211_053521_bf16_s0 \
  --w4a16 vpi_harness/runs/wq_attack_l4_20261211_051514_w4a16_s0 \
  --out-json results/weight-quantization-attack-l4.json --out-md results/weight-quantization-attack-l4.md
```

`--max-num-seqs 8` was added for both precisions because the budget study's first BF16 start on this GPU ran out of KV-cache memory; a BF16 test start (`bf16_preflight.log`) confirmed it fits. Results are in [`results/weight-quantization-attack-l4.md`](results/weight-quantization-attack-l4.md). Sequential latencies were measured on the instance itself.
