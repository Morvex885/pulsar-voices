"""Проверки распаковки с подписанным в Git перечнем и отдельной суммой архива."""

import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import prepare


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "archive.tar.gz"
        self.dest = self.root / "out"
        model = patch.object(prepare, "MODEL", {"files": {}})
        model.start()
        self.addCleanup(model.stop)

    def bundle(self, *files):
        with tarfile.open(self.path, "w:gz") as archive:
            for name, kind, body in files:
                info = tarfile.TarInfo(name)
                info.type = kind
                if kind in (tarfile.LNKTYPE, tarfile.SYMTYPE):
                    info.linkname = "../outside"
                info.size = len(body)
                archive.addfile(info, io.BytesIO(body))
        return prepare.digest(self.path)

    valid = ("manifest.json", tarfile.REGTYPE, prepare.MANIFEST)

    def test_hash_before_unpack(self):
        self.bundle(self.valid)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            prepare.unpack(self.path, "0" * 64, self.dest)
        self.assertFalse(self.dest.exists())

    def test_invalid_tar(self):
        for entry in (
            (),
            (self.valid, self.valid),
            (("../outside", tarfile.REGTYPE, b"x"),),
            ((str(self.root / "outside"), tarfile.REGTYPE, b"x"),),
            (("manifest.json", tarfile.SYMTYPE, prepare.MANIFEST),),
            (("manifest.json", tarfile.LNKTYPE, prepare.MANIFEST),),
            (("manifest.json", tarfile.REGTYPE, b"x" * len(prepare.MANIFEST)),),
            (("manifest.json", tarfile.REGTYPE, b"short"),),
            (self.valid, ("extra", tarfile.REGTYPE, b"extra")),
        ):
            checksum = self.bundle(*entry)
            with self.subTest(checksum=checksum), self.assertRaises(ValueError):
                prepare.unpack(self.path, checksum, self.root / checksum)
            self.assertFalse((self.root / "outside").exists())

    def test_destination_must_be_new(self):
        checksum = self.bundle(self.valid)
        prepare.unpack(self.path, checksum, self.dest)
        self.assertEqual((self.dest / "manifest.json").read_bytes(), prepare.MANIFEST)
        with self.assertRaises(FileExistsError):
            prepare.unpack(self.path, checksum, self.dest)
