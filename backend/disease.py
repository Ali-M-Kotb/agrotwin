"""Leaf-disease classifier: the team's trained Verdex model (v2_deit3, DeiT-III small, 8 classes).

Two ways to run the same weights:
  torch  the PyTorch checkpoint from farming_robot/ (timm backbone), used on the laptop when torch + timm are installed.
  onnx   backend/models/leaf/<model>.onnx, exported from that checkpoint by scripts/export_leaf_onnx.py and run with
         onnxruntime. This is what the cloud deployment (Vercel) uses: no torch, about 22 MB, and the export script
         checks it gives the same top-1 answer as PyTorch on every test image it can find (leaf.json → parity).
Preprocessing is the training evaluation transform in both cases (backend/leafprep.py). The energy score lets the
model say "not a leaf I know" instead of guessing.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

from leafprep import preprocess

_NASA = Path(__file__).resolve().parent.parent.parent
ROBOT_DIR = Path(os.environ.get("VERDEX_MODEL_DIR") or next(
    (d for d in (_NASA / "AI" / "farming_robot", _NASA / "farming_robot" / "farming_robot") if d.is_dir()),
    _NASA / "AI" / "farming_robot"))
MODEL_FILE = os.environ.get("VERDEX_MODEL", "v2_deit3.pt")
ONNX_DIR = Path(__file__).resolve().parent / "models" / "leaf"

_model = None
_info: dict = {"loaded": False, "reason": "not tried"}


def _load_torch() -> dict:
    import timm
    import torch
    path = ROBOT_DIR / MODEL_FILE
    if not path.exists():
        raise FileNotFoundError(path)
    ckpt = torch.load(path, map_location="cpu", weights_only=False)
    model = timm.create_model(ckpt["backbone"], pretrained=False, num_classes=len(ckpt["class_names"]))
    model.load_state_dict(ckpt["model"])
    model.eval()
    calib = ROBOT_DIR / (Path(MODEL_FILE).stem + ".calib.json")
    threshold = json.loads(calib.read_text())["energy_threshold"] if calib.exists() else None

    def run(x: np.ndarray) -> np.ndarray:
        with torch.no_grad():
            return model(torch.from_numpy(x))[0].numpy()
    return dict(run=run, info=dict(loaded=True, runtime="torch", file=path.name, backbone=ckpt["backbone"],
                                   size=ckpt["size"], class_names=ckpt["class_names"], energy_threshold=threshold))


def _load_onnx() -> dict:
    import onnxruntime as ort
    meta = json.loads((ONNX_DIR / "leaf.json").read_text())
    sess = ort.InferenceSession(str(ONNX_DIR / meta["file"]), providers=["CPUExecutionProvider"])

    def run(x: np.ndarray) -> np.ndarray:
        return sess.run(None, {"image": x})[0][0]
    return dict(run=run, info=dict(loaded=True, runtime="onnxruntime", file=meta["file"], backbone=meta["backbone"],
                                   size=meta["size"], class_names=meta["class_names"],
                                   energy_threshold=meta["energy_threshold"], parity=meta.get("parity")))


def load() -> dict:
    global _model, _info
    if _model is not None or _info["reason"] != "not tried":
        return _info
    errors = []
    order = (_load_onnx, _load_torch) if os.environ.get("VERDEX_RUNTIME") == "onnx" else (_load_torch, _load_onnx)
    for fn in order:
        try:
            got = fn()
            _model, _info = got["run"], dict(got["info"], reason="ok")
            return _info
        except Exception as exc:  # torch missing, file missing, onnxruntime missing, etc.
            errors.append(f"{fn.__name__[6:]}: {type(exc).__name__}: {exc}")
    _info = dict(loaded=False, reason="; ".join(errors))
    return _info


def classify(image_bytes: bytes) -> dict:
    info = load()
    if not info["loaded"]:
        raise RuntimeError(info["reason"])
    logits = np.asarray(_model(preprocess(image_bytes, int(info["size"]))), dtype=np.float64)
    m = logits.max()
    lse = m + np.log(np.exp(logits - m).sum())
    probs = np.exp(logits - lse)
    energy = float(-lse)
    top = np.argsort(-probs)[:3]
    names = info["class_names"]
    thr = info["energy_threshold"]
    known = True if thr is None else energy <= thr
    return dict(
        label=names[int(top[0])], confidence=float(probs[top[0]]),
        top3=[dict(label=names[int(i)], p=float(probs[i])) for i in top],
        energy=round(energy, 2), known=known, runtime=info["runtime"],
    )
