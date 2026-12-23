"""桌面版启动器，兼容从 scripts 直接运行。"""
import sys
from pathlib import Path

if not __package__ and not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.main import main

if __name__ == "__main__":
    main()
