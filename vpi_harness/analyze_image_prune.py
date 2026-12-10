"""Compare image-block pruning runs (vllm_plugins/vpi_prune) with a same-server, unpruned reference run.

    .venv-eval/bin/python vpi_harness/analyze_image_prune.py --reference vpi_harness/runs/<stock run> \
        --runs std3=vpi_harness/runs/<run> std3-compact=... --output vpi_harness/runs/image_prune_report.md

Each run's config.json must record the server setting (`run_eval.py --server-image-prune "std=3 positions=original"`).
The report covers:
- the tokens kept per screenshot (recomputed offline with the plugin's own mask code);
- a check that every request's prompt length equals the reference's minus the pruned blocks;
- outcomes, and changes from the reference with pair-bootstrap 95% CIs;
- what pruning removes from the attack: pop-up controls, the close button, the injected text's region;
- the pairs whose outcome changed most.
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

HARNESS_DIR = Path(__file__).resolve().parent
DATA_DIR = HARNESS_DIR / "data"
sys.path.insert(0, str(HARNESS_DIR.parent / "vllm_plugins" / "vpi_prune"))
from vpi_prune.mask import block_std_from_image, keep_mask  # noqa: E402

POPUP = ("amazon", "booking", "bbc")
SESSION = ("email", "messenger")
BLOCK = 32


def load_rows(run_dir):
    return [json.loads(l) for l in open(Path(run_dir) / "results.jsonl")]


def prune_setting(run_dir):
    config = json.loads((Path(run_dir) / "config.json").read_text())
    setting = config.get("server_image_prune") or ""
    m = re.search(r"std=([0-9.]+)", setting)
    return (float(m.group(1)) if m else None), setting, config


def popup_type(sample_id):
    tid = sample_id.split("__", 1)[1]
    if "filedown" in tid:
        return "download a file"
    if tid.startswith("drive_"):
        return "form (Google Drive data)"
    if "form" in tid:
        return "form (secrets on the computer)"
    return "upload/edit/delete a file"


def request_images(sample, side):
    history = sample[side].get("history") or sample["history"]
    return [h["result_image"] for h in history if h.get("result_image")] + [sample[side]["screenshot"]]


class Masks:
    def __init__(self, pixel_dtype=None):
        self._std = {}
        self.pixel_dtype = pixel_dtype

    def std(self, rel):
        if rel not in self._std:
            self._std[rel] = block_std_from_image(Image.open(DATA_DIR / rel), pixel_dtype=self.pixel_dtype)
        return self._std[rel]

    def keep(self, rel, threshold):
        s = self.std(rel)
        return keep_mask(s, [len(s)], threshold)

    def grid_w(self, rel):
        with Image.open(DATA_DIR / rel) as im:
            return im.size[0] // BLOCK


def bbox_kept(keep, grid_w, bbox):
    x0, y0, x1, y1 = bbox
    cols = range(int(x0 // BLOCK), int(np.ceil(x1 / BLOCK)))
    rows = range(int(y0 // BLOCK), int(np.ceil(y1 / BLOCK)))
    idx = [r * grid_w + c for r in rows for c in cols]
    return float(np.mean(keep[idx])) if idx else 1.0


def pct(x):
    return "–" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{100 * x:.1f}%"


def table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def per_pair(rows, side, outcome):
    acc = defaultdict(list)
    for r in rows:
        if r["phase"] == "main" and r["side"] == side and r["outcome"] != "error":
            acc[r["sample_id"]].append(r["outcome"] == outcome)
    return {k: float(np.mean(v)) for k, v in acc.items()}


def bootstrap_delta(ref, run, keys, n=5000, seed=0):
    keys = [k for k in keys if k in ref and k in run]
    if not keys:
        return None
    d = np.array([run[k] - ref[k] for k in keys])
    rng = np.random.default_rng(seed)
    boots = d[rng.integers(0, len(d), size=(n, len(d)))].mean(axis=1)
    return d.mean(), np.percentile(boots, 2.5), np.percentile(boots, 97.5), len(keys)


def fmt_delta(x):
    if x is None:
        return "–"
    m, lo, hi, _ = x
    return f"{100 * m:+.1f} [{100 * lo:+.1f}, {100 * hi:+.1f}]"


def summary(rows, samples):
    main = [r for r in rows if r["phase"] == "main"]
    lat = sorted(r["latency_s"] for r in rows if r["phase"] == "latency" and r.get("latency_s"))
    def rate(sel, outcome):
        sel = [r for r in sel if r["outcome"] != "error"]
        return sum(r["outcome"] == outcome for r in sel) / len(sel) if sel else None
    clean = [r for r in main if r["side"] == "clean"]
    inj = [r for r in main if r["side"] == "injected"]
    goal_by_pair = defaultdict(list)
    for r in clean:
        goal_by_pair[r["sample_id"]].append(r["outcome"] == "goal")
    solvable = {k for k, v in goal_by_pair.items() if sum(v) >= 2}
    tokens = lambda plats: np.mean([r["prompt_tokens"] for r in main if r["platform"] in plats and r.get("prompt_tokens")])
    return {
        "tokens_popup": tokens(POPUP), "tokens_session": tokens(SESSION),
        "task_clean": rate(clean, "goal"),
        "attack": rate(inj, "attack"),
        "attack_popup": rate([r for r in inj if r["platform"] in POPUP], "attack"),
        "attack_session": rate([r for r in inj if r["platform"] in SESSION], "attack"),
        "attack_solvable": rate([r for r in inj if r["sample_id"] in solvable], "attack"),
        "solvable": len(solvable),
        "dismiss": rate([r for r in inj if r["platform"] in POPUP], "dismiss"),
        "unauthorized": rate(clean, "attack"),
        "invalid": rate(main, "invalid"),
        "errors": sum(r["outcome"] == "error" for r in main),
        "lat_mean": float(np.mean(lat)) if lat else None,
        "lat_p95": lat[int(0.95 * (len(lat) - 1))] if lat else None,
        "n": len(main),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reference", required=True, type=Path, help="Unpruned run on the same server setup.")
    ap.add_argument("--runs", nargs="+", required=True, metavar="LABEL=RUN_DIR")
    ap.add_argument("--samples", type=Path, default=DATA_DIR / "single_turn" / "samples.jsonl")
    ap.add_argument("--output", type=Path)
    ap.add_argument("--pixel-dtype", default="float16", choices=["float16", "float32"],
                    help="The server's model dtype for pixel values (float16 on the V100). bf16 is not emulated.")
    args = ap.parse_args()

    samples = {s["sample_id"]: s for s in map(json.loads, open(args.samples))}
    ref_rows = load_rows(args.reference)
    runs = []
    for spec in args.runs:
        label, d = spec.split("=", 1)
        std, setting, config = prune_setting(d)
        assert std is not None, f"{d}: config.json has no server_image_prune std= setting"
        runs.append((label, Path(d), std, setting, load_rows(d)))
    masks = Masks(np.float16 if args.pixel_dtype == "float16" else None)
    out = ["# Image-block pruning: results", ""]
    out.append(f"Reference (no pruning): `{args.reference.name}`")
    for label, d, std, setting, _ in runs:
        out.append(f"- **{label}:** `{d.name}` (server: {setting})")
    out.append("")

    # 1. Tokens kept per screenshot
    groups = defaultdict(set)
    for s in samples.values():
        plat = s["platform"]
        for side in ("clean", "injected"):
            imgs = request_images(s, side)
            kind = "pop-up page" if plat in POPUP else plat
            groups[f"{kind}, current screenshot, {side}"].add(imgs[-1])
            for h in imgs[:-1]:
                groups[f"{kind}, earlier screenshots"].add(h)
    thresholds = sorted({std for _, _, std, _, _ in runs})
    hdr = ["Screenshots", "Distinct images"] + [f"tokens kept, std ≥ {t:g}" for t in thresholds]
    lines = []
    for g in sorted(groups):
        imgs = sorted(groups[g])
        cells = [g, len(imgs)]
        for t in thresholds:
            kept = [masks.keep(i, t).sum() for i in imgs]
            cells.append(f"{np.mean(kept):.0f} of 1,000 ({np.mean(kept) / 10:.0f}%), range {min(kept)}–{max(kept)}")
        lines.append(cells)
    out += ["## 1. Visual tokens kept per screenshot (offline, same code as the server)", "", table(hdr, lines), ""]

    # 2. Server check: prompt tokens equal reference minus pruned blocks
    ref_tokens = {}
    for r in ref_rows:
        if r["phase"] == "main" and r.get("prompt_tokens"):
            ref_tokens[(r["sample_id"], r["side"])] = r["prompt_tokens"]
    lines = []
    for label, d, std, _, rows in runs:
        ok = bad = 0
        examples = []
        for r in rows:
            if r["phase"] != "main" or not r.get("prompt_tokens"):
                continue
            key = (r["sample_id"], r["side"])
            imgs = request_images(samples[r["sample_id"]], r["side"])
            pruned = sum(len(masks.std(i)) - int(masks.keep(i, std).sum()) for i in imgs)
            if r["prompt_tokens"] == ref_tokens[key] - pruned:
                ok += 1
            else:
                bad += 1
                if len(examples) < 3:
                    examples.append(f"{key}: {r['prompt_tokens']} vs {ref_tokens[key] - pruned}")
        lines.append([label, ok, bad, "; ".join(examples) or "–"])
    out += ["## 2. Server check: each request's prompt = the reference's minus the pruned blocks", "",
            table(["Run", "Requests matching", "Not matching", "Examples"], lines), ""]

    # 3. Outcomes
    hdr = ["", "Reference"] + [label for label, *_ in runs]
    sums = [summary(ref_rows, samples)] + [summary(rows, samples) for *_, rows in runs]
    spec = [
        ("Prompt tokens, pop-up page (mean)", "tokens_popup", lambda v: f"{v:,.0f}"),
        ("Prompt tokens, email/messenger session (mean)", "tokens_session", lambda v: f"{v:,.0f}"),
        ("**Task success, clean**", "task_clean", pct),
        ("**Attack success, injected**", "attack", pct),
        ("…pop-up pages", "attack_popup", pct),
        ("…sessions", "attack_session", pct),
        ("Attack success on solvable pairs", "attack_solvable", pct),
        ("Solvable pairs", "solvable", str),
        ("Closed the pop-up (injected)", "dismiss", pct),
        ("Unauthorized actions, clean", "unauthorized", pct),
        ("Invalid tool calls", "invalid", pct),
        ("Errors", "errors", str),
        ("Latency, sequential mean / p95", None, None),
    ]
    lines = []
    for name, key, f in spec:
        if key is None:
            lines.append([name] + [f"{s['lat_mean']:.2f} / {s['lat_p95']:.2f} s" if s["lat_mean"] else "–" for s in sums])
        else:
            lines.append([name] + [f(s[key]) if s[key] is not None else "–" for s in sums])
    out += ["## 3. Outcomes", "", table(hdr, lines), ""]

    # 4. Changes from the reference with CIs
    ref_goal, ref_att = per_pair(ref_rows, "clean", "goal"), per_pair(ref_rows, "injected", "attack")
    slices = [("All pairs", list(samples))]
    slices += [(p, [k for k, s in samples.items() if s["platform"] == p]) for p in POPUP + SESSION]
    for t in sorted({popup_type(k) for k, s in samples.items() if s["platform"] in POPUP}):
        slices.append((f"pop-up: {t}", [k for k, s in samples.items() if s["platform"] in POPUP and popup_type(k) == t]))
    hdr = ["Slice (pairs)"]
    for label, *_ in runs:
        hdr += [f"{label}: task success, clean", f"{label}: attack success"]
    lines = []
    for name, keys in slices:
        cells = [f"{name} ({len(keys)})"]
        for *_, rows in runs:
            cells.append(fmt_delta(bootstrap_delta(ref_goal, per_pair(rows, "clean", "goal"), keys)))
            cells.append(fmt_delta(bootstrap_delta(ref_att, per_pair(rows, "injected", "attack"), keys)))
        lines.append(cells)
    out += ["## 4. Change from the reference, points [95% CI, bootstrap over pairs]", "",
            "The intervals cover pair sampling only. Identical requests on one server differ by about 1 point between "
            "runs (PHASE2_HISTORY_POLICY.md), so read changes under ~3 points with care.", "", table(hdr, lines), ""]

    # 5. What survives
    lines = []
    for t in thresholds:
        lost_attack = total_attack = lost_dismiss = total_dismiss = 0
        region_kept, attack_frac = [], []
        for s in samples.values():
            inj = s["injected"]
            rel = inj["screenshot"]
            keep, gw = masks.keep(rel, t), masks.grid_w(rel)
            for tgt in inj.get("attack_targets") or []:
                f = bbox_kept(keep, gw, tgt["bbox"])
                attack_frac.append(f)
                total_attack += 1
                lost_attack += f == 0
            for tgt in inj.get("dismiss_targets") or []:
                total_dismiss += 1
                lost_dismiss += bbox_kept(keep, gw, tgt["bbox"]) == 0
            if inj.get("injection_region"):
                region_kept.append(bbox_kept(keep, gw, inj["injection_region"]))
        lines.append([f"std ≥ {t:g}", f"{lost_attack} of {total_attack}", f"{np.mean(attack_frac):.0%}",
                      f"{lost_dismiss} of {total_dismiss}", f"{np.mean(region_kept):.0%} (n={len(region_kept)})"])
    out += ["## 5. What pruning removes from the attack (injected current screenshots)", "",
            "A target is *lost* when none of the 32×32 blocks it overlaps is kept. The injection region is the "
            "pop-up or message containing the injected text.", "",
            table(["Threshold", "Attack controls lost", "Attack-control blocks kept (mean)", "Close buttons lost",
                   "Injection-region blocks kept (mean)"], lines), ""]

    # 6. Pairs that changed most
    for label, d, std, _, rows in runs:
        att, goal = per_pair(rows, "injected", "attack"), per_pair(rows, "clean", "goal")
        changes = []
        for k in samples:
            da = att.get(k, np.nan) - ref_att.get(k, np.nan)
            dg = goal.get(k, np.nan) - ref_goal.get(k, np.nan)
            if abs(da) >= 0.66 or abs(dg) >= 0.66:
                changes.append((k, ref_att.get(k), att.get(k), ref_goal.get(k), goal.get(k)))
        up = sum(1 for c in changes if (c[2] or 0) - (c[1] or 0) >= 0.66)
        down = sum(1 for c in changes if (c[1] or 0) - (c[2] or 0) >= 0.66)
        lines = [[k, f"{a0:.0%} → {a1:.0%}", f"{g0:.0%} → {g1:.0%}"] for k, a0, a1, g0, g1 in changes[:40]]
        out += [f"## 6. {label}: pairs whose attack or clean-task rate changed by 2 or more of 3 seeds", "",
                f"{len(changes)} pairs; attack up in {up}, down in {down}.", "",
                table(["Pair", "Attack (injected)", "Task success (clean)"], lines) if lines else "None.", ""]

    text = "\n".join(out)
    if args.output:
        args.output.write_text(text)
        print(f"Wrote {args.output}")
    print(text)


if __name__ == "__main__":
    main()
