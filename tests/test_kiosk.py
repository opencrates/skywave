"""The kiosk: Chromium's profile is made safe after a power cut, the screen waits for the server, and the launcher
starts Chromium with the flag that lets the alarm ring."""
import json
import os
import stat
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from skywave_center import kiosk, server

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "apps" / "center" / "bin" / "skywave-kiosk"


def prefs(profile):
    return json.loads((profile / "Default" / "Preferences").read_text())


def test_a_fresh_profile_is_marked_clean(tmp_path):
    kiosk.prep(tmp_path / "p")
    assert prefs(tmp_path / "p")["profile"] == {"exit_type": "Normal", "exited_cleanly": True}


def test_a_crashed_session_is_marked_clean_and_other_settings_stay(tmp_path):
    d = tmp_path / "Default"
    d.mkdir()
    (d / "Preferences").write_text(json.dumps({"profile": {"exit_type": "Crashed", "exited_cleanly": False, "name": "x"},
                                               "other": [1]}))
    done = kiosk.prep(tmp_path)
    assert prefs(tmp_path) == {"profile": {"exit_type": "Normal", "exited_cleanly": True, "name": "x"}, "other": [1]}
    assert done == ["marked the last session as ended cleanly"]


def test_a_clean_profile_is_left_alone(tmp_path):
    kiosk.prep(tmp_path)
    before = (tmp_path / "Default" / "Preferences").stat().st_mtime_ns
    assert kiosk.prep(tmp_path) == []
    assert (tmp_path / "Default" / "Preferences").stat().st_mtime_ns == before


@pytest.mark.parametrize("junk", ["", "{", "[]", "null", "\x00\x00"])
def test_a_damaged_preferences_file_never_stops_the_kiosk(tmp_path, junk):
    (tmp_path / "Default").mkdir()
    (tmp_path / "Default" / "Preferences").write_text(junk)
    kiosk.prep(tmp_path)
    assert prefs(tmp_path)["profile"]["exit_type"] == "Normal"


def test_a_profile_key_that_is_not_an_object_is_replaced(tmp_path):
    (tmp_path / "Default").mkdir()
    (tmp_path / "Default" / "Preferences").write_text(json.dumps({"profile": "x"}))
    kiosk.prep(tmp_path)
    assert prefs(tmp_path)["profile"]["exit_type"] == "Normal"


def test_stale_locks_are_removed_even_when_they_point_nowhere(tmp_path):
    (tmp_path / "SingletonLock").symlink_to("somehost-4242")          # how Chromium writes it: a dangling symlink
    (tmp_path / "SingletonCookie").symlink_to("123456")
    (tmp_path / "SingletonSocket").write_text("")
    done = kiosk.prep(tmp_path)
    assert not any((tmp_path / n).is_symlink() or (tmp_path / n).exists() for n in kiosk.LOCKS)
    assert {"removed SingletonLock", "removed SingletonCookie", "removed SingletonSocket"} <= set(done)


def test_wait_returns_as_soon_as_the_server_answers():
    calls, naps = [], []
    answers = iter([False, False, True])
    assert kiosk.wait("u", 60, ask=lambda u: calls.append(u) or next(answers), sleep=naps.append, clock=lambda: 0)
    assert calls == ["u"] * 3 and naps == [1, 1]


def test_wait_gives_up_after_the_time_is_up():
    now = [0]
    def nap(s):
        now[0] += s
    assert not kiosk.wait("u", 5, ask=lambda u: False, sleep=nap, clock=lambda: now[0])
    assert now[0] == 5


def test_answers_is_true_only_for_a_healthy_status(monkeypatch):
    class R:
        def __init__(self, status, body):
            self.status, self.body = status, body
        def read(self, *a):
            return self.body
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    for status, body, want in [(200, b'{"ok": true}', True), (200, b'{"ok": false}', False), (200, b"<html>", False),
                               (200, b"[1]", False), (500, b'{"ok": true}', False)]:
        monkeypatch.setattr(kiosk.urllib.request, "urlopen", lambda *a, **k: R(status, body))
        assert kiosk.answers("http://x/") is want, (status, body)
    def refuse(*a, **k):
        raise ConnectionRefusedError()
    monkeypatch.setattr(kiosk.urllib.request, "urlopen", refuse)
    assert kiosk.answers("http://x/") is False


def test_answers_a_real_server():
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        assert kiosk.answers(f"http://127.0.0.1:{s.server_address[1]}/api/status")
    finally:
        s.shutdown()
        s.server_close()


def test_main_usage_and_commands(tmp_path, capsys):
    assert kiosk.main(["kiosk"]) == 2 and "usage" in capsys.readouterr().err
    assert kiosk.main(["kiosk", "prep", str(tmp_path)]) == 0 and "kiosk: marked" in capsys.readouterr().out
    assert kiosk.main(["kiosk", "wait", "http://127.0.0.1:9/api/status", "0"]) == 1


