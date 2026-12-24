"""Mutation testing for the Command Center app: change the code in small ways and check a test notices.

    uv run python tools/mutation.py            # all of skywave_center
    uv run python tools/mutation.py alarm gear # just these modules

mutmut wants code under src/, so this stages a copy in .mutation/ (git-ignored) with the app at
src/skywave_center, runs mutmut there against tests/ and bench/, and prints every mutant that survived.
A survivor is a real change to the code that every test still passed: either a missing test, or code
that doesn't matter. Each one gets a test, or a comment saying why it's harmless.

It covers the app only. For anything else (tools/lid.py, say) use tools/try_breaks.py, which also works in a copy.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.try_breaks import copy_downloads                   # noqa: E402  (needs the path above)

STAGE = ROOT / ".mutation"

CONFTEST = '''"""Staged copy for mutation testing: same demo setup and memory cap as the repo's conftest.py."""
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SKYWAVE_DEMO"] = "1"
os.environ["SKYWAVE_NOW"] = (HERE / "demo-data" / "now.txt").read_text().strip()

from tools import memory_cap                                  # noqa: E402  (needs the path above)


def pytest_configure(config):
    config.memory_cap = memory_cap.Watcher(config)
    config.memory_cap.start()


def pytest_unconfigure(config):
    config.memory_cap.stop()


@pytest.fixture
def demo_now():
    return datetime.fromisoformat(os.environ["SKYWAVE_NOW"])
'''


def stage(modules: list[str]) -> None:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    ign = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "apps/center/skywave_center", STAGE / "src/skywave_center", ignore=ign)
    shutil.copytree(ROOT / "apps/center/ui", STAGE / "src/ui")                      # server.py serves ../ui
    shutil.copytree(ROOT / "apps/demo-data", STAGE / "demo-data")                   # feeds.py reads ../../demo-data
    shutil.copytree(ROOT / "bench", STAGE / "bench", ignore=ign)
    shutil.copytree(ROOT / "tests", STAGE / "tests", ignore=shutil.ignore_patterns("__pycache__", "test_tools*.py", "test_bundle.py", "test_software.py", "test_lid.py", "test_guards.py"))   # these read repo files outside the app
    (STAGE / "conftest.py").write_text(CONFTEST)
    copy_downloads(ROOT / ".data", STAGE / ".data")
    (STAGE / "tools").mkdir()
    shutil.copy2(ROOT / "tools/memory_cap.py", STAGE / "tools")
    # mutmut copies only source_paths, so always give it the whole package (the tests import all of it) and,
    # for a few modules, tell it not to mutate the rest
    app = STAGE / "src/skywave_center"
    chosen = {f"src/skywave_center/{m}.py" for m in modules}
    skip = sorted(str(f.relative_to(STAGE)) for f in app.rglob("*.py")) if modules else []
    skip = [f for f in skip if f not in chosen]
    (STAGE / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\ntestpaths = [\"tests\", \"bench\"]\ntimeout = 120\ntimeout_method = \"thread\"\n"
        "filterwarnings = [\"ignore::DeprecationWarning:skyfield.*\"]\n\n"
        f"[tool.mutmut]\nsource_paths = [\"src/skywave_center\"]\ndo_not_mutate = {skip!r}\n"
        "pytest_add_cli_args_test_selection = [\"tests\", \"bench\"]\n"
        "also_copy = [\"src/ui\", \"demo-data\", \"conftest.py\", \"bench\", \"tools\"]\n")


def main() -> int:
    app = ROOT / "apps/center/skywave_center"
    unknown = [m for m in sys.argv[1:] if not (app / f"{m}.py").is_file()]
    if unknown:
        print(f"Not a Command Center module: {', '.join(unknown)}. Name one like `alarm` or `missions/m01_sky`.\n"
              "For other files use tools/try_breaks.py. Never break the real file: someone else may be testing it.")
        return 2
    stage(sys.argv[1:])
    # its own data folder, so broken code can't touch real settings; the levels and logbook are read from the real kit/
    env = os.environ | {"SKYWAVE_DATA": str(STAGE / ".data"), "SKYWAVE_KIT": str(ROOT / "kit"), "SKYWAVE_REPO": str(ROOT)}
    run = subprocess.run([sys.executable, "-m", "mutmut", "run", "--max-children", str(os.cpu_count() or 4)],
                         cwd=STAGE, env=env)
    if run.returncode:
        print("\nThe tests didn't pass before mutating (see above), so nothing was measured.")
        return run.returncode
    res = subprocess.run([sys.executable, "-m", "mutmut", "results"], cwd=STAGE, env=env, capture_output=True, text=True)
    survivors = [l.split(":")[0].strip() for l in res.stdout.splitlines() if l.strip().endswith("survived")]
    print(f"\n{len(survivors)} surviving mutants")
    for s in survivors:
        print("  ", s)
    print(f"\nSee one:  (cd {STAGE.relative_to(ROOT)} && uv run mutmut show <name>)")
    return run.returncode


if __name__ == "__main__":
    sys.exit(main())
