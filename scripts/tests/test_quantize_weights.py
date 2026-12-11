"""CPU regression checks for the on-disk format consumed by vLLM."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quantize_weights import PROJECTIONS, convert, pack_weight


class QuantizationTest(unittest.TestCase):
    def test_signed_nibble_order_and_zero_groups(self):
        row = torch.tensor([-7, -6, -5, -4, -3, -2, -1, 0] * 16 + [0] * 128, dtype=torch.bfloat16)
        packed = pack_weight(row.reshape(1, -1))
        self.assertEqual(packed["weight_packed"][0, 0].item() & 0xffffffff, 0x87654321)
        self.assertEqual(packed["weight_packed"][0, -1].item() & 0xffffffff, 0x88888888)
        self.assertEqual(packed["weight_scale"].tolist(), [[1., 1.]])
        self.assertEqual(packed["weight_shape"].tolist(), [1, 256])

    def test_shard_conversion_and_atomic_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "base"
            source.mkdir()
            output = Path(tmp) / "w4"
            config = {"model_type": "qwen3_vl", "text_config": {"num_hidden_layers": 1}}
            (source / "config.json").write_text(json.dumps(config))
            (source / "chat_template.json").write_text('{"chat_template":"fixture"}')
            lang = {f"model.language_model.layers.0.{p}.weight": torch.ones(3, 128, dtype=torch.bfloat16)
                    for p in PROJECTIONS}
            vision = {"model.visual.proj.weight": torch.arange(128, dtype=torch.bfloat16)}
            index = {}
            for shard, tensors in (("a.safetensors", lang), ("b.safetensors", vision)):
                save_file(tensors, source / shard)
                index.update(dict.fromkeys(tensors, shard))
            (source / "model.safetensors.index.json").write_text(json.dumps({"weight_map": index}))
            convert(source, output)
            self.assertTrue(torch.equal(load_file(output / "b.safetensors")[next(iter(vision))], next(iter(vision.values()))))
            actual = {**load_file(output / "a.safetensors"), **load_file(output / "b.safetensors")}
            output_index = json.loads((output / "model.safetensors.index.json").read_text())
            self.assertEqual(set(actual), set(output_index["weight_map"]))
            self.assertEqual(sum(t.nbytes for t in actual.values()), output_index["metadata"]["total_size"])
            self.assertEqual((source / "chat_template.json").read_bytes(), (output / "chat_template.json").read_bytes())
            self.assertEqual(len(actual), 7 * 3 + 1)
            with self.assertRaises(ValueError):
                convert(source, output)
            lang[next(iter(lang))] = torch.zeros(3, 128)
            save_file(lang, source / "a.safetensors")
            broken = Path(tmp) / "broken"
            with self.assertRaises(ValueError):
                convert(source, broken)
            self.assertFalse(broken.exists())
