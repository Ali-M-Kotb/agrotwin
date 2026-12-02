"""Export the team's leaf-disease model (Verdex v2_deit3.pt) to ONNX so it runs on the cloud deployment.

Same weights, same preprocessing (Resize 1.14x -> CenterCrop -> ImageNet normalise, as in training), no torch at run
time: backend/disease.py loads the .onnx with onnxruntime when torch is not installed (Vercel).

Run with a Python that has torch + timm (the robot's venv):
    ../AI/farming_robot/.venv/bin/python scripts/export_leaf_onnx.py \
        --ckpt ../AI/farming_robot/v2_deit3.pt --splits ../AI/farming_robot/splits_v2.csv

It writes backend/models/leaf/{v2_deit3.onnx, v2_deit3.int8.onnx, leaf.json} and prints how often the ONNX files agree
with PyTorch on every test/val image still on disk. leaf.json records which file the server should use: the int8 file
only if it agrees with PyTorch on at least 99.5 % of images, otherwise the full-precision file.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from leafprep import preprocess  # noqa: E402  (numpy/PIL copy of the training transform)

OUT = ROOT / "backend" / "models" / "leaf"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--splits", required=True)
    ap.add_argument("--calib", default=None, help="energy threshold json (default: <ckpt>.calib.json)")
    a = ap.parse_args()

    import onnxruntime as ort
    import timm
    import torch
    import torchvision.transforms as T
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from PIL import Image

    ck = torch.load(a.ckpt, map_location="cpu", weights_only=False)
    size, names = int(ck["size"]), list(ck["class_names"])
    model = timm.create_model(ck["backbone"], pretrained=False, num_classes=len(names))
    model.load_state_dict(ck["model"])
    model.eval()

    OUT.mkdir(parents=True, exist_ok=True)
    stem = Path(a.ckpt).stem
    fp32, int8 = OUT / f"{stem}.onnx", OUT / f"{stem}.int8.onnx"
    torch.onnx.export(model, torch.zeros(1, 3, size, size), str(fp32), input_names=["image"], output_names=["logits"],
                      dynamic_axes={"image": {0: "n"}, "logits": {0: "n"}}, opset_version=17, dynamo=False)
    quantize_dynamic(str(fp32), str(int8), weight_type=QuantType.QInt8)

    tf = T.Compose([T.Resize(int(size * 1.14)), T.CenterCrop(size), T.ToTensor(),
                    T.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])])
    s32 = ort.InferenceSession(str(fp32), providers=["CPUExecutionProvider"])
    s8 = ort.InferenceSession(str(int8), providers=["CPUExecutionProvider"])
    base = Path(a.splits).resolve().parent
    rows = [r for r in csv.DictReader(open(a.splits)) if r["split"] in ("test", "val")]
    stats = dict(n=0, prep_max_abs=0.0, fp32_top1=0, int8_top1=0, torch_correct=0, fp32_correct=0, int8_correct=0,
                 fp32_logit_max_abs=0.0, int8_logit_max_abs=0.0)
    for r in rows:
        p = Path(r["path"]) if Path(r["path"]).is_absolute() else base / r["path"]
        if not p.exists():
            continue
        raw = p.read_bytes()
        x_np = preprocess(raw, size)
        x_t = tf(Image.open(p).convert("RGB")).unsqueeze(0)
        stats["prep_max_abs"] = max(stats["prep_max_abs"], float(np.abs(x_np - x_t.numpy()).max()))
        with torch.no_grad():
            lt = model(x_t)[0].numpy()
        l32 = s32.run(None, {"image": x_np})[0][0]
        l8 = s8.run(None, {"image": x_np})[0][0]
        y = names.index(r["class"]) if r["class"] in names else -1
        stats["n"] += 1
        stats["fp32_top1"] += int(l32.argmax() == lt.argmax())
        stats["int8_top1"] += int(l8.argmax() == lt.argmax())
        stats["torch_correct"] += int(lt.argmax() == y)
        stats["fp32_correct"] += int(l32.argmax() == y)
        stats["int8_correct"] += int(l8.argmax() == y)
        stats["fp32_logit_max_abs"] = max(stats["fp32_logit_max_abs"], float(np.abs(l32 - lt).max()))
        stats["int8_logit_max_abs"] = max(stats["int8_logit_max_abs"], float(np.abs(l8 - lt).max()))
    n = max(stats["n"], 1)
    agree8 = stats["int8_top1"] / n
    use = int8.name if agree8 >= 0.995 else fp32.name
    calib = Path(a.calib) if a.calib else Path(a.ckpt).with_suffix(".calib.json")
    thr = json.loads(calib.read_text())["energy_threshold"] if calib.exists() else None
    meta = dict(file=use, source_checkpoint=Path(a.ckpt).name, backbone=ck["backbone"], size=size, class_names=names,
                energy_threshold=thr, preprocessing="Resize(int(size*1.14)) -> CenterCrop(size) -> /255 -> ImageNet mean/std (training eval transform)",
                parity=dict(images=stats["n"], fp32_agrees_with_torch=stats["fp32_top1"] / n, int8_agrees_with_torch=agree8,
                            accuracy_torch=stats["torch_correct"] / n, accuracy_fp32=stats["fp32_correct"] / n,
                            accuracy_int8=stats["int8_correct"] / n, max_preprocessing_diff=stats["prep_max_abs"],
                            max_logit_diff_fp32=stats["fp32_logit_max_abs"], max_logit_diff_int8=stats["int8_logit_max_abs"],
                            note="single-view accuracy on the test/val images still on disk (the PlantVillage/PlantDoc/Kaggle images are not)"),
                sizes_mb={fp32.name: round(fp32.stat().st_size / 1e6, 1), int8.name: round(int8.stat().st_size / 1e6, 1)})
    (OUT / "leaf.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
