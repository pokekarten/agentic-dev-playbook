import hashlib
import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from verify_portable_rust import CHECKSUM, MANIFEST, PREFIX, verify


class ArtifactTest(unittest.TestCase):
    def fixture(self, *, bad_platform=False, bad_hash=False, wrong_magic=False,
                extra_header=False, duplicate_file=False, missing_cargo=False):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        path = Path(root.name) / "rust.zip"
        name = "portable-rust-1.99.1-linux-x86_64.tar.gz"
        buff = io.BytesIO()
        with tarfile.open(fileobj=buff, mode="w:gz") as archive:
            for d in (PREFIX, f"{PREFIX}/bin"):
                member = tarfile.TarInfo(d)
                member.type = tarfile.DIRTYPE
                archive.addfile(member)
            executables = ["rustc"] if missing_cargo else ["rustc", "cargo"]
            if duplicate_file:
                executables.append("cargo")
            for exe in executables:
                data = b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00"
                if wrong_magic:
                    data = bytes(20)
                member = tarfile.TarInfo(f"{PREFIX}/bin/{exe}")
                member.size, member.mode = len(data), 0o755
                archive.addfile(member, io.BytesIO(data))
        tar = buff.getvalue()
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(name, tar)
            digest = "0"*64 if bad_hash else hashlib.sha256(tar).hexdigest()
            archive.writestr(CHECKSUM, f"{digest}  {name}\n")
            host = "aarch64-unknown-linux-gnu" if bad_platform else "x86_64-unknown-linux-gnu"
            archive.writestr(MANIFEST, f"rustc 1.99.1 (fixture)\nhost: {host}\ncargo 1.99.1 (fixture)\nx86_64\n")
            if extra_header:
                archive.writestr("extra-metadata.txt", "")
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    def test_valid(self):
        path, digest = self.fixture()
        self.assertEqual(verify(path, digest, "1.99.1")["members"], 4)

    def test_fails_closed(self):
        for option, error in (
            ("bad_platform", "version or platform"),
            ("bad_hash", "tarball SHA-256"),
            ("wrong_magic", "not Linux"),
            ("extra_header", "ZIP members"),
            ("duplicate_file", "tar path"),
            ("missing_cargo", "missing compiler"),
        ):
            with self.subTest(case=option):
                path, digest = self.fixture(**{option: True})
                with self.assertRaisesRegex(ValueError, error):
                    verify(path, digest, "1.99.1")

    def test_external_digest_is_required(self):
        path, _ = self.fixture()
        with self.assertRaisesRegex(ValueError, "ZIP SHA-256"):
            verify(path, "0"*64, "1.99.1")
