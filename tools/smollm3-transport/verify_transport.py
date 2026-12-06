"""Reassemble the pinned public SmolLM3 transport without network or execution."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import zipfile


@dataclass(frozen=True)
class Pin:
    repo: str
    revision: str
    sha256: str
    byte_count: int
    part_size: int
    license: str

    def names(self):
        return tuple(f"part-{i:02d}" for i in range((self.byte_count + self.part_size - 1) // self.part_size))


PIN = Pin("ggml-org/SmolLM3-3B-GGUF", "4965cb60b150737b68a0408c36aeefb65078f894",
          "8334b850b7bd46238c16b0c550df2138f0889bf433809008cc17a8b05761863e",
          1915305312, 128 * 1024 * 1024, "Apache-2.0")


def read_metadata(path, pin=PIN):
    with zipfile.ZipFile(path) as z:
        info = z.infolist()
        if len(info) != 3 or {i.filename for i in info} != {"origin.txt", "SHA256SUMS", "README.md"}:
            raise ValueError("unexpected metadata members")
        if any(m.file_size > 64 * 1024 for m in info):
            raise ValueError("oversized metadata member")
        if z.testzip() is not None:
            raise ValueError("invalid metadata CRC")
        origin = z.read("origin.txt").decode("ascii").splitlines()
        if origin != [pin.repo, pin.revision, pin.sha256, str(pin.byte_count), pin.license]:
            raise ValueError("metadata differs from pinned public origin")
        expected = {}
        for line in z.read("SHA256SUMS").decode("ascii").splitlines():
            match = re.fullmatch(r"([a-f0-9]{64})  (part-[0-9]{2})", line)
            if not match or match[2] in expected:
                raise ValueError("invalid or duplicate part checksum line")
            expected[match[2]] = match[1]
        if set(expected) != set(pin.names()):
            raise ValueError("metadata part roster differs from pinned model size")
        return expected


def reconstruct(directory, destination, pin=PIN):
    """Stream exact documented ZIP members, verify and publish without overwrite."""
    directory, destination = Path(directory), Path(destination)
    expected = read_metadata(directory / "smollm3-q4-metadata.zip", pin)
    if destination.exists():
        raise FileExistsError(destination)
    so_far = 0
    full = hashlib.sha256()
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".smollm3-",
                                         suffix=".partial", delete=False) as out:
            temp_name = out.name
            for name in pin.names():
                with zipfile.ZipFile(directory / f"smollm3-q4-{name}.zip") as z:
                    info = z.infolist()
                    expected_bytes = min(pin.part_size, pin.byte_count - so_far)
                    if len(info) != 1 or info[0].filename != name or info[0].file_size != expected_bytes:
                        raise ValueError(f"{name}: unexpected artifact member or size")
                    received = 0
                    part = hashlib.sha256()
                    with z.open(info[0]) as src:
                        while block := src.read(1024 * 1024):
                            received += len(block)
                            part.update(block)
                            full.update(block)
                            out.write(block)
                    if received != expected_bytes or part.hexdigest() != expected[name]:
                        raise ValueError(f"{name}: payload count or SHA-256 mismatch")
                    so_far += received
        if so_far != pin.byte_count or full.hexdigest() != pin.sha256:
            raise ValueError("reassembled payload differs from independently pinned origin")
        os.link(temp_name, destination)
    finally:
        if temp_name is not None:
            Path(temp_name).unlink()
    return {"bytes": so_far, "sha256": full.hexdigest(), "parts": len(expected)}


def verify_existing(path, pin=PIN):
    """Check a cached unarchived model against the publisher pin, read-only."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"cached GGUF file not found: {path}")
    with path.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size != pin.byte_count:
            raise ValueError("cached GGUF size differs from pinned public origin")
        digest = hashlib.sha256()
        seen = 0
        while block := stream.read(1024 * 1024):
            seen += len(block)
            if seen > pin.byte_count:
                raise ValueError("cached GGUF size changed during verification")
            digest.update(block)
    if seen != pin.byte_count or digest.hexdigest() != pin.sha256:
        raise ValueError("cached GGUF payload differs from pinned public origin")
    return {"bytes": seen, "sha256": digest.hexdigest(), "mode": "existing-gguf"}


def main(argv=None, *, pin=PIN):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact_directory", type=Path, nargs="?")
    parser.add_argument("output_gguf", type=Path, nargs="?")
    parser.add_argument("--check-gguf", type=Path,
                        help="verify an existing local file without part ZIPs or a write")
    args = parser.parse_args(argv)
    if args.check_gguf is not None:
        if args.artifact_directory is not None:
            parser.error("--check-gguf cannot be used with reconstruction paths")
        result = verify_existing(args.check_gguf, pin)
    else:
        if args.artifact_directory is None or args.output_gguf is None:
            parser.error("two reconstruction paths or --check-gguf are required")
        result = reconstruct(args.artifact_directory, args.output_gguf, pin)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
