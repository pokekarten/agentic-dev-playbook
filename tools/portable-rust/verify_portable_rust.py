#!/usr/bin/env python3
"""Check an Actions Rust toolchain artifact before unpacking or executing it."""
import argparse
import gzip
import hashlib
import json
import re
import tarfile
import tempfile
import zipfile
import zlib
from pathlib import Path, PurePosixPath

PLATFORM = "x86_64-unknown-linux-gnu"
LIMIT = 384 * 1024**2
TAR_LIMIT = 1024**3
MANIFEST = "portable-rust-versions.txt"
CHECKSUM = "portable-rust.sha256"
PREFIX = "opt/portable-rust"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def verify(path, expected, version):
    require(re.fullmatch(r"[a-f0-9]{64}", expected), "invalid expected SHA-256")
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), "invalid version")
    path = Path(path)
    name = f"portable-rust-{version}-linux-x86_64.tar.gz"
    with path.open("rb") as outer:
        outer.seek(0, 2)
        require(outer.tell() <= LIMIT, "oversized artifact ZIP")
        outer.seek(0)
        require(hashlib.file_digest(outer, "sha256").hexdigest() == expected, "ZIP SHA-256 mismatch")
        outer.seek(0)
        with zipfile.ZipFile(outer) as archive, tempfile.TemporaryFile() as copy:
            infos = archive.infolist()
            require(len(infos) == 3 and {i.filename for i in infos} == {MANIFEST, CHECKSUM, name},
                    "unexpected or duplicate ZIP members")
            for filename in (MANIFEST, CHECKSUM):
                require(archive.getinfo(filename).file_size <= 8192, "oversized metadata")
            require(archive.getinfo(name).file_size <= LIMIT, "oversized tarball")
            mt = archive.read(MANIFEST).decode("ascii").splitlines()
            require(mt and mt[0].startswith(f"rustc {version} ") and
                    [s for s in mt if s.startswith("host:")] == [f"host: {PLATFORM}"] and
                    sum(s.startswith(f"cargo {version} ") for s in mt) == 1 and
                    mt[-1] == "x86_64", "version or platform mismatch")
            checksum = archive.read(CHECKSUM).decode("ascii")
            match = re.fullmatch(r"([a-f0-9]{64})  " + re.escape(name) + r"\n", checksum)
            require(match, "checksum manifest does not bind the tarball")
            dig = hashlib.sha256()
            with archive.open(name) as packed:
                while data := packed.read(1024**2):
                    dig.update(data)
                    copy.write(data)
            require(dig.hexdigest() == match[1], "tarball SHA-256 mismatch")
            copy.seek(0)
            return inspect_tar(copy) | {"tar_sha256": dig.hexdigest(), "zip_sha256": expected,
                                        "version": version, "target": PLATFORM}

def inspect_tar(copy):
    members = {}
    total = 0
    with gzip.GzipFile(fileobj=copy) as gunzip, tarfile.open(fileobj=gunzip, mode="r|") as archive:
        for m in archive:
            parts = m.name.split("/")
            require(len(members) < 5000 and m.name not in members and
                    all(p not in ("", ".", "..") and "\\" not in p for p in parts) and
                    (m.name == PREFIX or m.name.startswith(PREFIX + "/")),
                    "unexpected, unsafe or duplicate tar path")
            require(m.isdir() or (m.type in (tarfile.REGTYPE, tarfile.AREGTYPE) and not m.sparse),
                    "unsupported tar member type")
            require(not (m.mode & 0o7000) and m.size >= 0 and (m.isfile() or not m.size),
                    "unsafe tar metadata")
            total += m.size
            require(total <= TAR_LIMIT, "oversized unpacked tarball")
            members[m.name] = (m.isdir(), m.mode)
            if m.name in {f"{PREFIX}/bin/{exe}" for exe in ("rustc", "cargo")}:
                require(m.isfile() and m.mode & 0o100, "tool is not an executable file")
                header = archive.extractfile(m).read(20)
                require(len(header) == 20 and header[:6] == b"\x7fELF\x02\x01" and
                        header[18:20] == b"\x3e\x00", "tool is not Linux x86-64 ELF")
        require(PREFIX in members and members[PREFIX][0], "missing toolchain prefix")
        require(all(f"{PREFIX}/bin/{exe}" in members for exe in ("rustc", "cargo")),
                "missing compiler or Cargo")
        for path in members:
            for parent in PurePosixPath(path).parents:
                if str(parent).startswith(PREFIX):
                    require(members.get(str(parent), (False,))[0], "non-directory or missing parent")
        # tarfile stops at its terminator; consume remaining padding and verify gzip trailer.
        tail_bytes = 0
        while data := gunzip.read(1024**2):
            tail_bytes += len(data)
            require(tail_bytes <= 1024**2, "oversized tar padding")
            require(not any(data), "unexpected data after tar terminator")
    return {"members": len(members), "unpacked_file_bytes": total}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    parser.add_argument("--expected-zip-sha256", required=True,
                        help="independent GitHub Actions artifact digest, without sha256: prefix")
    parser.add_argument("--rust-version", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.zip, args.expected_zip_sha256, args.rust_version), sort_keys=True))
    except (ValueError, OSError, EOFError, zlib.error, zipfile.BadZipFile, tarfile.TarError) as err:
        parser.exit(1, f"Artifact rejected: {err}\n")

if __name__ == "__main__":
    main()
