"""vLLM plugin that drops near-uniform image blocks from Qwen3-VL's input to the language model.

Inactive unless VPI_PRUNE_STD is set, so installing it changes nothing for ordinary runs.

    VPI_PRUNE_STD=3 bash scripts/serve_vllm_cluster.sh           # keep blocks whose grey-level std >= 3
    VPI_PRUNE_POSITIONS=compact                                  # ablation: pack kept tokens into the first grid slots

Each LLM image token covers one 32x32-pixel block (16x16 patches, merged 2x2). A block is kept when the standard
deviation of its grey levels (0-255, ITU-R 601 luma, computed from the exact pixels the model receives) is at least
VPI_PRUNE_STD. Pruning happens after the vision encoder: kept tokens get exactly the features they would have had,
and the language model sees only those tokens, at their original 2D (M-RoPE) positions. Every image keeps at least
one token.
"""
import os


def register() -> None:
    if os.environ.get("VPI_PRUNE_STD") is None:
        return
    from vllm import ModelRegistry

    ModelRegistry.register_model(
        "Qwen3VLForConditionalGeneration", "vpi_prune.qwen3vl:PrunedQwen3VLForConditionalGeneration"
    )
