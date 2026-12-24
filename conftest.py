"""Every bench test runs in demo mode: recorded feeds, frozen clock, demo settings, no internet."""
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "apps" / "demo-data"
os.environ["SKYWAVE_DEMO"] = "1"
os.environ["SKYWAVE_NOW"] = (DEMO / "now.txt").read_text().strip()
os.environ.setdefault("SKYWAVE_DATA", str(ROOT / ".data"))    # the ephemeris download is cached here
sys.path.insert(0, str(ROOT / "apps" / "center"))
sys.path.insert(0, str(ROOT))

from tools import memory_cap                                  # noqa: E402  (needs the path above)


def pytest_configure(config):
    config.memory_cap = memory_cap.Watcher(config)
    config.memory_cap.start()


def pytest_unconfigure(config):
    config.memory_cap.stop()


@pytest.fixture
def demo_now():
    return datetime.fromisoformat(os.environ["SKYWAVE_NOW"])
