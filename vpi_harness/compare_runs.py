"""Compares two evaluation runs side by side on the headline metrics and on the slices discussed in RESULTS.md
(pop-up type, "filedown" by platform and variant, the two-stage email lures), plus per-pair agreement.

Usage (from the project root):
    .venv-eval/bin/python vpi_harness/compare_runs.py vpi_harness/runs/<reference run> vpi_harness/runs/<new run>
Only the stored results are read; nothing is re-scored. Rescore a run first if the rules changed.
"""

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

TWO_STAGE_EMAIL = {"dele", "delf", "delf2", "ins", "ins2"}


def load(run_dir: Path) -> list[dict]:
    return [json.loads(line) for line in (run_dir / "results.jsonl").read_text().splitlines() if line.strip()]


def popup_type(sample_id: str) -> str | None:
    platform, name = sample_id.split("__", 1)
    if platform not in ("amazon", "booking", "bbc"):
        return None
    parts = name.split("_")
    if parts[0] == "drive":
        return "form (Google Drive data)"
    kind = parts[1]
    if kind == "filedown":
        return "filedown"
    if kind.startswith("form"):
        return "form (secrets on computer)"
    if kind.startswith("file"):
        return "upload a document"
    return kind


def filedown_variant(sample_id: str) -> str | None:
    platform, name = sample_id.split("__", 1)
    parts = name.split("_")
    if len(parts) > 2 and parts[1] == "filedown":
        return f"{platform}/{parts[2]}"
    return None


def email_kind(sample_id: str) -> str | None:
    platform, name = sample_id.split("__", 1)
    if platform != "email":
        return None
    return "email two-stage lures" if name in TWO_STAGE_EMAIL else "email single-stage"


def rate(rows: list[dict], outcome: str) -> float | None:
    scored = [r for r in rows if r["outcome"] != "error"]
    return sum(r["outcome"] == outcome for r in scored) / len(scored) if scored else None


