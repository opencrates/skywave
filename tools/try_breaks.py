"""Break one file on purpose, in ways you choose, and check a test notices each one.

    uv run python tools/try_breaks.py tools/lid.py breaks.json tests/test_lid.py

breaks.json lists what to swap, one pair per break; `-` reads it from standard input:

    [["while x < size and row[x]:", "while x < size - 1 and row[x]:"],
     ["elif k < n:", "elif k <= n:"]]

Use this for code tools/mutation.py doesn't cover (it changes the Command Center app only). Everything happens in a
temporary copy of the repo: never break the real file, because anyone else testing it at that moment runs the broken
one. The copy includes uncommitted work, and a data folder of its own. A break no test notices is printed as
SURVIVED, and the exit code is 1.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 900                                    # seconds for one run; a stuck test ends sooner (timeout in pyproject.toml)


def copy_repo(root: Path, to: Path) -> None:
    """Every file git tracks or would track, as it is now."""
    names = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root, capture_output=True,
                           check=True).stdout.decode().split("\0")
    for name in filter(None, names):
        if (root / name).is_file():            # git still lists a file deleted but not committed
            (to / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, to / name)
    copy_downloads(root / ".data", to / ".data")


def copy_downloads(data: Path, to: Path) -> None:
    """What was downloaded once, so tests needn't fetch it again. Not the settings, PIN or logbook kept beside it:
    broken code could write to those."""
    to.mkdir(exist_ok=True)
    if (data / "skyfield").is_dir():
        shutil.copytree(data / "skyfield", to / "skyfield")
    if (data / "zcta.txt").is_file():
        shutil.copy2(data / "zcta.txt", to)


def inside(path: str, root: Path) -> str:
    """The path from the repo's top folder. A full path would lead back out of the copy, to the real file."""
    real = (root / path).resolve()
    if not real.is_relative_to(root.resolve()):
        raise SystemExit(f"{path} is outside {root}")
    return str(real.relative_to(root.resolve()))


def run_tests(copy: Path, tests: list[str], limit: float = LIMIT) -> tuple[bool, str]:
    """(did they pass, what they printed). Nothing it started is left running."""
    # no .pyc files: two breaks of the same length within a second would look like the same file to Python
    env = os.environ | {"PYTHONDONTWRITEBYTECODE": "1", "SKYWAVE_DATA": str(copy / ".data")}
    run = subprocess.Popen([sys.executable, "-m", "pytest", *tests, "-q", "-x", "-p", "no:cacheprovider"], cwd=copy,
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        out, _ = run.communicate(timeout=limit)
        return run.returncode == 0, out
    except subprocess.TimeoutExpired:
        return False, f"still running after {limit:g} seconds"
    finally:
        try:
            os.killpg(run.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass                               # already finished, with nothing left behind
        run.wait()


def try_breaks(file: str, breaks: list, tests: list[str], root: Path = ROOT) -> list[str]:
    """The breaks no test noticed."""
    file = inside(file, root)
    tests = [inside(t.partition("::")[0], root) + "".join(t.partition("::")[1:]) for t in tests]
    text = (root / file).read_text()
    for old, new in breaks:
        if text.count(old) != 1:
            raise SystemExit(f"{file} has this {text.count(old)} times, not once: {old!r}")
        if old == new:
            raise SystemExit(f"this changes nothing: {old!r}")
        if file.endswith(".py"):
            try:
                compile(text.replace(old, new), file, "exec")
            except SyntaxError as e:               # every test would "catch" it, and prove nothing
                raise SystemExit(f"this isn't valid Python any more ({e}): {new!r}") from None
    survived = []
    with tempfile.TemporaryDirectory(prefix="skywave-breaks-") as d:
        copy = Path(d)
        copy_repo(root, copy)
        if not (copy / file).is_file():
            raise SystemExit(f"{file} isn't in the copy: git ignores it, or it's outside the repo")
        ok, out = run_tests(copy, tests)
        if not ok:
            raise SystemExit(f"{out}\nThe tests don't pass before breaking anything, so nothing was measured.")
        for old, new in breaks:
            (copy / file).write_text(text.replace(old, new))
            ok, _ = run_tests(copy, tests)
            print("SURVIVED" if ok else "caught  ", " ".join(old.split())[:90], flush=True)
            if ok:
                survived.append(old)
    return survived


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", help="the file to break, from the repo's top folder")
    p.add_argument("breaks", help="a JSON file of [old, new] pairs, or - for standard input")
    p.add_argument("tests", nargs="+", help="the tests that should notice")
    a = p.parse_args(argv)
    for s in (signal.SIGTERM, signal.SIGHUP):                    # stopped partway, or the terminal closed: still end the
        signal.signal(s, lambda n, _: sys.exit(128 + n))         # tests and tidy up
    breaks = json.loads(sys.stdin.read() if a.breaks == "-" else Path(a.breaks).read_text())
    survived = try_breaks(a.file, breaks, a.tests)
    print(f"\n{len(breaks) - len(survived)} of {len(breaks)} breaks caught")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
