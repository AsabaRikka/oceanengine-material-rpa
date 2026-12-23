import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import scripts.build_release as b
import src.services.lan_update as u
import scripts.publish_release as pub


class Delta(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old, self.new = [self.root / ("OceanEngineMaterialRPA-v"+v) for v in ("2.9.2","2.9.3")]
        common = os.urandom(20000)
        for folder in (self.old,self.new):
            (folder/u.BROWSER).mkdir(parents=True)
            (folder/u.EXE).write_bytes(folder.name.encode())
            (folder/u.BROWSER/"chrome.exe").write_bytes(b"browser")
            (folder/"_internal/core.dll").write_bytes(common)
            (folder/"_internal/lib.dll").write_bytes(folder.name.encode())
        (self.old/"_internal/old.dll").write_bytes(b"old")
        (self.new/"_internal/new.dll").write_bytes(b"new")
        self.server = self.root/"dist/release-2.9.3"
        key = Ed25519PrivateKey.generate()
        for mod in (u,b,pub):
            mock = patch.object(mod,"PUBLIC",key.public_key().public_bytes_raw())
            mock.start()
            self.addCleanup(mock.stop)
        mock = patch.object(u,"SERVER",self.server.as_uri())
        mock.start()
        self.addCleanup(mock.stop)
        b.build(self.new,"2.9.3",self.server,key,b.previous_build(self.new,"2.9.3"))
        self.meta = u.manifest()["parts"]["runtime"]
        self.target = self.old/".updates/2.9.3"
        self.logs = []

    def check(self, launch=True):
        with patch.object(u,"launch",return_value=launch):
            return u.switch(self.old,"2.9.2",self.logs.append)

    def test_changed_added_removed(self):
        self.assertLess(self.meta["delta"]["size"],self.meta["size"])
        (self.server/(self.meta["sha256"]+".zip")).unlink()
        self.assertTrue(self.check())
        self.assertTrue(any("差分" in s for s in self.logs))
        self.assertEqual(u.files(self.target,"runtime"),u.files(self.new,"runtime"))
        self.assertEqual((self.target/"_internal/lib.dll").read_bytes(),self.new.name.encode())
        self.assertTrue((self.old/"_internal/old.dll").exists())

    def test_other_base_full(self):
        (self.old/"_internal/core.dll").write_bytes(b"old base")
        self.assertTrue(self.check())
        self.assertTrue(any(s.startswith("下载 runtime") for s in self.logs))

    def test_invalid_delta(self):
        (self.server/(self.meta["delta"]["sha256"]+".zip")).write_bytes(b"x")
        self.assertFalse(self.check())
        self.assertFalse(self.target.exists())
        self.assertFalse((self.target.parent/"active").exists())

    def test_retry_after_failed_launch(self):
        self.assertFalse(self.check(False))
        self.assertFalse((self.target.parent/"active").exists())
        self.assertTrue(self.check())

    def test_prune(self):
        self.assertTrue(self.check())
        cache = self.target.parent
        unmanaged = cache/"2.8.1"
        unmanaged.mkdir()
        u.prune(cache,{"2.9.3"},self.logs.append)
        self.assertTrue(self.target.exists())
        extra = self.target/"_internal/user.txt"
        extra.write_text("private")
        u.prune(cache,set(),self.logs.append)
        self.assertTrue(extra.exists())
        extra.unlink()
        u.prune(cache,set(),self.logs.append)
        self.assertFalse(self.target.exists())
        self.assertTrue(unmanaged.exists())

    def test_publish_order_offline(self):
        with patch.object(pub,"remote",return_value=""), patch.object(pub.subprocess,"run") as scp, \
                patch.object(pub,"Path",side_effect=lambda name:self.root/name):
            pub.publish("2.9.3")
        names = [Path(c.args[0][-2]).name for c in scp.call_args_list]
        self.assertEqual(names[-2:],[self.meta["delta"]["sha256"]+".zip","latest.json"])
