from contextlib import redirect_stdout, redirect_stderr
import hashlib
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from verify_transport import Pin, main, read_metadata, reconstruct, verify_existing


def sha(b):
    return hashlib.sha256(b).hexdigest()


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.parts = (b"GGUF", b"abcd", b"ef")
        self.raw = b"".join(self.parts)
        self.pin = Pin("synthetic/public", "test", sha(self.raw), len(self.raw), 4, "test")
        self.out = self.root / "model.gguf"
        self.metadata()
        for name, value in reversed(tuple(zip(self.pin.names(), self.parts))):
            self.zip(f"smollm3-q4-{name}.zip", {name: value})

    def zip(self, name, values):
        with zipfile.ZipFile(self.root / name, "w") as z:
            for k, v in values.items():
                z.writestr(k, v)

    def metadata(self, parts=None, origin_sha=None):
        pin = self.pin
        parts = self.parts if parts is None else parts
        self.zip("smollm3-q4-metadata.zip", {
            "origin.txt": "\n".join([pin.repo, pin.revision, origin_sha or pin.sha256,
                                      str(pin.byte_count), pin.license]) + "\n",
            "SHA256SUMS": "".join(f"{sha(p)}  {n}\n" for n,p in zip(pin.names(),parts)),
            "README.md": "synthetic note",
        })

    def verify(self):
        return reconstruct(self.root, self.out, self.pin)

    def test_exact_reassembly_and_no_overwrite(self):
        self.assertEqual(self.verify(), {"bytes": len(self.raw), "sha256": self.pin.sha256, "parts": 3})
        self.assertEqual(self.out.read_bytes(), self.raw)
        with self.assertRaises(FileExistsError):
            self.verify()
        self.assertEqual(self.out.read_bytes(), self.raw)

    def test_missing_part_does_not_leave_output(self):
        (self.root / "smollm3-q4-part-01.zip").unlink()
        with self.assertRaises(FileNotFoundError):
            self.verify()
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob("*.partial")))

    def test_wrong_bytes_detected_at_part_boundary(self):
        self.zip("smollm3-q4-part-01.zip", {"part-01": b"efgh"})
        with self.assertRaisesRegex(ValueError, "part-01.*SHA-256"):
            self.verify()
        self.assertFalse(self.out.exists())

    def test_wrong_assemble_fails_even_with_matching_part_manifest(self):
        revised = (self.parts[0], b"efgh", self.parts[2])
        self.zip("smollm3-q4-part-01.zip", {"part-01": revised[1]})
        self.metadata(parts=revised)
        with self.assertRaisesRegex(ValueError, "independently pinned origin"):
            self.verify()
        self.assertFalse(self.out.exists())

    def test_wrong_origin_rejected_without_parts(self):
        self.metadata(origin_sha="1" * 64)
        with self.assertRaisesRegex(ValueError, "pinned public origin"):
            read_metadata(self.root / "smollm3-q4-metadata.zip", self.pin)

    def test_wrong_part_size_stops_before_publish(self):
        self.zip("smollm3-q4-part-02.zip", {"part-02": b"abcdef"})
        with self.assertRaisesRegex(ValueError, "part-02.*size"):
            self.verify()
        self.assertFalse(self.out.exists())

    def test_existing_cache_verifies_without_any_archives(self):
        for file in self.root.glob("*.zip"):
            file.unlink()
        self.out.write_bytes(self.raw)
        stamp = self.out.stat().st_mtime_ns
        out = StringIO()
        with redirect_stdout(out):
            main(["--check-gguf", str(self.out)], pin=self.pin)
        self.assertEqual(json.loads(out.getvalue()), {
            "bytes": len(self.raw), "sha256": self.pin.sha256, "mode": "existing-gguf"})
        self.assertEqual(self.out.stat().st_mtime_ns, stamp)
        self.assertEqual(self.out.read_bytes(), self.raw)

    def test_missing_truncated_and_same_size_wrong_cache_rejected(self):
        with self.assertRaises(FileNotFoundError):
            verify_existing(self.out, self.pin)
        for payload, reason in ((self.raw[:-1], "size"), (self.raw[:-1]+b"0", "payload")):
            with self.subTest(reason=reason):
                self.out.write_bytes(payload)
                with self.assertRaisesRegex(ValueError, reason):
                    verify_existing(self.out, self.pin)
                self.assertEqual(self.out.read_bytes(), payload)

    def test_cache_cli_does_not_accept_reconstruction_arguments(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as result:
            main(["--check-gguf", str(self.out), str(self.root), str(self.out)], pin=self.pin)
        self.assertEqual(result.exception.code, 2)
