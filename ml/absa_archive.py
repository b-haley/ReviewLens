"""Package, install and check the offline WB ABSA v4 bundle."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

BUNDLE = "wb-absa-v4"
INDEX = "SHA256.json"
CARD = "MODEL_CARD.md"
FILES = (
    "manifest.json", "heads.safetensors", "encoder_tail.safetensors",
    "delivery_advisory.safetensors", "LICENSE-BASE.txt", "LICENSE-WB-DATA.txt",
    "base/config.json", "base/model.safetensors", "base/tokenizer.json",
    "base/tokenizer_config.json", "base/special_tokens_map.json", CARD,
)
MAX_BYTES = 512 * 1024**2


def digest_file(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def pack(bundle: Path, output: Path, card: Path) -> None:
    files = {name: (card if name == CARD else bundle / name) for name in FILES}
    checksums = {name: digest_file(path) for name, path in files.items()}
    if sum(path.stat().st_size for path in files.values()) > MAX_BYTES:
        raise ValueError("Bundle exceeds the archive size limit.")
    output.parent.mkdir(exist_ok=True, parents=True)
    if output.exists():
        raise FileExistsError(output)
    with TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / output.name
        with ZipFile(staged, "w", compression=ZIP_DEFLATED, compresslevel=1) as archive:
            for name, path in files.items():
                archive.write(path, f"{BUNDLE}/{name}")
            archive.writestr(f"{BUNDLE}/{INDEX}", json.dumps(checksums, indent=2) + "\n")
        staged.rename(output)
    print(f"{digest_file(output)}  {output.name}")


def install(source: Path, models: Path, *, check_inference: bool = False) -> Path:
    target = models / BUNDLE
    if target.exists():
        raise FileExistsError(target)
    with ZipFile(source) as archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        expected = {f"{BUNDLE}/{name}" for name in (*FILES, INDEX)}
        if names != expected or len(entries) != len(expected):
            raise ValueError("Unexpected archive entries.")
        if sum(entry.file_size for entry in entries) > MAX_BYTES:
            raise ValueError("Archive exceeds the unpacked size limit.")
        index = f"{BUNDLE}/{INDEX}"
        if archive.getinfo(index).file_size > 8192:
            raise ValueError("Invalid archive checksum index.")
        checksums = json.loads(archive.read(index))
        if not isinstance(checksums, dict) or set(checksums) != set(FILES):
            raise ValueError("Invalid archive checksum index.")
        models.mkdir(exist_ok=True, parents=True)
        with TemporaryDirectory(dir=models) as temp:
            staged = Path(temp) / BUNDLE
            for name in FILES:
                path = staged / name
                path.parent.mkdir(exist_ok=True, parents=True)
                with archive.open(f"{BUNDLE}/{name}") as entry, path.open("xb") as file:
                    shutil.copyfileobj(entry, file, length=1024**2)
                if digest_file(path) != checksums[name]:
                    raise ValueError(f"Incorrect checksum for {name}.")
            if check_inference:
                smoke(staged)
            staged.rename(target)
    print(f"Installed {target}")
    return target


def verify(source: Path, bundle: Path | None = None) -> None:
    with TemporaryDirectory() as temp:
        extracted = install(source, Path(temp))
        if bundle is not None:
            for name in FILES:
                if name == CARD:
                    continue
                if digest_file(extracted / name) != digest_file(bundle / name):
                    raise ValueError(f"Archive differs from local bundle: {name}")
    print(f"Verified SHA256: {digest_file(source)}  {source.name}")


def smoke(bundle: Path) -> None:
    from ml.inference import classify_batch, load_bundle

    tokenizer, model, config = load_bundle(bundle)
    reviews = ["Ткань хорошая, но вещь маломерит.", "Доставка вовремя, коробка целая."]
    predictions = classify_batch(reviews, tokenizer, model, config["max_length"])
    if len(predictions) != len(reviews) or any(row["status"] != "scored" for row in predictions):
        raise RuntimeError("ABSA inference smoke failed.")
    print(f"ABSA CPU smoke OK: {len(predictions)} reviews.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    pack_args = subcommands.add_parser("pack")
    pack_args.add_argument("bundle", type=Path)
    pack_args.add_argument("output", type=Path)
    pack_args.add_argument("--card", type=Path, default=Path("docs/MODEL_CARD.md"))
    install_args = subcommands.add_parser("install")
    install_args.add_argument("archive", type=Path)
    install_args.add_argument("--models", type=Path, default=Path("data/models"))
    install_args.add_argument("--check-inference", action="store_true")
    verify_args = subcommands.add_parser("verify")
    verify_args.add_argument("archive", type=Path)
    verify_args.add_argument("--bundle", type=Path)
    smoke_args = subcommands.add_parser("smoke")
    smoke_args.add_argument("bundle", type=Path)
    args = parser.parse_args()
    if args.command == "pack":
        pack(args.bundle, args.output, args.card)
    elif args.command == "install":
        install(args.archive, args.models, check_inference=args.check_inference)
    elif args.command == "verify":
        verify(args.archive, args.bundle)
    else:
        smoke(args.bundle)


if __name__ == "__main__":
    main()