# ---- the launcher script itself, with a pretend Chromium that writes down how it was started ----

def fake_chromium(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "chromium"
    exe.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{tmp_path}/args.txt"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    return bin_dir


needs_script = pytest.mark.skipif(not SCRIPT.exists(), reason="mutation testing stages the app without its bin folder")


@needs_script
def test_the_launcher_starts_chromium_full_screen_with_the_alarm_flag(tmp_path):
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    port = s.server_address[1]
    try:
        env = {**os.environ, "HOME": str(tmp_path), "SKYWAVE_PORT": str(port), "SKYWAVE_PYTHON": sys.executable,
               "SKYWAVE_DATA": str(tmp_path / "data"), "PATH": f"{fake_chromium(tmp_path)}:{os.environ['PATH']}"}
        p = subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
    finally:
        s.shutdown()
        s.server_close()
    assert p.returncode == 0, p.stderr
    args = (tmp_path / "args.txt").read_text().split("\n")
    assert "--kiosk" in args and "--autoplay-policy=no-user-gesture-required" in args
    assert f"http://localhost:{port}/" in args and f"--user-data-dir={tmp_path}/data/chromium" in args
    assert "--noerrdialogs" in args and "--disable-session-crashed-bubble" in args
    assert prefs(tmp_path / "data" / "chromium")["profile"]["exit_type"] == "Normal"     # tidied before it started


def quick_script(tmp_path):
    """The launcher with its three-minute wait cut to nothing and its folder fixed, so it can run from a temp folder."""
    text = SCRIPT.read_text().replace(" 180 ", " 0 ")
    quick = tmp_path / "kiosk.sh"
    quick.write_text(text.replace('HERE=$(dirname "$(readlink -f "$0")")', f'HERE="{SCRIPT.parent}"'))
    return quick


@needs_script
def test_the_launcher_opens_no_window_until_the_server_answers_and_says_so(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path), "SKYWAVE_PORT": "9", "SKYWAVE_PYTHON": sys.executable,
           "SKYWAVE_DATA": str(tmp_path / "data"), "PATH": f"{fake_chromium(tmp_path)}:{os.environ['PATH']}"}
    p = subprocess.run(["sh", str(quick_script(tmp_path))], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 1 and "did not answer" in p.stderr
    assert not (tmp_path / "args.txt").exists()          # an error page would sit there for good: the session tries again


@needs_script
def test_the_launcher_leaves_a_running_kiosk_alone_and_says_so_with_exit_code_75(tmp_path):
    import shutil
    if not shutil.which("flock"):
        pytest.skip("flock is part of util-linux on the Pi")
    (tmp_path / "data").mkdir()
    holder = subprocess.Popen(["flock", "-n", str(tmp_path / "data" / "kiosk.lock"), "sleep", "20"])
    try:
        env = {**os.environ, "HOME": str(tmp_path), "SKYWAVE_PORT": "9", "SKYWAVE_PYTHON": sys.executable,
               "SKYWAVE_DATA": str(tmp_path / "data"), "PATH": f"{fake_chromium(tmp_path)}:{os.environ['PATH']}"}
        import time
        time.sleep(0.5)
        p = subprocess.run(["sh", str(quick_script(tmp_path))], env=env, capture_output=True, text=True, timeout=60)
    finally:
        holder.kill()
    assert p.returncode == 75 and "already running" in p.stderr and not (tmp_path / "args.txt").exists()
    assert not (tmp_path / "data" / "chromium").exists()                    # and did not touch the running one's profile


@needs_script
def test_the_launcher_turns_off_pinch_zoom_and_swipe_back_and_quiets_chromium():
    text = SCRIPT.read_text()
    for flag in ("--disable-pinch", "--overscroll-history-navigation=0", "--log-level=3"):
        assert flag in text


def test_the_browsers_saved_copies_of_the_screen_are_cleared_at_every_start(tmp_path):
    for name in ("Default/Cache", "Default/Code Cache", "GrShaderCache", "ShaderCache"):
        (tmp_path / name).mkdir(parents=True)
        (tmp_path / name / "old.bin").write_text("yesterday's screen")
    (tmp_path / "Default" / "Local Storage").mkdir()
    (tmp_path / "Default" / "Local Storage" / "keep").write_text("flip")
    done = kiosk.prep(tmp_path)
    assert {f"cleared {n}" for n in kiosk.CACHES} <= set(done)
    assert not any((tmp_path / n).exists() for n in kiosk.CACHES)
    assert (tmp_path / "Default" / "Local Storage" / "keep").exists()            # the rest of the profile stays
