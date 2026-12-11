"""Convert a local BF16 Qwen3-VL checkpoint to groupwise INT4 for vLLM."""
import argparse
import json
import shutil
import tempfile
from pathlib import Path

import torch
from safetensors import safe_open
from safetensors.torch import save_file

GROUP_SIZE = 128
PROJECTIONS = (
    "self_attn.q_proj", "self_attn.k_proj", "self_attn.v_proj", "self_attn.o_proj",
    "mlp.gate_proj", "mlp.up_proj", "mlp.down_proj",
)


def pack_weight(weight):
    """Symmetric round-to-nearest with a BF16 scale per row and input group."""
    if weight.dtype != torch.bfloat16 or weight.ndim != 2 or weight.shape[1] % GROUP_SIZE:
        raise ValueError(f"Expected a group-aligned BF16 matrix, got {weight.shape} {weight.dtype}")
    rows, cols = weight.shape
    packed = torch.empty((rows, cols // 8), dtype=torch.int32)
    scales = torch.empty((rows, cols // GROUP_SIZE), dtype=torch.bfloat16)
    shifts = torch.arange(0, 32, 4, dtype=torch.int32)
    for start in range(0, rows, 64):
        section = slice(start, start + 64)
        groups = weight[section].float().reshape(-1, cols // GROUP_SIZE, GROUP_SIZE)
        absmax = groups.abs().amax(dim=-1)
        scale = (absmax / 7).to(torch.bfloat16)
        scale[scale == 0] = 1
        scales[section] = scale
        codes = (groups / scale.float().unsqueeze(-1)).round().clamp(-7, 7).int() + 8
        packed[section] = (codes.reshape(-1, cols // 8, 8) << shifts).sum(-1, dtype=torch.int32)
    return {"weight_packed": packed, "weight_scale": scales, "weight_shape": torch.tensor(weight.shape)}


def convert(source, destination):
    config = json.loads((source / "config.json").read_text())
    if config.get("model_type") != "qwen3_vl" or config.get("quantization_config"):
        raise ValueError("Expected an unquantized Qwen3-VL checkpoint")
    index = json.loads((source / "model.safetensors.index.json").read_text())["weight_map"]
    targets = {
        f"model.language_model.layers.{layer}.{projection}.weight"
        for layer in range(config["text_config"]["num_hidden_layers"])
        for projection in PROJECTIONS
    }
    if not targets or not targets.issubset(index):
        raise ValueError("Checkpoint is missing expected decoder projections")
    if destination.exists() or destination.is_relative_to(source):
        raise ValueError("Choose a new output directory outside the source checkpoint")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / "checkpoint"
        stage.mkdir()
        output_map = {}
        input_bytes = output_bytes = 0
        for shard in sorted(set(index.values())):
            print(f"Converting {shard}", flush=True)
            state = {}
            with safe_open(source / shard, framework="pt", device="cpu") as tensors:
                if set(tensors.keys()) != {k for k, v in index.items() if v == shard}:
                    raise ValueError(f"Index mismatch in {shard}")
                for name in tensors.keys():
                    tensor = tensors.get_tensor(name)
                    input_bytes += tensor.nbytes
                    if name in targets:
                        for suffix, value in pack_weight(tensor).items():
                            state[name.removesuffix("weight") + suffix] = value
                    else:
                        state[name] = tensor
                save_file(state, stage / shard, metadata={"format": "pt"})
            output_bytes += sum(v.nbytes for v in state.values())
            output_map.update(dict.fromkeys(state, shard))
            del state
        for file in source.iterdir():
            if file.is_file() and file.suffix in {".json", ".txt", ".jinja", ".model"}:
                if file.name not in {"model.safetensors.index.json", "config.json"}:
                    shutil.copyfile(file, stage / file.name)
        config["quantization_config"] = {
            "quant_method": "compressed-tensors", "format": "pack-quantized",
            "quantization_status": "compressed",
            "ignore": [r"re:.*visual\..*", r"re:.*lm_head$"],
            "config_groups": {"group_0": {
                "targets": ["Linear"], "input_activations": None, "output_activations": None,
                "weights": {"num_bits": 4, "type": "int", "symmetric": True,
                            "strategy": "group", "group_size": GROUP_SIZE, "dynamic": False},
            }},
        }
        (stage / "config.json").write_text(json.dumps(config, indent=2) + "\n")
        out_index = {"metadata": {"total_size": output_bytes}, "weight_map": output_map}
        (stage / "model.safetensors.index.json").write_text(json.dumps(out_index, indent=2) + "\n")
        manifest = {"method": "symmetric round-to-nearest W4A16", "group_size": GROUP_SIZE,
                    "converted_matrices": len(targets), "input_tensor_bytes": input_bytes,
                    "output_tensor_bytes": output_bytes, "source_path": str(source)}
        (stage / "quantization_report.json").write_text(json.dumps(manifest, indent=2) + "\n")
        stage.rename(destination)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Local model directory used for the BF16 control")
    parser.add_argument("destination", type=Path, help="New checkpoint directory")
    args = parser.parse_args()
    convert(args.source.resolve(), args.destination.resolve())
