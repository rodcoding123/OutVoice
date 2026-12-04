"""Install or verify OutVoice's pinned model files with Python 3.11+."""

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import stat
import sys
import tarfile
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import zipfile


SCRIPT_DIR = Path(__file__).resolve().parent
CHUNK_SIZE = 1024 * 1024


def installed(path, expected):
    if not path.is_file():
        return False
    variants = [expected]
    if "also_accept_installed" in expected:
        # Known copies of three license texts have different line wrapping or
        # punctuation. Every model, DLL and executable has exactly one digest.
        variants.append(expected["also_accept_installed"])
    size = path.stat().st_size
    digests = {item["sha256"] for item in variants if item["bytes"] == size}
    if not digests:
        return False
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() in digests


def copy_verified(source, target, expected, progress=None):
    digest = hashlib.sha256()
    size = 0
    last = 0.
    with target.open("xb") as output:
        while chunk := source.read(CHUNK_SIZE):
            size += len(chunk)
            if size > expected["bytes"]:
                raise ValueError(f"Download exceeds the pinned size: {target.name}")
            digest.update(chunk)
            output.write(chunk)
            if progress and time.monotonic() - last >= .7:
                progress(size, expected["bytes"])
                last = time.monotonic()
    if size != expected["bytes"] or digest.hexdigest() != expected["sha256"]:
        raise ValueError(f"Size or SHA-256 mismatch: {expected.get('path', target.name)}")


def download(asset, target, progress=False):
    url = asset["url"]
    print(f"Downloading {url.rsplit('/', 1)[-1]} ({asset['bytes']:,} bytes)", flush=True)
    if urlsplit(url).scheme != "https":
        raise ValueError("Model sources must use HTTPS")
    request = Request(url, headers={"User-Agent": "OutVoice-model-installer"})
    with urlopen(request, timeout=90) as response:
        if urlsplit(response.geturl()).scheme != "https":
            raise ValueError("The download redirected away from HTTPS")
        def report(received, total):
            print(json.dumps({"file": urlsplit(url).path.rsplit("/", 1)[-1],
                              "received": received, "total": total}), flush=True)
        copy_verified(response, target, asset, report if progress else None)


def extract_members(archive, kind, pending, stage):
    # Only the manifest supplies destination paths. Archive paths are lookup
    # keys, and archive symlinks, hard links and other special files never run.
    wanted = {entry["member"]: entry for entry in pending}

    def save(name, source):
        entry = wanted.pop(name)
        target = destination(stage, entry["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        with source:
            copy_verified(source, target, entry)

    if kind == "zip":
        with zipfile.ZipFile(archive) as zipped:
            for info in zipped.infolist():
                if info.filename in wanted:
                    if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16):
                        raise ValueError(f"Expected a regular file: {info.filename}")
                    save(info.filename, zipped.open(info))
    elif kind == "tar.bz2":
        # Stream the compressed tar once, even for the large Parakeet encoder.
        with tarfile.open(archive, "r|bz2", bufsize=CHUNK_SIZE) as tar:
            for info in tar:
                if info.name in wanted:
                    if not info.isfile():
                        raise ValueError(f"Expected a regular file: {info.name}")
                    save(info.name, tar.extractfile(info))
    else:
        raise ValueError(f"Unknown archive type: {kind}")
    if wanted:
        raise ValueError(f"Missing archive members: {', '.join(sorted(wanted))}")


def destination(root, relative):
    parts = relative.split("/")
    if any(part in ("", ".", "..") for part in parts) or "\\" in relative or ":" in relative:
        raise ValueError(f"Invalid model path: {relative}")
    target = root.joinpath(*parts)
    if not target.resolve().is_relative_to(root):
        raise ValueError(f"Model path leaves the destination directory: {relative}")
    return target


def run(args):
    root = args.dest.resolve()
    assets = json.loads((SCRIPT_DIR / "models.lock.json").read_text(encoding="utf-8"))
    bundles = set(args.bundle or ["all"])
    count = 0
    problems = 0
    for asset in assets:
        if asset["bundle"] not in bundles and not ("all" in bundles and asset["bundle"] != "summary"):
            continue
        entries = asset.get("files", [asset])
        pending = []
        for entry in entries:
            target = destination(root, entry["path"])
            if not installed(target, entry):
                pending.append(entry)
                if args.verify_only:
                    print(f"Missing or invalid: {entry['path']}", file=sys.stderr)
        count += len(entries)
        if not pending:
            continue
        if args.verify_only:
            problems += len(pending)
            continue
        root.mkdir(parents=True, exist_ok=True)
        # Use the destination volume so each replacement is atomic. A failed
        # download or archive verification leaves existing files in place.
        with tempfile.TemporaryDirectory(prefix=".outvoice-", dir=root) as temp:
            stage = Path(temp)
            blob = stage / "download"
            download(asset, blob, args.progress)
            if "archive" in asset:
                if args.progress:
                    print("Extraindo e verificando os arquivos do modelo…", flush=True)
                extract_members(blob, asset["archive"], pending, stage)
            for entry in pending:
                target = destination(root, entry["path"])
                target.parent.mkdir(parents=True, exist_ok=True)
                staged = stage / entry["path"] if "archive" in asset else blob
                os.replace(staged, target)
    print(f"{count - problems}/{count} model files and notices verified in {root}", flush=True)
    return int(bool(problems))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=SCRIPT_DIR.parent / "modelos",
                        help="installation directory (default: modelos/ in the checkout)")
    parser.add_argument("--bundle", action="append", choices=["core", "english", "nemotron", "summary", "all"],
                        help="repeat to combine; 'all' installs the voice models, excluding optional 'summary'")
    parser.add_argument("--verify-only", action="store_true",
                        help="verify installed files offline without changing them")
    parser.add_argument("--progress", action="store_true", help="print download progress as JSON lines")
    args = parser.parse_args()
    try:
        if args.verify_only or sys.platform != "win32":
            return run(args)
        import msvcrt
        args.dest.mkdir(parents=True, exist_ok=True)
        with (args.dest / ".install.lock").open("a+b") as lock:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise ValueError("Outro processo já está instalando modelos nesta pasta.") from None
            return run(args)
    except (OSError, EOFError, ValueError, http.client.HTTPException,
            tarfile.TarError, zipfile.BadZipFile) as error:
        print(f"Model setup failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
