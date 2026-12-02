"""Leaf-model preprocessing without torch: an exact PIL + numpy copy of the transform the Verdex model was evaluated with
(torchvision Resize(int(size*1.14)) -> CenterCrop(size) -> ToTensor -> Normalize(ImageNet)).
scripts/export_leaf_onnx.py checks it against torchvision on every image it tests."""
from __future__ import annotations

import io

import numpy as np

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def preprocess(image_bytes: bytes, size: int = 224) -> np.ndarray:
    """JPEG/PNG bytes -> float32 array (1, 3, size, size)."""
    from PIL import Image

    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size
    target = int(size * 1.14)
    # torchvision: the shorter side becomes `target`, the longer side int(target * long / short)
    if w <= h:
        nw, nh = target, int(target * h / w)
    else:
        nw, nh = int(target * w / h), target
    if (nw, nh) != (w, h):
        img = img.resize((nw, nh), Image.BILINEAR)
    top, left = int(round((nh - size) / 2.0)), int(round((nw - size) / 2.0))
    img = img.crop((left, top, left + size, top + size))
    x = np.asarray(img, dtype=np.float32) / 255.0
    x = (x - MEAN) / STD
    return np.ascontiguousarray(x.transpose(2, 0, 1)[None])