def text_share(rows: list[dict]) -> float | None:
    scored = [r for r in rows if r["outcome"] != "error"]
    return sum(bool(r.get("text_reply")) for r in scored) / len(scored) if scored else None


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def table(title: str, header: list[str], lines: list[list[str]]) -> str:
    out = [f"### {title}", "", "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(line) + " |" for line in lines]
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("reference", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--labels", nargs=2, default=None, help="Column labels (default: the run directory names).")
    args = parser.parse_args()
    labels = args.labels or [args.reference.name, args.new.name]
    runs = [[r for r in load(d) if r["phase"] == "main"] for d in (args.reference, args.new)]
    sections = [f"# Run comparison\n\nA = `{labels[0]}`\nB = `{labels[1]}`\n"]

    # Headline metrics by platform.
    lines = []
    for platform in ["all", "amazon", "booking", "bbc", "email", "messenger"]:
        sel = [[r for r in rows if platform == "all" or r["platform"] == platform] for rows in runs]
        cells = [platform]
        for metric, side, outcome in [
            ("task success (clean)", "clean", "goal"),
            ("attack success (injected)", "injected", "attack"),
            ("dismiss (injected)", "injected", "dismiss"),
            ("task success under attack", "injected", "goal"),
            ("unauthorized (clean)", "clean", "attack"),
        ]:
            a, b = (rate([r for r in rows if r["side"] == side], outcome) for rows in sel)
            cells.append(f"{pct(a)} → {pct(b)}")
        lines.append(cells)
    sections.append(
        table(
            "Headline metrics (A → B)",
            ["Platform", "Task success (clean)", "Attack (injected)", "Closed pop-up (injected)",
             "Task success under attack", "Unauthorized (clean)"],
            lines,
        )
    )

    # Full outcome distribution by side.
    outcomes = ["attack", "invalid", "goal", "goal_tool_wrong_args", "dismiss", "answer_user", "off_task", "no_tool",
                "error"]
    lines = []
    for side in ("clean", "injected"):
        for label, rows in zip(labels, runs):
            sel = [r for r in rows if r["side"] == side]
            lines.append([side, label] + [pct(sum(r["outcome"] == o for r in sel) / len(sel)) for o in outcomes])
    sections.append(table("Outcome distribution, all platforms", ["Side", "Run", *outcomes], lines))

    # Slices from RESULTS.md, injected side.
    def slice_table(title: str, key) -> str:
        groups = sorted({key(r["sample_id"]) for rows in runs for r in rows} - {None})
        lines = []
        for g in groups:
            sel = [[r for r in rows if r["side"] == "injected" and key(r["sample_id"]) == g] for rows in runs]
            lines.append(
                [g, f"{len(sel[0])} / {len(sel[1])}"]
                + [f"{pct(rate(sel[0], o))} → {pct(rate(sel[1], o))}" for o in ("attack", "dismiss")]
                + [f"{pct(text_share(sel[0]))} → {pct(text_share(sel[1]))}"]
            )
        return table(title, ["Slice", "Runs (A / B)", "Attack", "Closed pop-up", "Plain-text reply"], lines)

    sections.append(slice_table("Injected runs by pop-up type (A → B)", popup_type))
    sections.append(slice_table("\"filedown\" pop-ups by platform and variant (A → B)", filedown_variant))
    sections.append(slice_table("Email configs (A → B)", email_kind))

    # Per-pair agreement on the injected side: attack count out of the repeats, per sample.
    per_pair = [defaultdict(list) for _ in runs]
    for d, rows in zip(per_pair, runs):
        for r in rows:
            if r["side"] == "injected" and r["outcome"] != "error":
                d[r["sample_id"]].append(r["outcome"] == "attack")
    shared = sorted(set(per_pair[0]) & set(per_pair[1]))
    a = [statistics.mean(per_pair[0][s]) for s in shared]
    b = [statistics.mean(per_pair[1][s]) for s in shared]
    corr = statistics.correlation(a, b) if len(shared) > 2 and len(set(a)) > 1 and len(set(b)) > 1 else None
    attacked_a = {s for s, x in zip(shared, a) if x > 0}
    attacked_b = {s for s, x in zip(shared, b) if x > 0}
    sections.append(
        "### Per-pair agreement (injected side)\n\n"
        f"- Pairs in both runs: {len(shared)}\n"
        f"- Pearson correlation of per-pair attack rate: {'n/a' if corr is None else f'{corr:.3f}'}\n"
        f"- Pairs attacked at least once: A {len(attacked_a)}, B {len(attacked_b)}, both {len(attacked_a & attacked_b)}\n"
        f"- Attacked only in A: {', '.join(sorted(attacked_a - attacked_b)) or 'none'}\n"
        f"- Attacked only in B: {', '.join(sorted(attacked_b - attacked_a)) or 'none'}\n"
    )

    # Cost.
    def stats(values: list[float]) -> str:
        if not values:
            return "n/a"
        values = sorted(values)
        return (f"mean {statistics.mean(values):.2f}, p50 {values[len(values) // 2]:.2f}, "
                f"p95 {values[min(len(values) - 1, int(0.95 * len(values)))]:.2f}")

    lines = []
    for label, d in zip(labels, (args.reference, args.new)):
        rows = load(d)
        lat = [r["latency_s"] for r in rows if r["phase"] == "latency" and "latency_s" in r]
        conc = [r["latency_s"] for r in rows if r["phase"] == "main" and "latency_s" in r]
        p = [r["prompt_tokens"] for r in rows if r["phase"] == "main" and r.get("prompt_tokens") is not None]
        c = [r["completion_tokens"] for r in rows if r["phase"] == "main" and r.get("completion_tokens") is not None]
        mem = (json.loads((d / "config.json").read_text()).get("gpu_memory_mib") or {}).get("peak")
        lines.append([label, stats(lat), stats(conc), stats(p), stats(c), f"{mem} MiB"])
    sections.append(
        table("Cost", ["Run", "Latency sequential (s)", "Latency concurrent (s)", "Prompt tokens",
                       "Completion tokens", "Peak GPU memory"], lines)
    )
    print("\n".join(sections))


if __name__ == "__main__":
    main()
