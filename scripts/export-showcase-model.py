#!/usr/bin/env python3
"""Export a verified U-Net generation and compare ONNX/PyTorch on development images."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZIP_STORED, ZipFile, ZipInfo

import numpy as np
import onnx
import torch
from graphene_dataset_contract import check, iter_samples
from graphene_model_contract.contract import Argmax, Evaluation, Letterbox, Manifest
from graphene_model_contract.geometry import decide, prepare_letterbox, restore_letterbox, smoke_rgb
from graphene_model_contract.inference import cpu_session
from graphene_model_contract.package import build_package
from graphene_training.config import PREPROCESSING
from graphene_training.model import architecture
from graphene_training.objective import metrics
from graphene_training.storage import file_hash, load_state, run_record, verify_generation


def known(value):
    return {"status": "known", "value": value}


def reported_fraction(name, value, support, definition):
    return {"name": name, "value": value, "unit": "fraction", "support": support, "definition": definition,
            "unavailable_reason": "No pixels in the metric denominator." if value is None else None,
            "support_unknown_reason": None}


def export(run, generation, dataset, output, name):
    torch.set_num_threads(1)
    record = run_record(run)
    source = check(dataset)
    for field in ("dataset_fingerprint", "split_fingerprint"):
        if getattr(source, field) != record["dataset"][field]:
            raise ValueError(f"Export dataset {field} differs from the training run")
    meta, _, path = verify_generation(run, generation)
    checkpoint = file_hash(path / "checkpoint.pt")
    if meta["best_epoch"] != int(generation[6:]):
        raise ValueError("Choose the best completed generation according to validation")
    model = architecture()
    model.load_state_dict(load_state(run, generation)["model"], strict=True)
    model.eval()
    size = record["config"]["input_size"]
    shape = (1, 3, size, size)
    with TemporaryDirectory() as folder:
        graph_path = Path(folder) / "model.onnx"
        torch.onnx.export(model, torch.zeros(shape), graph_path, input_names=["image"],
                          output_names=["logits"], opset_version=17, dynamo=False)
        graph = graph_path.read_bytes()

    graph_sha = sha256(graph).hexdigest()
    identity = str(uuid5(NAMESPACE_URL, f"graphene-showcase-v1:{checkpoint}:{graph_sha}:argmax:{name}"))
    geometry = Letterbox(mode="letterbox", version=1, interpolation="pillow_bilinear")
    decision = Argmax(kind="argmax", ties="lower_id", evidence_ref="evaluation")
    license_status = {"status": "unknown", "reason": "Redistribution terms of laboratory images are not recorded."}
    manifest = Manifest.model_validate_json(json.dumps({
        "schema_version": 1, "model_id": identity, "name": name,
        "model_version": f"{generation}-{checkpoint[:8]}", "architecture": "U-Net / ResNet-18",
        "artifact": {"filename": "model.onnx", "sha256": graph_sha, "size": len(graph), "opset": 17,
                     "ir_version": onnx.load_model_from_string(graph).ir_version},
        "classes": [
            {"id": 0, "name": "background", "color": [0, 0, 0]},
            {"id": 1, "name": "few-layer", "color": [46, 224, 204]},
            {"id": 2, "name": "bulk", "color": [255, 177, 77]},
        ],
        "input": {"name": "image", "color_space": "RGB", "dtype": "float32", "layout": "NCHW", "shape": shape},
        "output": {"name": "logits", "dtype": "float32", "layout": "NCHW", "semantics": "logits", "shape": shape},
        "preprocessing": PREPROCESSING.model_dump(), "geometry": geometry.model_dump(), "decision": decision.model_dump(),
        "provenance": {
            "sources": [{"name": "Laboratory optical micrographs v3", "license": license_status}],
            "dataset_fingerprint": known(source.dataset_fingerprint), "split_fingerprint": known(source.split_fingerprint),
            "checkpoint": known(checkpoint), "checkpoint_selection": known(record["selection"]),
            "run_config": known(json.dumps(record["config"], sort_keys=True)),
            "environment": known(json.dumps(record["environment"], sort_keys=True)),
            "seed": known(str(record["config"]["seed"])),
        },
        "metadata": {"run_fingerprint": record["run_fingerprint"], "generation": generation},
    }))

    session = cpu_session(graph)
    comparisons = []
    confusion = np.zeros((3, 3), dtype=np.int64)

    def compare(rgb, target=None):
        item = prepare_letterbox(rgb, manifest)
        with torch.inference_mode():
            torch_logits = model(torch.from_numpy(item.tensor)).numpy()
        onnx_logits = session.run(["logits"], {"image": item.tensor})[0]
        np.testing.assert_allclose(onnx_logits, torch_logits, rtol=2e-4, atol=2e-4)
        torch_mask = decide(restore_letterbox(torch_logits, item.geometry), manifest)
        onnx_mask = decide(restore_letterbox(onnx_logits, item.geometry), manifest)
        differences = int(np.count_nonzero(torch_mask != onnx_mask))
        if differences / onnx_mask.size > 0.0001:
            raise ValueError("Original-coordinate mask disagreement exceeds 0.01%")
        comparisons.append({
            "role": "synthetic geometry check" if target is None else "validation",
            "image_hw": list(onnx_mask.shape), "mask_pixels": onnx_mask.size,
            "different_mask_pixels": differences,
            "max_abs_logit_difference": float(np.max(np.abs(torch_logits - onnx_logits))),
        })
        if target is not None:
            valid = target != 255
            confusion[:] += np.bincount(target[valid].astype(np.int64) * 3 + onnx_mask[valid],
                                        minlength=9).reshape(3, 3)

    compare(smoke_rgb((size, size)))
    compare(smoke_rgb((size // 2, size)))
    for _, image, truth in iter_samples(dataset, "validation"):
        compare(image, truth)

    scores = metrics(confusion)
    few = scores["classes"][1]
    reported = [
        reported_fraction("Foreground macro Dice", scores["foreground_macro_dice"], int(confusion.sum()),
                          "Mean Dice across few-layer and bulk; annotated development pixels only."),
        reported_fraction("Few-layer Dice", few["dice"], few["support"] + few["predicted_support"],
                          "Twice the intersection divided by summed reference and predicted areas on known pixels."),
        reported_fraction("Few-layer precision", few["precision"], few["predicted_support"],
                          "Correct few-layer pixels divided by few-layer predictions on known pixels."),
        reported_fraction("Few-layer recall", few["recall"], few["support"],
                          "Correct few-layer pixels divided by annotated few-layer pixels."),
    ]
    evaluation = Evaluation.model_validate_json(json.dumps({
        "schema_version": 1, "model_id": identity, "model_sha256": graph_sha, "checkpoint": known(checkpoint),
        "preprocessing": PREPROCESSING.model_dump(), "geometry": geometry.model_dump(), "decision": decision.model_dump(),
        "evidence": {
            "kind": "reported", "source": "Checkpoint-bound ONNX on the four development validation images",
            "dataset_fingerprint": source.dataset_fingerprint, "split_fingerprint": source.split_fingerprint,
            "metrics": reported,
        },
    }))
    checked = build_package(graph, manifest, evaluation)
    stable = BytesIO()
    with ZipFile(BytesIO(checked)) as original, ZipFile(stable, "w", compression=ZIP_STORED) as reproducible:
        for member in original.namelist():
            reproducible.writestr(ZipInfo(member), original.read(member))
    package = stable.getvalue()
    with output.open("xb") as stream:
        stream.write(package)
    return {"model_id": identity, "checkpoint_sha256": checkpoint, "bundle_sha256": sha256(package).hexdigest(),
            "generation": generation, "comparisons": comparisons, "validation": scores}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run", "dataset", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--generation", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.run, args.generation, args.dataset, args.output, args.name), indent=2))
