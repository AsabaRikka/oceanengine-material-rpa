"""Each GUI test owns its draft, settings and log directory."""
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os

from src.ui.app import App


def isolated_app(case, root):
    home = case.enterContext(TemporaryDirectory())
    case.enterContext(patch.dict(os.environ, JULIANG_TEST_HOME=home))
    return App(root)
