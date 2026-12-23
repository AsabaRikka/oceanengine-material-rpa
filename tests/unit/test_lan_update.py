import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts.build_release import build
import src.services.lan_update as u


class Updates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.old, self.new, self.server = (self.base / n for n in ("old", "new", "server"))
        for root in (self.old, self.new):
            (root / u.BROWSER).mkdir(parents=True)
            (root / u.EXE).write_bytes(root.name.encode())
            (root / "_internal/python.dll").write_bytes(b"runtime")
            (root / u.BROWSER / "chrome.exe").write_bytes(b"chrome")
        key = Ed25519PrivateKey.generate()
        pub = key.public_key().public_bytes_raw()
        with patch("scripts.build_release.PUBLIC", pub):
            build(self.new, "2.8.0", self.server, key)
        for mock in (patch.object(u, "PUBLIC", pub), patch.object(u, "SERVER", self.server.as_uri())):
            mock.start()
            self.addCleanup(mock.stop)
        self.messages = []

    def run_check(self, base="2.7.0"):
        return u.switch(self.old, base, self.messages.append)

    def test_incremental_and_offline(self):
        with patch.object(u, "launch", return_value=True) as launch:
            self.assertTrue(self.run_check())
            self.assertIn("复用 browser", self.messages)
            self.assertIn("复用 runtime", self.messages)
            active = self.old / ".updates/2.8.0"
            self.assertEqual((active / u.EXE).read_bytes(), b"new")
            self.assertEqual((self.old / u.EXE).read_bytes(), b"old")
            with patch.object(u, "manifest", side_effect=TimeoutError):
                self.assertTrue(self.run_check())
            launch.assert_called_with(active, "2.8.0")

    def test_bad_signature(self):
        with patch.object(u, "PUBLIC", Ed25519PrivateKey.generate().public_key().public_bytes_raw()):
            self.assertFalse(self.run_check())
            self.assertIn("InvalidSignature", self.messages[-1])

    def test_bad_archive(self):
        for f in self.server.glob("*.zip"):
            f.write_bytes(bytes(f.stat().st_size))
        self.assertFalse(self.run_check())
        self.assertFalse((self.old / ".updates/2.8.0").exists())

    def test_failed_start_keeps_old(self):
        with patch.object(u, "launch", return_value=False):
            self.assertFalse(self.run_check())
        self.assertFalse((self.old / ".updates/active").exists())
        self.assertEqual((self.old / u.EXE).read_bytes(), b"old")

    def test_no_downgrade(self):
        with patch.object(u, "launch") as start:
            for number in ("2.8.0", "2.10.0"):
                self.assertFalse(self.run_check(number))
            start.assert_not_called()

    def test_offline(self):
        with patch.object(u, "manifest", side_effect=TimeoutError):
            self.assertFalse(self.run_check())
        self.assertIn("TimeoutError", self.messages[-1])

    def test_full(self):
        (self.old / "_internal/python.dll").write_bytes(b"old")
        (self.old / u.BROWSER / "chrome.exe").write_bytes(b"old")
        with patch.object(u, "launch", return_value=True):
            self.assertTrue(self.run_check())
        self.assertEqual(sum(m.startswith("下载") for m in self.messages), 3)
