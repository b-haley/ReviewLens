"""Assemble the local ReviewLens v4 bundle from the existing v1–v3 releases."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from safetensors.torch import load_file, save_file

from ml.inference import load_bundle
from ml.models.absa import file_hash


def _read_manifest(folder):
    return json.loads((folder / "manifest.json").read_text(encoding="utf-8"))


def _weights(folder, filename, digest):
    path = folder / filename
    if file_hash(path) != digest:
        raise ValueError(f"{folder.name}: checksum mismatch for {filename}")
    return load_file(path)


def assemble(models: Path) -> Path:
    v1, v2, v3 = (models / name for name in (
        "wb-absa-v1", "wb-absa-v2", "wb-absa-delivery-v3",
    ))
    destination = models / "wb-absa-v4"
    if destination.exists():
        raise FileExistsError(destination)
    first, second, third = map(_read_manifest, (v1, v2, v3))
    for key in ("checkpoint_version", "schema_version", "base", "labels",
                "binary_positive_logit", "encoder_tail_sha256"):
        if first[key] != second[key] or first[key] != third[key]:
            raise ValueError(f"incompatible release manifests: {key}")
    for key in ("encoder_layers", "max_length"):
        if len({release["config"][key] for release in (first, second, third)}) != 1:
            raise ValueError(f"incompatible release configurations: {key}")
    heads = _weights(v1, "heads.safetensors", first["checkpoint_sha256"])
    newer_heads = _weights(v2, "heads.safetensors", second["checkpoint_sha256"])
    cascade = third["delivery_cascade"]
    cascade_weights = _weights(v3, "delivery_cascade.safetensors", cascade["sha256"])
    for key in ("weight", "bias"):
        heads[f"size.{key}"] = newer_heads[f"size.{key}"]
    advisory = {f"alternative.{key}": newer_heads[f"delivery.{key}"] for key in ("weight", "bias")}
    advisory.update({f"mention.{key}": cascade_weights[f"mention.{key}"] for key in ("weight", "bias")})

    with TemporaryDirectory(prefix=".absa-v4-", dir=models) as temp:
        stage = Path(temp) / "bundle"
        shutil.copytree(v1 / "base", stage / "base")
        for filename in ("encoder_tail.safetensors", "LICENSE-BASE.txt", "LICENSE-WB-DATA.txt"):
            shutil.copyfile(v1 / filename, stage / filename)
        heads_path, advisory_path = (stage / name for name in (
            "heads.safetensors", "delivery_advisory.safetensors",
        ))
        save_file(heads, heads_path)
        save_file(advisory, advisory_path)
        manifest = {key: first[key] for key in (
            "checkpoint_version", "schema_version", "base", "labels", "binary_positive_logit",
            "encoder_tail_sha256", "versions", "config",
        )}
        manifest.update({
            "model_version": destination.name,
            "scope": "local_noncommercial_pilot",
            "checkpoint_sha256": file_hash(heads_path),
            "delivery_advisory": {"sha256": file_hash(advisory_path), "threshold": cascade["threshold"]},
            "components": {"encoder_and_other_heads": v1.name, "size": v2.name,
                           "delivery_alternative": v2.name, "delivery_mention": v3.name},
            "source_manifest_sha256": {folder.name: file_hash(folder / "manifest.json")
                                       for folder in (v1, v2, v3)},
        })
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        load_bundle(stage)
        stage.rename(destination)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path, help="directory with the three prior bundles")
    print(assemble(parser.parse_args().models))
