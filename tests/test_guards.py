"""The guards around the tests themselves. A stuck test once filled a computer's memory: it had loaded a file someone
was breaking on purpose at that moment. So a run ends when a test gets stuck or eats memory, and files are only ever
broken in a copy. Each test here starts a real pytest run and gets it into trouble."""
import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mutation, try_breaks = _load("mutation"), _load("try_breaks")


@pytest.fixture
def project(tmp_path):
    """A small project with this repo's own pytest settings and conftest."""
    for name in ("pyproject.toml", "conftest.py", "tools/memory_cap.py", "apps/demo-data/now.txt"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, tmp_path / name)
    return tmp_path


def run(folder, *args, **env):
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args], cwd=folder,
                          env=os.environ | env, capture_output=True, text=True, timeout=60)


GROWS = '''
import pytest

@pytest.mark.parametrize("n", range(3))
def test_grows(n):
    print("something the test printed")
    d = []
    while len(d) < 100_000_000:             # 0.8 GB: enough to trip the cap, harmless if the cap is broken
        d.append(n)

def test_after():
    open("ran-after", "w").close()
'''


@pytest.mark.parametrize("args", [(), ("-s",)], ids=["captured", "not captured"])
def test_a_run_that_eats_memory_is_ended_and_says_why(project, args):
    (project / "test_x.py").write_text(GROWS)
    r = run(project, "test_x.py", *args, SKYWAVE_TEST_MEMORY_GB="0.3")
    assert r.returncode == 1
    assert "used over 0.3 GB of memory" in r.stderr and "in test_grows" in r.stderr
    assert not (project / "ran-after").exists()                         # the whole run ended, not just that test


def test_a_stuck_test_ends_the_run_instead_of_moving_on(project):
    (project / "test_x.py").write_text("def test_stuck():\n    while True:\n        pass\n\n"
                                       "def test_after():\n    open('ran-after', 'w').close()\n")
    r = run(project, "test_x.py", "-o", "timeout=1")
    assert r.returncode == 1 and "Timeout" in r.stdout + r.stderr and "test_stuck" in r.stdout + r.stderr
    assert not (project / "ran-after").exists()


def test_a_normal_run_is_left_alone(project):
    (project / "test_x.py").write_text("import time\ndef test_ok():\n    time.sleep(0.6)\n")
    r = run(project, "test_x.py")
    assert r.returncode == 0 and "1 passed" in r.stdout and "Stopped" not in r.stderr


@pytest.fixture
def repo(project):
    """The same small project as a git repo, with a file to break and a test for it."""
    (project / "tools/thing.py").write_text("def double(n):\n    return n * 2\n\nSPARE = 1\n")
    (project / "test_thing.py").write_text("from tools.thing import double\ndef test_double():\n    assert double(3) == 6\n")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    return project


def test_breaks_are_tried_in_a_copy_and_the_real_file_never_changes(repo, monkeypatch, capsys):
    real, seen = repo / "tools/thing.py", []
    before, stamp = real.read_text(), real.stat().st_mtime_ns
    inner = try_breaks.run_tests

    def watched(copy, tests, *a):
        seen.append((copy / "tools/thing.py").read_text())
        assert real.read_text() == before and copy != repo              # looked at while the copy is broken
        return inner(copy, tests, *a)
    monkeypatch.setattr(try_breaks, "run_tests", watched)
    survived = try_breaks.try_breaks("tools/thing.py", [["n * 2", "n * 3"], ["SPARE = 1", "SPARE = 2"]],
                                     ["test_thing.py"], root=repo)
    assert survived == ["SPARE = 1"]
    assert len(seen) == 3 and seen[0] == before and "n * 3" in seen[1] and "SPARE = 1" in seen[1] and "SPARE = 2" in seen[2]
    assert real.read_text() == before and real.stat().st_mtime_ns == stamp
    out = capsys.readouterr().out
    assert "caught   n * 2" in out and "SURVIVED SPARE = 1" in out


def test_a_full_path_still_only_breaks_the_copy(repo, tmp_path_factory):
    real = repo / "tools/thing.py"
    before = real.read_text()
    assert try_breaks.try_breaks(str(real), [["SPARE = 1", "SPARE = 2"]], ["test_thing.py"], root=repo) == ["SPARE = 1"]
    assert real.read_text() == before
    # a full path to the test too: it must test the copy, or the break would seem to go unnoticed
    assert try_breaks.try_breaks("tools/thing.py", [["n * 2", "n * 3"]], [f"{repo / 'test_thing.py'}::test_double"], root=repo) == []
    outside = tmp_path_factory.mktemp("elsewhere") / "x.py"
    outside.write_text("a = 1\n")
    for path in (str(outside), os.path.relpath(outside, repo)):
        with pytest.raises(SystemExit, match="outside"):
            try_breaks.try_breaks(path, [["a = 1", "a = 2"]], ["test_thing.py"], root=repo)
    assert outside.read_text() == "a = 1\n"


def test_breaks_need_passing_tests_and_text_that_is_there_once(repo):
    for pair, why in ((["n * 9", "n"], "0 times"), (["n", "m"], "not once"), (["n * 2", "n * 2"], "changes nothing"),
                      (["n * 2", "n *"], "valid Python")):
        with pytest.raises(SystemExit, match=why):
            try_breaks.try_breaks("tools/thing.py", [pair], ["test_thing.py"], root=repo)
    (repo / "test_thing.py").write_text("def test_bad():\n    assert False\n")
    with pytest.raises(SystemExit, match="don't pass before breaking"):
        try_breaks.try_breaks("tools/thing.py", [["n * 2", "n * 3"]], ["test_thing.py"], root=repo)


