from hashlib import sha256
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

import verify


class TransportTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.zip = Path(folder.name) / "artifact.zip"
        self.payload = b"synthetic release bytes"
        self.rows = [(verify.ARCHIVE, self.payload), ("origin.txt", verify.ORIGIN)]
        expected = patch.object(verify, "RELEASE_SHA", sha256(self.payload).hexdigest())
        expected.start()
        self.addCleanup(expected.stop)

    def pack(self, rows):
        with ZipFile(self.zip, "w") as archive:
            for name, value in rows:
                archive.writestr(name, value)
        return sha256(self.zip.read_bytes()).hexdigest()

    def test_exact_package(self):
        self.assertEqual(verify.verify(self.zip, self.pack(self.rows))["release"], "b12208")

    def test_wrong_outer_digest(self):
        self.pack(self.rows)
        with self.assertRaisesRegex(ValueError, "ZIP SHA-256 mismatch"):
            verify.verify(self.zip, "0" * 64)

    def test_wrong_upstream_digest(self):
        digest = self.pack([(verify.ARCHIVE, b"wrong bytes"), self.rows[1]])
        with self.assertRaisesRegex(ValueError, "upstream release SHA-256 mismatch"):
            verify.verify(self.zip, digest)

    def test_wrong_origin(self):
        with self.assertRaisesRegex(ValueError, "incorrect upstream origin"):
            verify.verify(self.zip, self.pack([self.rows[0], ("origin.txt", b"wrong")]))

    def test_extra_or_nested_members(self):
        for rows in (self.rows + [("extra", b"a")], [("../" + verify.ARCHIVE, self.payload), self.rows[1]]):
            with self.subTest(rows=len(rows)), self.assertRaisesRegex(ValueError, "exactly"):
                verify.verify(self.zip, self.pack(rows))

    def test_symlink_member(self):
        origin = ZipInfo("origin.txt")
        origin.create_system = 3
        origin.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaisesRegex(ValueError, "member type"):
            verify.verify(self.zip, self.pack([self.rows[0], (origin, verify.ORIGIN)]))


if __name__ == "__main__":
    unittest.main()
