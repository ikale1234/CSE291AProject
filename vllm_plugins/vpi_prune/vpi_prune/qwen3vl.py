"""Qwen3-VL with near-uniform image blocks removed from the language model's input. See __init__.py."""
import os
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import torch

from vllm.logger import init_logger
from vllm.model_executor.models.qwen3_vl import (
    Qwen3VLDummyInputsBuilder,
    Qwen3VLForConditionalGeneration,
    Qwen3VLMultiModalProcessor,
    Qwen3VLProcessingInfo,
)
from vllm.multimodal import MULTIMODAL_REGISTRY
from vllm.multimodal.inputs import MultiModalFieldConfig
from vllm.multimodal.processing import PromptReplacement

from .mask import block_std_from_pixel_values, keep_mask

logger = init_logger(__name__)

PRUNE_STD = float(os.environ.get("VPI_PRUNE_STD", "0"))
POSITIONS = os.environ.get("VPI_PRUNE_POSITIONS", "original")
assert POSITIONS in ("original", "compact"), POSITIONS
logger.info("VPI prune plugin active: keep 32x32 blocks with grey std >= %s; positions=%s", PRUNE_STD, POSITIONS)

MASK_KEY = "image_keep_mask"


class PrunedQwen3VLMultiModalProcessor(Qwen3VLMultiModalProcessor):
    def _apply_hf_processor_main(self, prompt, mm_items, hf_processor_mm_kwargs, tokenization_kwargs, *,
                                 enable_hf_prompt_update):
        # The HF processor would expand every image placeholder to the full token count. Always let vLLM apply the
        # placeholders itself (the path the processor cache already uses), so _get_prompt_updates sets the count.
        return super()._apply_hf_processor_main(prompt, mm_items, hf_processor_mm_kwargs, tokenization_kwargs,
                                                enable_hf_prompt_update=False)

    def _call_hf_processor(self, prompt, mm_data, mm_kwargs, tok_kwargs):
        out = super()._call_hf_processor(prompt, mm_data, mm_kwargs, tok_kwargs)
        if "pixel_values" in out and "image_grid_thw" in out:
            ip = self.info.get_image_processor(**mm_kwargs)
            grid = out["image_grid_thw"]
            sizes = (grid.prod(-1) // (ip.merge_size ** 2)).tolist()
            stds = block_std_from_pixel_values(out["pixel_values"].float().numpy(), ip.image_mean, ip.image_std,
                                               ip.merge_size, ip.patch_size, ip.temporal_patch_size)
            out[MASK_KEY] = torch.from_numpy(keep_mask(stds, sizes, PRUNE_STD))
        return out

    def _get_mm_fields_config(self, hf_inputs, hf_processor_mm_kwargs):
        config = dict(super()._get_mm_fields_config(hf_inputs, hf_processor_mm_kwargs))
        grid = hf_inputs.get("image_grid_thw", torch.empty((0, 3)))
        merge = self.info.get_hf_config().vision_config.spatial_merge_size
        config[MASK_KEY] = MultiModalFieldConfig.flat_from_sizes("image", grid.prod(-1) // merge // merge)
        return config

    def _get_prompt_updates(self, mm_items, hf_processor_mm_kwargs: Mapping[str, Any], out_mm_kwargs) -> Sequence:
        updates = list(super()._get_prompt_updates(mm_items, hf_processor_mm_kwargs, out_mm_kwargs))
        hf_processor = self.info.get_hf_processor(**hf_processor_mm_kwargs)
        merge_length = self.info.get_image_processor(**hf_processor_mm_kwargs).merge_size ** 2

        def image_replacement(item_idx: int):
            item = out_mm_kwargs["image"][item_idx]
            if MASK_KEY in item:
                num_tokens = int(item[MASK_KEY].data.sum())
            else:
                num_tokens = int(item["image_grid_thw"].data.prod()) // merge_length
            return [hf_processor.image_token_id] * num_tokens

        assert updates[0].modality == "image"
        updates[0] = PromptReplacement(modality="image", target=hf_processor.image_token, replacement=image_replacement)
        return updates


@MULTIMODAL_REGISTRY.register_processor(
    PrunedQwen3VLMultiModalProcessor, info=Qwen3VLProcessingInfo, dummy_inputs=Qwen3VLDummyInputsBuilder
)
class PrunedQwen3VLForConditionalGeneration(Qwen3VLForConditionalGeneration):
    def embed_multimodal(self, **kwargs: object):
        keep = kwargs.pop(MASK_KEY, None)
        embeddings = super().embed_multimodal(**kwargs)
        if keep is None or embeddings is None:
            return embeddings
        assert kwargs.get("pixel_values_videos") is None, "pruning supports images only"
        if isinstance(keep, (list, tuple)):
            keep = torch.cat([k.reshape(-1) for k in keep])
        keep = keep.reshape(-1).bool()
        grid = kwargs["image_grid_thw"]
        if isinstance(grid, (list, tuple)):
            grid = torch.stack([torch.as_tensor(g).reshape(3) for g in grid])
        merge = self.visual.spatial_merge_size
        sizes = (grid.prod(-1) // merge // merge).tolist()
        masks = keep.split(sizes)
        assert len(masks) == len(embeddings), (len(masks), len(embeddings))
        out = []
        for emb, m in zip(embeddings, masks):
            assert emb.shape[0] == m.shape[0], (emb.shape, m.shape)
            out.append(emb[m.to(emb.device)])  # main + DeepStack features are concatenated along dim 1
        return tuple(out)

    @staticmethod
    def _get_mrope_input_positions(input_tokens, mm_features, config):
        merge = config.vision_config.spatial_merge_size
        chunks, st, next_idx = [], 0, 0
        for feature in sorted(mm_features, key=lambda f: f.mm_position.offset):
            assert feature.modality == "image", "pruning supports images only"
            offset = feature.mm_position.offset
            t, h, w = feature.data["image_grid_thw"].data.tolist()
            gh, gw = h // merge, w // merge
            grid = np.indices((1, gh, gw)).reshape(3, -1)
            if MASK_KEY in feature.data:
                keep = feature.data[MASK_KEY].data.cpu().numpy().astype(bool)
                grid = grid[:, : int(keep.sum())] if POSITIONS == "compact" else grid[:, keep]
            text_len = offset - st
            chunks.append(np.broadcast_to(np.arange(text_len), (3, text_len)) + next_idx)
            base = next_idx + text_len
            chunks.append(grid + base)
            # Text after the image continues where it would after the full image (stock: base + max(gh, gw)).
            next_idx = base + (max(gh, gw) if POSITIONS == "original" else int(grid.max()) + 1)
            st = offset + grid.shape[1]
        if st < len(input_tokens):
            text_len = len(input_tokens) - st
            chunks.append(np.broadcast_to(np.arange(text_len), (3, text_len)) + next_idx)
        positions = np.concatenate(chunks, axis=1).reshape(3, -1)
        delta = int(positions.max() + 1 - len(input_tokens))
        return torch.from_numpy(positions), delta