def ended(pid: int) -> bool:
    for _ in range(50):
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        if state[:1] in ("", "Z"):
            return True
        time.sleep(0.1)
    return False


def test_nothing_is_left_running_after_a_run_is_cut_short(repo):
    (repo / "test_thing.py").write_text(
        "import subprocess, sys, time\ndef test_slow():\n"
        "    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "    open('child', 'w').write(str(p.pid)); time.sleep(60)\n")
    ok, out = try_breaks.run_tests(repo, ["test_thing.py"], limit=5)
    assert not ok and "still running" in out
    assert ended(int((repo / "child").read_text())), "the test's own child process is still running"


def test_broken_code_cannot_reach_real_settings(repo):
    (repo / ".data/skyfield").mkdir(parents=True)
    (repo / ".gitignore").write_text(".data/\n")
    for name in ("skyfield/sky.bsp", "zcta.txt", "settings.json", "pin-guard.json", "skywave.db"):
        (repo / ".data" / name).write_text("real")
    (repo / "test_thing.py").write_text(
        "import os\nfrom pathlib import Path\nfrom tools.thing import double\ndef test_double():\n"
        "    d = Path(os.environ['SKYWAVE_DATA'])\n"
        "    assert (d / 'skyfield/sky.bsp').exists() and (d / 'zcta.txt').exists()\n"
        "    assert sorted(p.name for p in d.iterdir() if p.name != 'settings.json') == ['skyfield', 'zcta.txt']\n"
        "    (d / 'settings.json').write_text('broken')\n    assert double(3) == 6\n")
    assert try_breaks.try_breaks("tools/thing.py", [["SPARE = 1", "SPARE = 2"]], ["test_thing.py"], root=repo) == ["SPARE = 1"]
    assert (repo / ".data/settings.json").read_text() == "real"


@pytest.mark.parametrize("how", [signal.SIGTERM, signal.SIGHUP], ids=["stopped", "terminal closed"])
def test_stopping_the_tool_ends_its_tests_and_removes_the_copy(repo, tmp_path_factory, how):
    shutil.copy2(ROOT / "tools/try_breaks.py", repo / "tools")
    note, temp = repo.parent / f"{repo.name}-pid", tmp_path_factory.mktemp("temp")
    (repo / "test_thing.py").write_text(
        f"import os, time\ndef test_slow():\n    open({str(note)!r}, 'w').write(str(os.getpid())); time.sleep(60)\n")
    (repo / "b.json").write_text('[["n * 2", "n * 3"]]')
    tool = subprocess.Popen([sys.executable, "tools/try_breaks.py", "tools/thing.py", "b.json", "test_thing.py"], cwd=repo,
                            env=os.environ | {"TMPDIR": str(temp)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(200):
        if note.exists() and note.read_text():
            break
        time.sleep(0.1)
    assert list(temp.glob("skywave-breaks-*"))
    tool.send_signal(how)
    assert tool.wait(timeout=20) == 128 + how
    assert ended(int(note.read_text())) and not list(temp.glob("skywave-breaks-*"))


def test_the_break_command_reads_pairs_and_reports(repo, monkeypatch, capsys):
    monkeypatch.setattr(try_breaks, "try_breaks", lambda file, breaks, tests: [breaks[0][0]])
    (repo / "b.json").write_text('[["a", "b"], ["c", "d"]]')
    assert try_breaks.main(["tools/thing.py", str(repo / "b.json"), "test_thing.py"]) == 1
    assert "1 of 2 breaks caught" in capsys.readouterr().out
    monkeypatch.setattr(try_breaks, "try_breaks", lambda *a: [])
    assert try_breaks.main(["tools/thing.py", str(repo / "b.json"), "test_thing.py"]) == 0


def test_mutation_testing_refuses_files_it_cannot_copy(monkeypatch, capsys):
    monkeypatch.setattr(mutation, "stage", lambda modules: pytest.fail("staged anyway"))
    monkeypatch.setattr(sys, "argv", ["mutation.py", "alarm", "tools/lid.py"])
    assert mutation.main() == 2
    out = capsys.readouterr().out
    assert "tools/lid.py" in out and "try_breaks.py" in out and "alarm," not in out


def test_mutation_testing_has_the_same_guards(monkeypatch, tmp_path):
    monkeypatch.setattr(mutation, "STAGE", tmp_path / "stage")
    mutation.stage(["alarm"])
    stage = tmp_path / "stage"
    (stage / "test_x.py").write_text(GROWS)
    r = run(stage, "test_x.py", SKYWAVE_TEST_MEMORY_GB="0.3")
    assert r.returncode == 1 and "used over 0.3 GB of memory" in r.stderr
    assert '"tools"' in (stage / "pyproject.toml").read_text()          # so mutmut takes the cap along
    ours, theirs = (tomllib.loads((d / "pyproject.toml").read_text())["tool"]["pytest"]["ini_options"] for d in (ROOT, stage))
    assert not {"settings.json", "skywave.db"} & {p.name for p in (stage / ".data").iterdir()}
    assert (theirs["timeout"], theirs["timeout_method"]) == (ours["timeout"], ours["timeout_method"])


def test_every_test_mutation_testing_takes_along_loads_there(monkeypatch, tmp_path):
    """One that needs files outside the app stops mutation testing for every module, before it measures anything."""
    monkeypatch.setattr(mutation, "STAGE", tmp_path / "stage")
    mutation.stage([])
    r = run(tmp_path / "stage", "--collect-only", SKYWAVE_DATA=str(ROOT / ".data"), SKYWAVE_KIT=str(ROOT / "kit"),
            SKYWAVE_REPO=str(ROOT), PYTHONPATH=str(tmp_path / "stage/src"))
    assert r.returncode == 0, r.stdout[-3000:]
    assert "test_alarm.py" in r.stdout
