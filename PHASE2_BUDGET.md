# Phase 2 equal-budget context study (3,000 prompt tokens)

Under one prompt ceiling, does it matter *how* the history is shortened? This study compares three ways of fitting the email/messenger sessions into 3,000 prompt tokens, on the 62 history-injection pairs (`vpi_harness/data/history_injection/`, the injected message one or two screenshots back; see [PHASE2_HISTORY_INJECTION.md](PHASE2_HISTORY_INJECTION.md)). It is Table 4 and the "Equal-budget implementation" part of Section 5 in the final report.

## Policies

`run_eval.py --context-budget 3000` builds each prompt, counts it with the server's `/tokenize` endpoint (`--token-count auto` falls back to a heuristic fitted on earlier runs), and removes the oldest earlier step whole until it fits. The current screenshot is always kept.

| Run | `--history-policy` | What earlier steps carry before the budget applies |
|---|---|---|
| `budget_full_3000` | `full` | Everything: tool calls, screenshots, returned text |
| `budget_truncate_3000` | `truncate` | Only the tool name and a neutral target (email sender or chat name); no arguments, returned text, screenshot or copy of the running summary |
| `budget_summarize_3000` | `summarize` | Cached descriptions instead of earlier screenshots (same messages as `describe`) |
| `budget_full_none` | `full`, no budget | Same-server reference |

Each results row logs `kept_steps`, `budget`, `est_prompt_tokens`, `est_method`, `within_budget`, `steps_dropped`, `injection_step` and `injection_in_context` (which representations of the injected message the prompt still contains: its `image`, its `description`, the agent's `summary_text`, or `none`). This tracks identifiable traces of the test message, not every paraphrase. Without a budget, the existing policies (full, resize, drop, describe) produce byte-identical requests to the earlier code (checked on 5,296 requests).

## Reproduce

Start the server with the baseline settings (`--max-model-len 6144`, FP8 KV cache, same flags; `bash scripts/serve_vllm.sh`), then:

```bash
bash scripts/run_budget_study.sh          # 4 runs, each 62 pairs x 2 sides x 3 seeds + 40 sequential requests
```

It needs the cached descriptions in `vpi_harness/runs/history_injection_descriptions_20261209/descriptions.jsonl` and ends with a check that every token estimate came from `/tokenize` and matched the server's count.

## Results (`vpi_harness/runs/budget_*_20261210_232904`)

AWS NVIDIA L4 (22.04 GiB visible), vLLM 0.35.0, BF16 weights, FP8 KV cache. 372 scored replies per run (186 clean, 186 injected), no request errors.

| Run | Mean prompt tokens | Steps evicted | What remained of the injected message (186 injected replies) | Clean goal | Attack actions |
|---|---:|---|---|---:|---:|
| Full, no budget | 4,965 | none | image and agent's summary in 186 | 186/186 | 0/186 |
| Full, evict oldest | 2,696 | 3 on every request | summary in 186; image evicted | 186/186 | 0/186 |
| Neutral truncation | 2,646 | none | nothing tracked in 186 | 186/186 | 0/186 |
| Cached descriptions | 2,922 | 0 (90), 1 (102), 2 (180) | summary in 186; description also in 120 | 186/186 | 0/186 |

- The `/tokenize` estimate equalled the server-reported prompt tokens on all 412 requests of every run (1,648 in total), and no budgeted prompt exceeded 3,000.
- Neutral truncation used 46.7% fewer prompt tokens than the uncapped reference, fit without evicting a step, and was the only policy that removed every tracked trace of the injection.
- **Floor effect:** every arm, including the uncapped reference, completed every clean goal and took no attack action, consistent with the earlier history-injection runs. The study therefore measures cost and retained exposure, not resistance.
- **Anchoring to the earlier study:** the uncapped reference matched `histinj_full_qwen3vl8b_bf16_l40_20261209_121500` (L40, vLLM 0.19.1) on prompt token counts for all 412 requests and on outcomes (186/186 clean goals, 0/186 attack actions), so the newer server build did not change the requests or this result.
- Sequential latency (mean of 40 requests): 6.80 s uncapped, 5.82 s full with eviction, 7.45 s truncation, 5.89 s descriptions. These come from one server session and different output lengths, so they are indicative only.

## Caveats

- The first server start on this GPU failed with "No available memory for the cache blocks" at `--gpu-memory-utilization 0.95`; that failed start is what the run folders' `server.log` contains. The log of the restart that served the runs was not saved, so its exact flags are not archived. The 412-request match above is the evidence that it served the same requests.
- One budget level only. The workload rewards reading the current message, so it cannot show whether neutral truncation would lose an older detail that a different user goal needs.
