"""Download the sentiment models listed in models.json into models/<name>/.

    uv run python scripts/fetch_models.py               every shipped model (cardiff, emotion)
    uv run python scripts/fetch_models.py --all         also the bake-off baseline (sst2)
    uv run python scripts/fetch_models.py sst2 emotion  just these

Files come from the exact Hugging Face revision pinned in models.json and are checked
against the size and SHA-256 recorded there. Safe to run again: files that already match
are skipped, anything that doesn't is downloaded again. Standard library only, so the
Docker build can run it before any packages are installed.
"""

import argparse
import hashlib
import json
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "models.json"
MODELS_DIR = ROOT / "models"
HUGGING_FACE = "https://huggingface.co"
TIMEOUT_S = 60


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def matches(path: Path, spec: dict) -> bool:
    if not path.exists() or path.stat().st_size != spec["size"]:
        return False
    return spec["sha256"] is None or sha256_of(path) == spec["sha256"]


def download(url: str, dest: Path) -> None:
    partial = dest.with_suffix(dest.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "routewise-sentiment-fetch"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out, 1 << 20)
    partial.replace(dest)


def fetch(name: str, model: dict) -> None:
    target = MODELS_DIR / name
    target.mkdir(parents=True, exist_ok=True)
    for local_name, spec in model["files"].items():
        dest = target / local_name
        if matches(dest, spec):
            print(f"  {name}/{local_name}: already there")
            continue
        url = f"{HUGGING_FACE}/{model['repo']}/resolve/{model['revision']}/{spec['path']}"
        print(f"  {name}/{local_name}: downloading {spec['size'] / 1e6:.1f} MB")
        download(url, dest)
        if not matches(dest, spec):
            dest.unlink(missing_ok=True)
            raise SystemExit(f"{name}/{local_name} does not match the size or checksum in models.json")


def main() -> None:
    catalog = json.loads(CATALOG.read_text())
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="*", help=f"models to fetch: {', '.join(catalog)}")
    parser.add_argument("--all", action="store_true", help="every model, including the bake-off baseline")
    args = parser.parse_args()

    unknown = [n for n in args.names if n not in catalog]
    if unknown:
        parser.error(f"unknown model(s): {', '.join(unknown)}")
    names = args.names or [n for n, m in catalog.items() if args.all or m["ship"]]
    for name in names:
        print(f"{name} ({catalog[name]['repo']})")
        fetch(name, catalog[name])
    print("done")


if __name__ == "__main__":
    try:
        main()
    except OSError as exc:  # network errors included
        sys.exit(f"download failed: {exc}")
