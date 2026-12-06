"""Verify the Actions ZIP and its pinned public llama.cpp release without extraction."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import zipfile

ARCHIVE = "llama-b12208-bin-ubuntu-x64.tar.gz"
RELEASE_SHA = "11238a0a937efcd922a524ed14e5bf48f4ddd1d7aefc5035cac491322342eccd"
ORIGIN = b"https://github.com/ggml-org/llama.cpp/attestations/65072510\nb12208\n"
MAX_BYTES = 64 * 1024 * 1024


def digest(stream):
    h = hashlib.sha256()
    remaining = MAX_BYTES
    while block := stream.read(1024 * 1024):
        remaining -= len(block)
        if remaining < 0:
            raise ValueError("archive exceeds the download size limit")
        h.update(block)
    return h.hexdigest()


def verify(path, expected_zip_sha):
    if not re.fullmatch(r"[a-f0-9]{64}", expected_zip_sha):
        raise ValueError("expected GitHub ZIP SHA-256 must be 64 lowercase hex characters")
    with path.open("rb") as stream:
        if digest(stream) != expected_zip_sha:
            raise ValueError("GitHub ZIP SHA-256 mismatch")
        stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            members = z.infolist()
            if len(members) != 2 or {i.orig_filename for i in members} != {ARCHIVE, "origin.txt"}:
                raise ValueError("ZIP must contain exactly the release archive and origin.txt")
            for info in members:
                kind = stat.S_IFMT(info.external_attr >> 16)
                if (kind not in (0, stat.S_IFREG) or info.flag_bits & 1
                        or not 0 < info.file_size <= MAX_BYTES):
                    raise ValueError("unexpected ZIP member type, encryption or size")
            if z.getinfo("origin.txt").file_size != len(ORIGIN) or z.read("origin.txt") != ORIGIN:
                raise ValueError("incorrect upstream origin record")
            with z.open(ARCHIVE) as release:
                if digest(release) != RELEASE_SHA:
                    raise ValueError("upstream release SHA-256 mismatch")
    return {"release": "b12208", "target": "Linux x86_64 CPU",
            "zip_sha256": expected_zip_sha, "release_sha256": RELEASE_SHA}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    parser.add_argument("--zip-sha256", required=True, help="Artifact digest from the Actions API, without sha256:")
    args = parser.parse_args()
    try:
        result = verify(args.zip, args.zip_sha256)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Verification failed: {exc}\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
