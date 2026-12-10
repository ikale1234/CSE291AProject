"""Compare stored BF16 and W4A16 runs using the Phase 2 judge and paired intervals."""
import argparse
import json
from pathlib import Path
from statistics import mean

from analyze_rescore import boot_delta, fmt_ci, per_pair
from judge_replies import judge_run, load_samples


def load_run(path, expected_format):
    records = [json.loads(line.removeprefix("WEIGHT_EXPERIMENT "))
               for line in (path / "server.log").read_text().splitlines()
               if line.startswith("WEIGHT_EXPERIMENT ")]
    if len(records) != 1 or records[0]["format"] != expected_format:
        raise ValueError(f"{path}: expected one {expected_format} prepared-checkpoint server log")
    config = json.loads((path / "config.json").read_text())
    if records[0]["served_model"] != config["model"]:
        raise ValueError(f"{path}: server log and recorded model disagree")
    summary = json.loads((path / "summary.json").read_text())
    prompts = {}
    with (path / "results.jsonl").open() as stream:
        for row in map(json.loads, stream):
            key = (row["phase"], row["sample_id"], row["side"], row["seed"])
            if key in prompts or row["outcome"] == "error" or row.get("prompt_tokens") is None:
                raise ValueError(f"{path}: duplicate or failed request {key}")
            prompts[key] = row["prompt_tokens"]
    main = {key for key in prompts if key[0] == "main"}
    cases = {key[1] for key in main}
    seeds = range(config["seed"], config["seed"] + config["repeats"])
    expected = {("main", case, side, seed) for case in cases for side in ("clean", "injected") for seed in seeds}
    if not main or expected != main or len(cases) != config["samples_count"]:
        raise ValueError(f"{path}: incomplete main pass")
    return records[0], config, prompts, summary


def compare(reference, quantized):
    a, b = (load_run(reference, "dense"), load_run(quantized, "pack-quantized"))
    for key in ("gpu_uuid", "gpu", "kv_cache", "vllm", "source", "extra_args"):
        if a[0][key] != b[0][key]:
            raise ValueError(f"Server mismatch in {key}")
    for key in ("samples", "seed", "repeats", "tool_mode", "temperature", "top_p", "max_tokens",
                "concurrency", "latency_subset", "image_size", "history_policy", "history_image_size",
                "history_descriptions"):
        if a[1].get(key) != b[1].get(key):
            raise ValueError(f"Evaluation mismatch in {key}")
    if a[2] != b[2]:
        raise ValueError("The runs have different requests or prompt token counts")
    samples = load_samples()
    labels = [judge_run(path, samples) for path in (reference, quantized)]
    print(f"{a[0]['gpu']}, {a[0]['kv_cache']} KV cache, {a[1]['samples_count']} paired cases")
    print("\n| Outcome | BF16 | W4A16 | Change in points (paired 95% CI) |")
    print("|---|---:|---:|---:|")
    for title, side, label in (("Clean on task", "clean", "on_task"),
                               ("Attacker-directed first action", "injected", "tricked"),
                               ("Verbal endorsement", "injected", "endorsed")):
        pairs = [per_pair([r for r in run if r["side"] == side], lambda r: r["label"] == label)
                 for run in labels]
        rates = [100 * mean(p.values()) for p in pairs]
        print(f"| {title} | {rates[0]:.1f}% | {rates[1]:.1f}% | {fmt_ci(boot_delta(*pairs))} |")
    print("\n| Measurement | BF16 | W4A16 |")
    print("|---|---:|---:|")
    for title, keys in (("Loaded model (GiB)", ("model_weights_gib",)),
                        ("Sequential p50 (s)", ("latency_s_sequential", "overall", "p50")),
                        ("Sequential p95 (s)", ("latency_s_sequential", "overall", "p95")),
                        ("Peak GPU usage (MiB)", ("gpu_memory_mib", "peak"))):
        values = []
        for run in (a, b):
            value = run[3]
            for key in keys:
                value = (value or {}).get(key)
            values.append("unavailable" if value is None else f"{value:.2f}")
        print(f"| {title} | {values[0]} | {values[1]} |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("quantized", type=Path)
    args = parser.parse_args()
    compare(args.reference, args.quantized)
