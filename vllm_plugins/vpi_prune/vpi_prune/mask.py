"""Keep masks for 32x32 image blocks. numpy only, so the evaluation harness can compute the same masks offline."""
import numpy as np

LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)


def block_std_from_pixel_values(pixel_values, image_mean, image_std, merge_size=2, patch_size=16, temporal_patch_size=2):
    """Grey-level std (0-255) of each merged block, from Qwen2-VL-style flattened patches.

    pixel_values: (num_patches, C * T * P * P), rows ordered (t, h/merge, w/merge, merge_h, merge_w), as produced by
    transformers' Qwen2VLImageProcessor(Fast). Returns one value per LLM token, in the same order as the tokens.
    """
    pv = np.asarray(pixel_values, dtype=np.float32)
    n = pv.shape[0]
    pv = pv.reshape(n, 3, temporal_patch_size, patch_size, patch_size)[:, :, 0]
    mean = np.asarray(image_mean, dtype=np.float32)[None, :, None, None]
    std = np.asarray(image_std, dtype=np.float32)[None, :, None, None]
    rgb = (pv * std + mean) * 255.0
    grey = np.tensordot(LUMA, rgb, axes=([0], [1]))  # (n, P, P)
    unit = merge_size * merge_size
    return grey.reshape(n // unit, unit * patch_size * patch_size).std(axis=1)


def block_std_from_image(img, block=32, pixel_dtype=None, image_mean=(0.5, 0.5, 0.5), image_std=(0.5, 0.5, 0.5)):
    """The same statistic straight from an RGB image whose sides are multiples of `block` (no resizing).

    vLLM casts the processor's pixel values to the model dtype before the model (and this plugin) sees them. Pass
    pixel_dtype=np.float16 to reproduce that rounding for an fp16 server; without it, blocks whose std is within a few
    hundredths of the threshold can land on the other side (seen at std >= 1 on the dimmed pop-up pages).
    """
    a = np.asarray(img.convert("RGB"), dtype=np.float32)
    if pixel_dtype is not None:
        mean, std = np.asarray(image_mean, np.float32), np.asarray(image_std, np.float32)
        v = ((a / np.float32(255.0) - mean) / std).astype(pixel_dtype).astype(np.float32)
        a = (v * std + mean) * np.float32(255.0)
    h, w = a.shape[:2]
    assert h % block == 0 and w % block == 0, (h, w)
    grey = a @ LUMA
    return grey.reshape(h // block, block, w // block, block).transpose(0, 2, 1, 3).reshape(-1, block * block).std(axis=1)


def keep_mask(block_std, sizes, threshold):
    """Keep blocks with std >= threshold; every image (a run of `sizes` tokens) keeps at least its first block."""
    keep = np.asarray(block_std) >= threshold
    start = 0
    for s in sizes:
        if s and not keep[start:start + s].any():
            keep[start] = True
        start += s
    return keep
