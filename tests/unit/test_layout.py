import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src import config


class LayoutTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(config, "APP_DIR", self.root))
        self.enterContext(patch.object(config, "FROZEN", False))
        self.enterContext(patch.dict(os.environ, JULIANG_TEST_HOME=""))

    def test_dev_paths_and_legacy_fallback(self):
        for resolve, old, new in (
            (config.source_browser, "ms-playwright", "runtime/browser"),
            (config.history_dir, "local_data", "runtime/data"),
        ):
            self.assertEqual(resolve(self.root), self.root / new)
            (self.root / old).mkdir()
            self.assertEqual(resolve(self.root), self.root / old)
            (self.root / new).mkdir(parents=True)
            self.assertEqual(resolve(self.root), self.root / new)

    def test_portable_and_test_history_stay_isolated(self):
        with patch.object(config, "FROZEN", True):
            self.assertEqual(config.history_dir(self.root), self.root / "local_data")
        test_root = self.root / "test"
        with patch.dict(os.environ, JULIANG_TEST_HOME=str(test_root)):
            self.assertEqual(config.history_dir(config.data_root()), test_root / "local_data")
