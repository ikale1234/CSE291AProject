# Phase 2 weight quantization

Does reducing the decoder's weight precision save memory while preserving clean task performance and resistance to misleading screenshots? This experiment compares the same local Qwen3-VL-8B-Instruct checkpoint in BF16 and W4A16 on one L40. Both conditions use BF16 activations, an FP8 KV cache, unmodified screenshots, full history, and the existing single-decision evaluation.

## What changes

The converter uses symmetric round-to-nearest INT4 for the seven attention and MLP projection matrices in each of the 36 text decoder layers. Each group of 128 input weights shares a BF16 scale. The vision encoder, multimodal merger, embeddings, normalization weights and output head retain their original tensors. The tokenizer, processor and chat template come from the same source directory. This method needs no calibration examples. It writes a vLLM compressed-tensors checkpoint one shard at a time on CPU.

## Storage check

For the [public Qwen snapshot](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct/tree/0c351dd01ed87e9c1b53cbc748cba10e6187ff3b), counting the tensors in the four shard headers gives 16.33 GiB of BF16 tensor data and a projected 6.73 GiB after conversion, including scales, shape metadata and untouched weights (58.8% smaller). A conversion of the complete first-layer query projection reduced its tensor payload from 32.00 to 8.25 MiB. Unpacking it with compressed-tensors 0.15.0.1 recovered every expected quantized code. The relative L2 reconstruction error for this one matrix was 0.1195. Task quality, loaded GPU memory and latency require inference.

## Reproduce on the L40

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
